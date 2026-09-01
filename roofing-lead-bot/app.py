import os
import logging
import hmac
import hashlib
import time
from flask import Flask, request, jsonify, make_response, g
from ai_conversation import generate_response_sync
from closing import create_stripe_payment_link, get_calendly_booking_link
from state_store import (
    get_user_state,
    save_user_state,
    cleanup_connections,
    check_and_record_event,
)
from config import settings, KEYS
from monitor import set_trace_id, clear_trace_id
from supervisor_handoff import trigger_supervisor_handoff, run_discovery_session
from rate_limiter import TokenBucketRateLimiter
from src.channels import get_channel, SmsAdapter, TelegramAdapter

from api import (
    auth_bp,
    leads_bp,
    usage_bp,
    subscription_bp,
    settings_bp,
    plans_bp,
)

app = Flask(__name__)
logger = logging.getLogger("app")

MAX_CONTEXT_LENGTH = 2048
MAX_MESSAGE_LENGTH = 2000

# Per-user rate limiter: 10 burst messages, refill 1 token/second
_user_rate_limiters: dict = {}
_user_rate_limiter_lock = __import__("threading").Lock()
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


def _append_context(existing: str, entry: str) -> str:
    """Append a new entry to rolling conversation context."""
    combined = f"{existing}\n{entry}".strip()
    return combined[-MAX_CONTEXT_LENGTH:]


# Register API blueprints
app.register_blueprint(auth_bp, url_prefix="/api")
app.register_blueprint(leads_bp, url_prefix="/api")
app.register_blueprint(usage_bp, url_prefix="/api")
app.register_blueprint(subscription_bp, url_prefix="/api")
app.register_blueprint(settings_bp, url_prefix="/api")
app.register_blueprint(plans_bp, url_prefix="/api")


@app.after_request
def add_security_headers(response):
    """Enforce strict security headers (CSP, HSTS, anti-clickjacking, CORS)."""
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; frame-ancestors 'none';"
    )
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    # Strict CORS configuration
    origin = request.headers.get("Origin", "")
    allowed = [o.strip() for o in settings.allowed_origins.split(",") if o.strip()]
    if origin in allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-CSRF-Token"

    return response


def handle_inbound_message(channel: str, channel_key: str, incoming_msg: str, user_number: str = None) -> tuple[dict, int]:
    """Shared channel-agnostic qualification engine across SMS and Telegram."""
    user_number = user_number or channel_key
    clear_trace_id()

    # === PER-USER RATE LIMITING ===
    user_limiter = _get_user_rate_limiter(user_number)
    if not user_limiter.consume(1):
        logger.warning(f"Rate limit exceeded for user {user_number} — rejecting message")
        return {"status": "rate_limited", "retry_after_seconds": 1}, 429

    # Load persistent state
    user_data = get_user_state(user_number, channel=channel)
    context = user_data.get("context", "")
    lead_name = user_data.get("name", "") or "there"

    try:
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
            email = user_data.get("email", "")
            calendly_url = get_calendly_booking_link(lead_name, email)
            reply = f"Perfect! Book a time here: {calendly_url}"
        else:
            reply = reply_data.get(
                "response",
                "Thanks for your message. Would you like:\n1. Buy now\n2. Schedule a call"
            )

        # Update and save state
        user_data["context"] = _append_context(context, f"Lead {lead_name}: {incoming_msg}")
        user_data["name"] = lead_name
        user_data["email"] = user_data.get("email", "")
        user_data["channel"] = channel

        try:
            save_user_state(user_number, user_data, channel=channel)
        except Exception as state_err:
            logger.error(
                f"CRITICAL: Failed to persist state for {user_number}: {state_err}. "
                "User received a valid reply but conversation context is NOT persisted. "
                "Next webhook call will see stale state."
            )

        # Check if user is in a discovery session
        if user_data.get("handoff_status") == "in_discovery":
            collected = user_data.get("handoff_collected_fields", {})
            try:
                import asyncio
                disc_res = asyncio.run(run_discovery_session(user_number, initial_message=incoming_msg))
                if disc_res.get("collected_fields"):
                    collected.update(disc_res["collected_fields"])
                    user_data["handoff_collected_fields"] = collected
                if disc_res.get("handoff_message"):
                    reply = disc_res["handoff_message"]
                    user_data["handoff_status"] = "pending_operator_review"
                save_user_state(user_number, user_data, channel=channel)
            except Exception as disc_err:
                logger.error(f"Discovery continuation error for {user_number}: {disc_err}")

    except Exception as e:
        logger.error(f"Error processing inbound message for {user_number}: {e}")
        reply = "Sorry, I encountered an issue processing your request. Please try again."

    return {"status": "ok", "channel": channel, "to": user_number, "reply": reply}, 200


