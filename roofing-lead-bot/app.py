import os
import logging
import hmac
import hashlib
from flask import Flask, request, jsonify
from ai_conversation import generate_response_sync
from closing import create_stripe_payment_link, get_calendly_booking_link
from state_store import get_user_state, save_user_state, cleanup_connections
from config import KEYS
from monitor import set_trace_id, clear_trace_id
from supervisor_handoff import trigger_supervisor_handoff, run_discovery_session
from state_store import enqueue_outbound_message
from rate_limiter import TokenBucketRateLimiter
import whatsapp_messaging

app = Flask(__name__)
logger = logging.getLogger("app")

MAX_CONTEXT_LENGTH = 2048
MAX_MESSAGE_LENGTH = 2000

# Per-user rate limiter: 10 burst messages, refill 1 token/second
# Each user gets their own token bucket, checked per webhook invocation
_user_rate_limiters: dict = {}
_user_rate_limiter_lock = __import__('threading').Lock()
MAX_BURST = 10
REFILL_RATE = 1.0  # tokens per second


def _get_user_rate_limiter(user_number: str) -> TokenBucketRateLimiter:
    """Return or create a per-user token bucket rate limiter."""
    if user_number not in _user_rate_limiters:
        with _user_rate_limiter_lock:
            if user_number not in _user_rate_limiters:
                _user_rate_limiters[user_number] = TokenBucketRateLimiter(
                    capacity=MAX_BURST, fill_rate=REFILL_RATE
                )
    return _user_rate_limiters[user_number]


def _extract_whapi_message(payload: dict) -> tuple[str, str]:
    """Extract sender JID and text body from a Whapi inbound-message payload."""
    messages = payload.get("messages", []) if isinstance(payload, dict) else []
    if not messages:
        return "", ""
    msg = messages[0]
    from_jid = msg.get("from", "")
    # Whapi JIDs look like "1234567890@s.whatsapp.net"
    user_number = from_jid.split("@")[0] if "@" in from_jid else from_jid
    text = ""
    if isinstance(msg.get("text"), dict):
        text = msg["text"].get("body", "")
    elif isinstance(msg.get("text"), str):
        text = msg["text"]
    return user_number, text.strip().lower()[:MAX_MESSAGE_LENGTH]


def _is_valid_whapi_request(request) -> bool:
    """Validate Whapi webhook HMAC signature if WHAPI_TOKEN is configured."""
    if not KEYS.whapi_token:
        logger.error("WHAPI_TOKEN not set — webhook validation IMPOSSIBLE. Blocking all requests.")
        return False
    signature = request.headers.get("X-Whapi-Signature", "")
    if not signature:
        return False
    expected = hmac.new(
        KEYS.whapi_token.encode(),
        request.get_data(),
        hashlib.sha256,
    ).hexdigest()
    return hmac.compare_digest(expected, signature)


def _append_context(existing: str, entry: str) -> str:
    """Append a new entry to rolling conversation context.
    
    Takes the LAST MAX_CONTEXT_LENGTH characters (newest context).
    Older conversation history is dropped. This is intentional for a
    rolling-window memory model: recent turns are more relevant.
    """
    combined = f"{existing}\n{entry}".strip()
    return combined[-MAX_CONTEXT_LENGTH:]


@app.route('/whatsapp-webhook', methods=['POST'])
def webhook():
    # Clear trace ID for a fresh request thread (mitigate ThreadPool reuse leaks)
    clear_trace_id()

    # === WHAPI WEBHOOK VALIDATION ===
    if not _is_valid_whapi_request(request):
        logger.warning(
            f"🔴 SECURITY: Invalid Whapi signature from {request.remote_addr}. Rejecting request."
        )
        return jsonify({"error": "Forbidden: Invalid signature"}), 403

    # === PARSE INBOUND MESSAGE ===
    try:
        payload = request.get_json(silent=False)
    except Exception:
        logger.error(f"Malformed JSON body from {request.remote_addr}")
        return jsonify({"error": "Bad Request: Invalid JSON"}), 400

    if not isinstance(payload, dict):
        payload = {}

    user_number, incoming_msg = _extract_whapi_message(payload)

    if not user_number:
        logger.warning("Received Whapi webhook with no identifiable sender.")
        return jsonify({"status": "ignored"}), 200

    logger.info(f"Received webhook message from {user_number}: {incoming_msg}")

    # === PER-USER RATE LIMITING ===
    user_limiter = _get_user_rate_limiter(user_number)
    if not user_limiter.consume(1):
        logger.warning(f"Rate limit exceeded for user {user_number} — rejecting message")
        return jsonify({"status": "rate_limited", "retry_after_seconds": 1}), 429

    # Load persistent state for this user only
    user_data = get_user_state(user_number)
    context = user_data.get('context', '')
    lead_name = user_data.get('name', '') or 'there'

    try:
        # Use LLM intent classification instead of substring matching
        reply_data = generate_response_sync(incoming_msg, context)
        intent = reply_data.get("intent", "unknown")

        if intent == "buy":
            payment_url = create_stripe_payment_link()
            if payment_url:
                reply = f"Great! Here is your secure payment link: {payment_url}"
            else:
                reply = (
                    "I'm sorry, our payment system is temporarily unavailable. "
                    "Please try again in a moment or contact support."
                )
        elif intent == "schedule":
            email = user_data.get('email', '')
            calendly_url = get_calendly_booking_link(lead_name, email)
            reply = f"Perfect! Book a time here: {calendly_url}"
        else:
            # General conversation, question, interest, or unknown
            reply = reply_data.get("response", "Thanks for your message. Would you like:\n1. Buy now\n2. Schedule a call")

        # Update and save state
        user_data['context'] = _append_context(
            context, f"Lead {lead_name}: {incoming_msg}"
        )
        user_data['name'] = lead_name
        user_data['email'] = user_data.get('email', '')
        try:
            save_user_state(user_number, user_data)
        except Exception as state_err:
            logger.error(
                f"CRITICAL: Failed to persist state for {user_number}: {state_err}. "
                "User received a valid reply but conversation context is NOT persisted. "
                "Next webhook call will see stale state."
            )
        
        # Check if user is in a discovery session
        if user_data.get('handoff_status') == 'in_discovery':
            # Continue the discovery session
            collected = user_data.get('handoff_collected_fields', {})
            # Process the message as part of discovery
            from supervisor_handoff import DISCOVERY_SYSTEM_PROMPT
            # ... discovery continuation logic ...

        whatsapp_messaging.start_outbound_worker()

    except Exception as e:
        logger.error(f"Error processing webhook for {user_number}: {e}")
        reply = "Sorry, I encountered an issue processing your request. Please try again."

    # Whapi does not require TwiML; return a JSON acknowledgement
    return jsonify({"status": "ok", "to": user_number, "reply": reply}), 200


@app.route('/health', methods=['GET'])
def health_check():
    """Simple health check endpoint for load balancers."""
    return jsonify({"status": "healthy"}), 200


@app.teardown_appcontext
def cleanup(exc):
    cleanup_connections()


if __name__ == '__main__':
    is_production = os.getenv("FLASK_ENV", "development") == "production"
    if is_production:
        from waitress import serve
        logger.info("Starting production server on 0.0.0.0:5000 with Waitress...")
        serve(app, host="0.0.0.0", port=5000, threads=8)
    else:
        logger.info("Starting Flask development server...")
        app.run(port=5000, debug=True)