@app.route("/webhooks/twilio-sms", methods=["POST"])
def webhook_twilio_sms():
    """Inbound Twilio SMS webhook with signature validation and deduplication."""
    adapter = SmsAdapter()
    
    # Signature verification
    sig = request.headers.get("X-Twilio-Signature", "")
    if settings.twilio_auth_token and not adapter.verify_signature(request.url, request.form.to_dict(), sig):
        logger.warning(f"🔴 SECURITY: Invalid Twilio signature from {request.remote_addr}")
        return jsonify({"error": "Forbidden: Invalid signature"}), 403

    from_phone, body, extra = adapter.parse_inbound(request.form.to_dict())
    if not from_phone:
        return jsonify({"status": "ignored"}), 200

    # Idempotency check
    msg_id = extra.get("message_sid") or f"sms_{from_phone}_{hash(body)}"
    if not check_and_record_event(msg_id, "twilio_sms"):
        logger.info(f"Duplicate SMS event {msg_id} ignored.")
        return jsonify({"status": "duplicate"}), 200

    result, status_code = handle_inbound_message("sms", from_phone, body)
    
    # If successful, reply via SMS adapter or return TwiML
    reply_text = result.get("reply", "")
    if reply_text and status_code == 200:
        adapter.send_text(from_phone, reply_text)

    return jsonify(result), status_code


@app.route("/webhooks/telegram", methods=["POST"])
def webhook_telegram():
    """Inbound Telegram webhook with secret-token validation."""
    adapter = TelegramAdapter()
    
    # Secret-token header verification
    if settings.telegram_webhook_secret:
        if not adapter.verify_signature(request.headers, settings.telegram_webhook_secret):
            logger.warning(f"🔴 SECURITY: Invalid Telegram secret token from {request.remote_addr}")
            return jsonify({"error": "Forbidden: Invalid secret token"}), 403

    payload = request.get_json(silent=True) or {}
    chat_id, text, extra = adapter.parse_inbound(payload)

    if not chat_id:
        return jsonify({"status": "ignored"}), 200

    # Idempotency check
    msg_id = str(extra.get("message_id") or f"tg_{chat_id}_{hash(text)}")
    if not check_and_record_event(msg_id, "telegram"):
        logger.info(f"Duplicate Telegram update {msg_id} ignored.")
        return jsonify({"status": "duplicate"}), 200

    # Deep-link conversion check: /start <lead_token>
    lead_token = extra.get("lead_token")
    if lead_token:
        adapter.handle_start_payload(chat_id, lead_token)
        welcome_msg = (
            "👋 Welcome to T2B Engine! Your roofing lead profile is verified.\n\n"
            "I'm your AI estimator. How can I help with your roofing project today?"
        )
        adapter.send_text(chat_id, welcome_msg)
        return jsonify({"status": "ok", "converted": True}), 200

    result, status_code = handle_inbound_message("telegram", chat_id, text)
    reply_text = result.get("reply", "")
    if reply_text and status_code == 200:
        adapter.send_text(chat_id, reply_text)

    return jsonify(result), status_code


@app.route("/webhooks/twilio-email", methods=["POST"])
def webhook_twilio_email():
    """Twilio Verify / Sendgrid email event webhook."""
    payload = request.get_json(silent=True) or {}
    logger.info(f"Received email event webhook: {payload}")
    return jsonify({"status": "received"}), 200


@app.route("/webhooks/stripe", methods=["POST"])
def webhook_stripe():
    """Stripe webhook with signature verification and idempotency."""
    import stripe
    payload = request.get_data()
    sig_header = request.headers.get("Stripe-Signature", "")

    if not settings.stripe_webhook_secret or settings.stripe_webhook_secret.startswith("whsec_placeholder"):
        # Simulated webhook in test mode
        event = request.get_json(silent=True) or {"id": f"evt_mock_{int(time.time())}", "type": "checkout.session.completed"}
    else:
        try:
            event = stripe.Webhook.construct_event(
                payload, sig_header, settings.stripe_webhook_secret
            )
        except Exception as e:
            logger.warning(f"Stripe signature verification failed: {e}")
            return jsonify({"error": "Invalid signature"}), 400

    event_id = event.get("id", "")
    if not check_and_record_event(event_id, "stripe"):
        logger.info(f"Duplicate Stripe event {event_id} ignored.")
        return jsonify({"status": "duplicate"}), 200

    event_type = event.get("type", "")
    logger.info(f"Processing Stripe event: {event_type} ({event_id})")

    if event_type in ("checkout.session.completed", "invoice.payment_succeeded"):
        # Credit / subscription renewal logic
        data_obj = event.get("data", {}).get("object", {})
        customer_id = data_obj.get("customer", "")
        logger.info(f"Payment confirmed for customer {customer_id}")

    return jsonify({"status": "success", "event_id": event_id}), 200


@app.route("/health", methods=["GET"])
@app.route("/api/health", methods=["GET"])
def health_check():
    """Health check endpoint for reverse proxies and load balancers."""
    return jsonify({"status": "healthy", "service": "t2b-engine"}), 200
