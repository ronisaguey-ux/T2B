import os
import re
import logging
import hmac
import hashlib
import time
from typing import Optional
from flask import Flask, request, jsonify, make_response, g, send_from_directory, abort
from ai_conversation import generate_response_sync
from closing import create_stripe_payment_link, get_calendly_booking_link
import state_store
from state_store import (
    get_user_state,
    save_user_state,
    cleanup_connections,
    check_and_record_event,
    apply_payment_credit,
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
    billing_bp,
    contact_bp,
    consent_bp,
)

app = Flask(__name__)
logger = logging.getLogger("app")

MAX_CONTEXT_LENGTH = 2048
MAX_MESSAGE_LENGTH = 2000

# Per-user rate limiter: 10 burst messages, refill 1 token/second
_user_rate_limiters: dict = {}
_limiter_last_seen: dict = {}
_user_rate_limiter_lock = __import__("threading").Lock()
MAX_BURST = 10
REFILL_RATE = 1.0  # tokens per second

# Idle-TTL eviction so _user_rate_limiters cannot grow forever (one bucket per user
# is created on first message and was never removed). Sweeps are amortized: once the
# map exceeds _LIMITER_EVICT_THRESHOLD, evict limiters idle past the TTL, at most
# once per _LIMITER_EVICT_INTERVAL_SECONDS from _get_user_rate_limiter.
_LIMITER_IDLE_TTL_SECONDS = 24 * 3600
_LIMITER_EVICT_THRESHOLD = 10_000
_LIMITER_EVICT_INTERVAL_SECONDS = 3600
_limiter_last_cleanup = 0.0


def _evict_stale_limiters() -> None:
    """Drop per-user limiters idle past the TTL. Caller must hold _user_rate_limiter_lock."""
    cutoff = time.monotonic() - _LIMITER_IDLE_TTL_SECONDS
    # A bucket with NO last_seen stamp must count as stale. The old default of 0.0
    # made `0.0 < cutoff` false until uptime exceeded the TTL, so on any server
    # restarted inside 24h such buckets were never evicted — the opposite of what
    # this docstring claims and what test_rate_limiter_eviction.py asserts.
    stale = [k for k in _user_rate_limiters
             if k not in _limiter_last_seen or _limiter_last_seen[k] < cutoff]
    for k in stale:
        del _user_rate_limiters[k]
        _limiter_last_seen.pop(k, None)


def _cleanup_stale_limiters() -> None:
    """Evict idle per-user rate limiters (24h TTL). Exposed for tests/ops tooling."""
    with _user_rate_limiter_lock:
        _evict_stale_limiters()


def _get_user_rate_limiter(user_number: str) -> TokenBucketRateLimiter:
    """Return or create a per-user token bucket rate limiter with idle-TTL eviction."""
    global _limiter_last_cleanup
    now = time.monotonic()
    # Amortized TTL sweep: bounded memory, at most one sweep per hour once past threshold.
    if len(_user_rate_limiters) > _LIMITER_EVICT_THRESHOLD:
        with _user_rate_limiter_lock:
            if now - _limiter_last_cleanup > _LIMITER_EVICT_INTERVAL_SECONDS:
                _evict_stale_limiters()
                _limiter_last_cleanup = now
    with _user_rate_limiter_lock:
        limiter = _user_rate_limiters.get(user_number)
        if limiter is None:
            limiter = TokenBucketRateLimiter(capacity=MAX_BURST, fill_rate=REFILL_RATE)
            _user_rate_limiters[user_number] = limiter
        _limiter_last_seen[user_number] = now
    return limiter


def _append_context(existing: str, entry: str) -> str:
    """Append a new entry to rolling conversation context.

    Contract (unchanged): returns ``(existing + "\\n" + entry).strip()[-MAX_CONTEXT_LENGTH:]`` —
    the join, stripped, tail-sliced to MAX_CONTEXT_LENGTH; the stored context is
    never longer than MAX_CONTEXT_LENGTH. Called once per inbound turn on an
    already-capped window, so per-turn work is O(MAX_CONTEXT_LENGTH + len(entry)),
    independent of conversation age. When the join starts with non-whitespace
    (the common case) ``strip()`` has no leading-whitespace to remove, so
    ``rstrip()`` yields an identical result with one pass instead of two.
    """
    joined = f"{existing}\n{entry}"
    if joined[0].isspace():
        return joined.strip()[-MAX_CONTEXT_LENGTH:]
    return joined.rstrip()[-MAX_CONTEXT_LENGTH:]


# L-05: Enforce strict request body size limit (2 MB) to prevent DB write amplification / DoS
app.config["MAX_CONTENT_LENGTH"] = 2 * 1024 * 1024


@app.errorhandler(413)
def request_entity_too_large(error):
    return jsonify({"error": "Request entity too large", "max_bytes": 2097152}), 413


# Register API blueprints
app.register_blueprint(auth_bp, url_prefix="/api")
app.register_blueprint(auth_bp, name="auth_root")
app.register_blueprint(leads_bp, url_prefix="/api")
app.register_blueprint(usage_bp, url_prefix="/api")
app.register_blueprint(subscription_bp, url_prefix="/api")
app.register_blueprint(settings_bp, url_prefix="/api")
app.register_blueprint(plans_bp, url_prefix="/api")
app.register_blueprint(billing_bp, url_prefix="/api")
app.register_blueprint(contact_bp, url_prefix="/api")
app.register_blueprint(consent_bp, url_prefix="/api")
from api.metrics import metrics_bp
app.register_blueprint(metrics_bp, url_prefix="/api")


@app.after_request
def add_security_headers(response):
    """Enforce strict security headers (CSP, HSTS, anti-clickjacking, CORS, caching)."""
    response.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; "
        "style-src 'self'; img-src 'self' data:; "
        "font-src 'self'; connect-src 'self'; frame-ancestors 'none';"
    )
    response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"

    # Static Caching
    if request.path.startswith("/assets/"):
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif request.path.endswith(".html") or request.path == "/" or request.path in ("/app", "/auth", "/app/", "/auth/"):
        response.headers["Cache-Control"] = "no-cache"

    # AUTH-VULN-05: auth responses carry the raw session token in the JSON body,
    # and no Cache-Control was set for them — so an intermediary or a browser
    # could cache and replay it. JSON API responses must never be stored.
    # This is additive: it does not change which endpoints exist or what they
    # return, so no client breaks.
    if request.path.startswith("/api/") or request.path.startswith("/auth/"):
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("Pragma", "no-cache")

    # Strict CORS configuration
    origin = request.headers.get("Origin", "")
    allowed = [o.strip() for o in settings.allowed_origins.split(",") if o.strip()]
    if origin in allowed:
        response.headers["Access-Control-Allow-Origin"] = origin
        response.headers["Access-Control-Allow-Credentials"] = "true"
        response.headers["Access-Control-Allow-Methods"] = "GET, POST, PUT, DELETE, OPTIONS"
        response.headers["Access-Control-Allow-Headers"] = "Content-Type, Authorization, X-CSRF-Token"

    return response


def is_placeholder_secret(val: Optional[str]) -> bool:
    """Return True if secret/token is missing, empty, or a recognized placeholder/test value."""
    if not val or not isinstance(val, str):
        return True
    s = val.strip().lower()
    if not s:
        return True
    placeholder_prefixes = (
        "placeholder",
        "test",
        "mock",
        "dummy",
        "sample",
        "changeme",
        "token_placeholder",
        "whsec_placeholder",
        "whsec_test",
    )
    if s.startswith(placeholder_prefixes):
        return True
    if "placeholder" in s or s in ("none", "null", "undefined", "secret", "your_secret"):
        return True
    return False


def _is_mock_webhook_allowed() -> bool:
    """Allow mock webhook payloads ONLY within explicit automated test suites.
    Strict fail-closed invariants:
    1. NEVER allowed in production (regardless of environment variables).
    2. Requires ALLOW_MOCK_WEBHOOKS == "1".
    3. Requires active test runner context (app.testing, app.config['TESTING'], or PYTEST_CURRENT_TEST).
    """
    if settings.environment.lower() == "production":
        return False
    if os.environ.get("ALLOW_MOCK_WEBHOOKS", "0") != "1":
        return False
    is_test_suite = (
        app.testing
        or app.config.get("TESTING", False)
        or bool(os.environ.get("PYTEST_CURRENT_TEST"))
    )
    return bool(is_test_suite)


@app.route("/webhooks/twilio-sms", methods=["POST"])
def webhook_twilio_sms():
    """Inbound Twilio SMS webhook with signature validation and deduplication."""
    adapter = SmsAdapter()
    
    auth_token = settings.twilio_auth_token
    using_placeholder = is_placeholder_secret(auth_token)

    if using_placeholder:
        if not _is_mock_webhook_allowed():
            logger.critical("Twilio SMS webhook received without valid auth token and test mocks not permitted — rejecting")
            return jsonify({"error": "Forbidden: Webhook unconfigured"}), 403
    else:
        sig = request.headers.get("X-Twilio-Signature", "")
        if not sig or not adapter.verify_signature(request.url, request.form.to_dict(), sig):
            logger.warning(f"🔴 SECURITY: Invalid Twilio signature from {request.remote_addr}")
            return jsonify({"error": "Forbidden: Invalid signature"}), 403

    from_phone, body, extra = adapter.parse_inbound(request.form.to_dict())
    if not from_phone:
        return jsonify({"status": "ignored"}), 200

    # Idempotency check
    body_hash = hashlib.sha256(body.encode("utf-8")).hexdigest()[:16]
    msg_id = extra.get("message_sid") or f"sms_{from_phone}_{body_hash}"
    if not check_and_record_event(msg_id, "twilio_sms"):
        logger.info(f"Duplicate SMS event {msg_id} ignored.")
        return jsonify({"status": "duplicate"}), 200

    # Rate limiting
    user_limiter = _get_user_rate_limiter(from_phone)
    if not user_limiter.consume(1):
        logger.warning(f"Rate limit exceeded for user {from_phone} — rejecting message")
        return jsonify({"status": "rate_limited", "retry_after_seconds": 1}), 429

    # Deterministic STOP check
    normalized_msg = re.sub(r"[^A-Za-z0-9 ]", "", body).strip().upper()
    stop_pattern = r"^(STOP|END|CANCEL|UNSUBSCRIBE|UNSUB|QUIT|REMOVE|STOPALL|STOP)[!. ]*$"
    if re.fullmatch(stop_pattern, body.strip(), re.IGNORECASE) or (normalized_msg and re.fullmatch(stop_pattern, normalized_msg)):
        from state_store import record_optout
        record_optout("sms", from_phone, body, actor_ip=request.remote_addr or "127.0.0.1")
        reply = "You are unsubscribed. No more messages from T2B Engine. Reply HELP for help."
        adapter.send_text(from_phone, reply)
        return jsonify({"status": "ok", "reply": reply}), 200

    # ── Spend guard (wire-up of the existing, previously uncalled manager) ────
    # TenantBudgetManager.check_and_consume_llm_tokens / _channel_budget existed
    # and were complete, but had ZERO callers — grep found only the definitions.
    # So the only cap on the inbound path was the credit balance, and a trial
    # tenant with credits could drive unlimited LLM work. Both checks run here,
    # immediately BEFORE the work is enqueued: after the STOP handling (an
    # opt-out must never be refused for budget reasons) and before the ack.
    #
    # The platform check runs alongside the tenant one because the tenant key is
    # the phone number — traffic spread across many numbers would otherwise get
    # a fresh 50k-token budget each.
    from free_tier import TenantBudgetManager
    from state_store import get_contractor_subscription_cached
    _sub = get_contractor_subscription_cached(from_phone)
    _tenant = _sub[0] if _sub else f"anon:{from_phone}"
    # An unsubscribed number has no contractor id, so key its budget on the
    # NUMBER itself rather than on "platform". Two reasons:
    #   * keying every anonymous sender to "platform" makes them share one
    #     50k-token/100-SMS pot, so a handful of new prospects exhausts the day
    #     for everybody;
    #   * keying them to "platform" ALSO collides with the platform backstop's
    #     own ledger, charging it twice per message (measured: refusal at request
    #     25 instead of 50).
    # Per-sender keys keep the per-sender cap meaningful, and the platform check
    # below still bounds the total no matter how many senders there are.
    ok_tok, retry_tok = TenantBudgetManager.check_and_consume_llm_tokens(_tenant, estimated_tokens=1000)
    ok_ch, retry_ch = TenantBudgetManager.check_and_consume_channel_budget(_tenant, "sms")
    # The platform ledger is only charged when the per-sender checks passed.
    # Consuming it up front meant a REJECTED message still burned platform
    # budget, so the counter over-reported (measured: platform reached 108k
    # while only 50 messages were actually accepted).
    ok_plat, retry_plat = (True, 0)
    if ok_tok and ok_ch:
        ok_plat, retry_plat = TenantBudgetManager.check_and_consume_platform_budget(estimated_tokens=1000)
    if not (ok_tok and ok_ch and ok_plat):
        logger.warning(
            "Inbound SMS refused for %s: tenant_llm=%s tenant_channel=%s platform=%s",
            from_phone, ok_tok, ok_ch, ok_plat,
        )
        return jsonify({
            "status": "budget_exhausted",
            "retry_after_seconds": retry_plat or retry_tok or retry_ch,
        }), 429

    # Fast ack (<250ms): enqueue into outbound_messages and return accepted
    from worker import enqueue_inbound_turn
    turn_id = enqueue_inbound_turn("sms", from_phone, body)
    return jsonify({"status": "accepted", "turn_id": turn_id}), 200


@app.route("/webhooks/telegram", methods=["POST"])
def webhook_telegram():
    """Inbound Telegram webhook with secret-token validation."""
    adapter = TelegramAdapter()
    
    secret = settings.telegram_webhook_secret
    using_placeholder = is_placeholder_secret(secret)

    if using_placeholder:
        if not _is_mock_webhook_allowed():
            logger.critical("Telegram webhook received without valid secret and test mocks not permitted — rejecting")
            return jsonify({"error": "Forbidden: Webhook unconfigured"}), 403
    else:
        if not adapter.verify_signature(request.headers, secret):
            logger.warning(f"🔴 SECURITY: Invalid Telegram secret token from {request.remote_addr}")
            return jsonify({"error": "Forbidden: Invalid secret token"}), 403

    payload = request.get_json(silent=True) or {}
    chat_id, text, extra = adapter.parse_inbound(payload)

    if not chat_id:
        return jsonify({"status": "ignored"}), 200

    # Idempotency check.
    #
    # The key MUST be scoped by chat. A bare Telegram `message_id` is a per-chat sequential
    # integer, so two different conversations both sending their 5th message produced the SAME
    # key — and the second was silently dropped as a duplicate of the first. Measured:
    # chat -100111 and chat -100222 with message_id 5 both derived the key "5".
    text_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]
    msg_id = f"tg_{chat_id}_{extra.get('message_id') or text_hash}"
    if not check_and_record_event(msg_id, "telegram"):
        logger.info(f"Duplicate Telegram update {msg_id} ignored.")
        return jsonify({"status": "duplicate"}), 200

    # Deep-link conversion check: /start <lead_token>
    lead_token = extra.get("lead_token")
    if lead_token:
        res = adapter.handle_start_payload(chat_id, lead_token)
        if res.get("ok"):
            welcome_msg = (
                "👋 Welcome to T2B Engine! Your roofing lead profile is verified.\n\n"
                "I'm your AI estimator. How can I help with your roofing project today?"
            )
            adapter.send_text(chat_id, welcome_msg)
            return jsonify({"status": "ok", "converted": True}), 200
        else:
            adapter.send_text(chat_id, "Sorry, this invite link is invalid or expired. Please contact support.")
            return jsonify({"error": "invalid link"}), 404

    # Rate limiting
    user_limiter = _get_user_rate_limiter(str(chat_id))
    if not user_limiter.consume(1):
        logger.warning(f"Rate limit exceeded for user {chat_id} — rejecting message")
        return jsonify({"status": "rate_limited", "retry_after_seconds": 1}), 429

    # Deterministic STOP check
    normalized_msg = re.sub(r"[^A-Za-z0-9 ]", "", text).strip().upper()
    stop_pattern = r"^(STOP|END|CANCEL|UNSUBSCRIBE|UNSUB|QUIT|REMOVE|STOPALL|STOP)[!. ]*$"
    if re.fullmatch(stop_pattern, text.strip(), re.IGNORECASE) or (normalized_msg and re.fullmatch(stop_pattern, normalized_msg)):
        from state_store import record_optout
        record_optout("telegram", str(chat_id), text, actor_ip=request.remote_addr or "127.0.0.1")
        reply = "You are unsubscribed. No more messages from T2B Engine. Reply HELP for help."
        adapter.send_text(chat_id, reply)
        return jsonify({"status": "ok", "reply": reply}), 200

    # ── Spend guard — see the SMS handler for the full reasoning ──────────────
    from free_tier import TenantBudgetManager
    from state_store import get_contractor_subscription_cached
    _sub = get_contractor_subscription_cached(str(chat_id))
    _tenant = _sub[0] if _sub else f"anon:{chat_id}"
    # See the SMS handler: anonymous senders are keyed per-sender, not to "platform".
    ok_tok, retry_tok = TenantBudgetManager.check_and_consume_llm_tokens(_tenant, estimated_tokens=1000)
    ok_ch, retry_ch = TenantBudgetManager.check_and_consume_channel_budget(_tenant, "telegram")
    # Charged only when the per-sender checks passed — see the SMS handler.
    ok_plat, retry_plat = (True, 0)
    if ok_tok and ok_ch:
        ok_plat, retry_plat = TenantBudgetManager.check_and_consume_platform_budget(estimated_tokens=1000)
    if not (ok_tok and ok_ch and ok_plat):
        logger.warning(
            "Inbound Telegram refused for %s: tenant_llm=%s tenant_channel=%s platform=%s",
            chat_id, ok_tok, ok_ch, ok_plat,
        )
        return jsonify({
            "status": "budget_exhausted",
            "retry_after_seconds": retry_plat or retry_tok or retry_ch,
        }), 429

    # Fast ack (<250ms): enqueue into outbound_messages and return accepted
    from worker import enqueue_inbound_turn
    turn_id = enqueue_inbound_turn("telegram", str(chat_id), text)
    return jsonify({"status": "accepted", "turn_id": turn_id}), 200


@app.route("/webhooks/twilio-email", methods=["POST"])
def webhook_twilio_email():
    """Twilio Verify / Sendgrid email event webhook."""
    secret = os.getenv("TWILIO_EMAIL_WEBHOOK_SECRET", "")
    if is_placeholder_secret(secret):
        logger.warning("Unconfigured twilio-email webhook rejected")
        return jsonify({"error": "Forbidden: Email event webhook unconfigured"}), 403

    sig = request.headers.get("X-Twilio-Email-Event-Webhook-Signature", "")
    if not sig or not hmac.compare_digest(sig, secret):
        logger.warning("Unauthenticated twilio-email webhook rejected")
        return jsonify({"error": "Forbidden: Invalid signature"}), 403

    payload = request.get_json(silent=True) or {}
    logger.info("Received authenticated email event webhook")
    return jsonify({"status": "received"}), 200


@app.route("/webhooks/stripe", methods=["POST"])
def webhook_stripe():
    """Stripe webhook with signature verification, production safety, and crediting."""
    import stripe
    import uuid
    payload = request.get_data()
    sig_header = request.headers.get("Stripe-Signature", "")

    secret = settings.stripe_webhook_secret
    using_placeholder = is_placeholder_secret(secret)

    if using_placeholder:
        # Mock events ONLY when ENVIRONMENT != production AND strict testing mock flag is active
        if not _is_mock_webhook_allowed():
            logger.critical("Stripe webhook received without valid secret and test mocks not permitted — rejecting")
            return jsonify({"error": "Stripe webhook not configured"}), 503

        raw_event = request.get_json(silent=True)
        if raw_event is None:
            raw_event = {"id": f"evt_mock_{int(time.time())}", "type": "checkout.session.completed"}
        elif not isinstance(raw_event, dict):
            return jsonify({"error": "Invalid event payload"}), 400
        event = raw_event
    else:
        if not sig_header:
            logger.warning(f"Stripe signature verification failed: Missing Stripe-Signature header from {request.remote_addr}")
            return jsonify({"error": "Invalid signature"}), 400
        try:
            event = stripe.Webhook.construct_event(
                payload, sig_header, secret
            )
        except Exception as e:
            logger.warning(f"Stripe signature verification failed: {e}")
            return jsonify({"error": "Invalid signature"}), 400

    if not isinstance(event, dict):
        return jsonify({"error": "Invalid event payload"}), 400

    event_id = event.get("id", "")
    if not check_and_record_event(event_id, "stripe"):
        logger.info(f"Duplicate Stripe event {event_id} ignored.")
        return jsonify({"status": "duplicate"}), 200

    event_type = event.get("type", "")
    logger.info(f"Processing Stripe event: {event_type} ({event_id})")

    if event_type in ("checkout.session.completed", "invoice.payment_succeeded"):
        # Credit / subscription renewal logic — binds off PaymentLink metadata
        data_obj = event.get("data", {}).get("object", {})
        amount_total = data_obj.get("amount_total", 0)
        meta = data_obj.get("metadata", {}) or {}

        # ── Only credit money that has actually been collected ────────────────
        # checkout.session.completed means the CHECKOUT finished, not that the
        # payment settled: for asynchronous methods (bank debit, some wallets)
        # the session completes while payment_status is still 'unpaid'. Nothing
        # in this handler looked at payment_status, so an unpaid session granted
        # credits and unlocked a lead immediately. Stripe's own guidance is to
        # fulfil only on payment_status == 'paid'.
        #
        # invoice.payment_succeeded has no payment_status field; it is emitted
        # only once an invoice is paid, so it is already the settled case.
        if event_type == "checkout.session.completed":
            pay_status = data_obj.get("payment_status")
            if pay_status != "paid":
                logger.warning(
                    "Stripe checkout %s completed but payment_status=%r — not crediting "
                    "(contractor=%s plan=%s). Will credit when the payment settles.",
                    event_id, pay_status, meta.get("contractor_id", ""), meta.get("plan_id", ""),
                )
                return jsonify({"status": "awaiting_payment", "event_id": event_id}), 200
        contractor_id = meta.get("contractor_id", "") or data_obj.get("customer", "")
        plan_id = meta.get("plan_id", "")

        credits_raw = meta.get("credits", settings.credits_per_payment)
        try:
            credits = int(credits_raw)
        except (TypeError, ValueError):
            credits = settings.credits_per_payment

        plan_obj = None
        if plan_id:
            from pricing import get_plan
            plan_obj = get_plan(plan_id)
            if plan_obj:
                if credits != plan_obj.credits:
                    logger.critical(
                        f"Stripe metadata credits mismatch: got {credits}, expected {plan_obj.credits} for plan {plan_id}"
                    )
                    credits = plan_obj.credits

        # M-04: Bound credits strictly to max plan limit (40) to prevent unauthenticated credit inflation
        credits = min(max(credits, 1), 40)

        # ── Reconcile what was actually charged against the plan price ────────
        # amount_total was read and written to the audit log but never compared
        # to the plan, so a wrong amount credited exactly as happily as a right
        # one. The webhook is signature-verified, so this cannot be forged — the
        # value is knowing when a real event does not match, which means either
        # a mis-configured price, a discount that was not intended, or a bug on
        # the Stripe side. Alert loudly; do NOT block, because legitimate
        # discounts and proration are expected to differ.
        if plan_obj and amount_total:
            expected_cents = plan_obj.monthly_price_cents
            if int(amount_total) < int(expected_cents):
                logger.critical(
                    "Stripe amount mismatch: charged %s cents but %s costs %s cents "
                    "(contractor=%s event=%s) — crediting anyway, investigate pricing config",
                    amount_total, plan_id, expected_cents, contractor_id, event_id,
                )

        lead_id = meta.get("lead_id", "")

        # ── A renewal is owned by simulate_renewal, which implements the documented
        #    NO-ROLLOVER policy by SETTING the balance to the plan's credits.
        #    This block used to run AFTER apply_payment_credit, so on every renewal
        #    the credits were ADDED and then immediately overwritten: the balance
        #    moved once, but audit_log recorded TWO grants (payment_received with
        #    +credits, then subscription_renewed with +plan.credits), over-reporting
        #    what the customer was actually given. Run the renewal first and let it
        #    own the credit movement. Fall back to a direct credit when there is no
        #    active subscription for it to renew — the customer paid either way, so
        #    a failed renewal must never leave them uncredited.
        renewal_owns_credit = False
        if event_type == "invoice.payment_succeeded" and plan_id and contractor_id:
            from subscriptions import SubscriptionManager
            _renewal = SubscriptionManager.simulate_renewal(contractor_id)
            renewal_owns_credit = not _renewal.get("error")
            if renewal_owns_credit:
                logger.info(
                    f"Renewal applied: contractor={contractor_id} tier={_renewal.get('tier')} "
                    f"{_renewal.get('credits')} credits (no rollover, balance reset by renewal)"
                )
            else:
                logger.warning(
                    f"Renewal event {event_id} for {contractor_id} but simulate_renewal said "
                    f"{_renewal.get('error')!r} — falling back to a direct payment credit"
                )

        # Credits are applied directly only when the renewal did not already set the
        # balance. A named lead is still unlocked either way.
        if contractor_id and (not renewal_owns_credit or lead_id):
            result = apply_payment_credit(
                contractor_id=contractor_id,
                credits=0 if renewal_owns_credit else max(credits, 1),
                lead_id=lead_id,
            )
            if result.get("error"):
                # REL-01: the event was recorded as processed at the top of this
                # handler, BEFORE the credit write. If the write failed and we
                # still returned 200, that idempotency row would close the only
                # recovery path — Stripe would believe the event was handled and
                # never retry, silently losing the paid money. Release the row
                # and return 5xx so Stripe retries the delivery.
                logger.error(
                    f"Payment credit failed for {contractor_id}: {result['error']} "
                    f"— releasing event {event_id} so Stripe retries"
                )
                state_store.release_processed_event(event_id, "stripe")
                return jsonify({
                    "status": "failed",
                    "event_id": event_id,
                    "error": "payment credit failed; event released for retry",
                }), 500
            granted = 0 if renewal_owns_credit else max(credits, 1)
            logger.info(
                f"Payment credited: contractor={contractor_id} +{granted} credits "
                f"(balance={result.get('balance')}), lead_unlocked={result.get('unlocked')}"
            )

            # Record payment_received into audit_log. delta_credits is 0 when the
            # renewal already moved the balance — the renewal writes its own
            # 'subscription_renewed' row, and recording the same credits here too is
            # what made the ledger over-report what the customer received.
            conn = state_store._get_conn()
            conn.execute(
                "INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, delta_credits, notes, created_at) "
                "VALUES (?, ?, 'payment_received', ?, ?, ?, datetime('now'))",
                (str(uuid.uuid4()), contractor_id, amount_total, granted, f"Stripe event {event_id}")
            )
            conn.commit()
        else:
            logger.info(f"Payment confirmed for customer {data_obj.get('customer', '')} — no contractor binding in metadata")

    return jsonify({"status": "success", "event_id": event_id}), 200


# --- Consumer lead intake (front door for frontend/consumer.html) -------------
# Public and unauthenticated BY DESIGN: the consumer form is how a homeowner
# enters the system, and a homeowner has no account. It therefore trusts
# nothing the client sends:
#   - no tenant_id is accepted — the lead is written UNASSIGNED, so a caller
#     cannot plant a lead into another tenant's pipeline;
#   - consent must be explicitly true, and the exact checkbox copy the client
#     rendered is hashed into consent_record (same artifact /api/consent writes);
#   - the phone is parsed and normalized with phonenumbers exactly as
#     /api/consent does, so the lead row and its consent_record key on the
#     identical E.164 value.
# Status codes are honest: 201 created, 409 duplicate, 429 rate limited, 400
# invalid, 500 on write failure. A failure never returns 2xx, because the client
# renders its success screen only on 2xx (frontend/assets/js/consumer.js).
INTAKE_CAPACITY = 5
INTAKE_FILL_RATE = 5.0 / 3600.0
_intake_limiters: dict = {}
_intake_limiters_lock = __import__("threading").Lock()


def _get_intake_limiter(ip: str) -> TokenBucketRateLimiter:
    with _intake_limiters_lock:
        if ip not in _intake_limiters:
            _intake_limiters[ip] = TokenBucketRateLimiter(capacity=INTAKE_CAPACITY, fill_rate=INTAKE_FILL_RATE)
        return _intake_limiters[ip]


def _clean_intake_field(value, limit: int) -> str:
    """Strip control chars, HTML-escape and truncate one free-text intake field."""
    import html as _html
    if not isinstance(value, str):
        return ""
    return _html.escape(re.sub(r"[\r\n\t\x00-\x1f]", " ", value).strip()[:limit])


@app.route("/api/leads/intake", methods=["POST"])
def consumer_lead_intake():
    """Create an unassigned lead plus its TCPA consent record from the consumer form."""
    import json as _json
    import secrets as _secrets
    import uuid as _uuid
    import phonenumbers
    from phonenumbers import PhoneNumberFormat
    from api.consent import DEFAULT_CONSENT_COPY
    from state_store import is_opted_out

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON request body"}), 400

    ip = request.remote_addr or "127.0.0.1"
    if not _get_intake_limiter(ip).consume(1):
        logger.warning(f"Lead intake rate limit exceeded for IP: {ip}")
        return jsonify({"error": "Too many requests. Please try again later."}), 429

    # Consent is the legal precondition for every message downstream — check it first.
    if data.get("consent") is not True:
        return jsonify({
            "error": "Consent checkbox must be checked to receive SMS messages",
            "missing_element": "consent",
        }), 400

    phone_val = data.get("phone")
    if not isinstance(phone_val, str) or not phone_val.strip():
        return jsonify({"error": "Phone number is required", "missing_element": "phone"}), 400
    try:
        parsed = phonenumbers.parse(phone_val.strip(), "US")
        if not phonenumbers.is_valid_number(parsed):
            return jsonify({"error": "Invalid phone number format", "missing_element": "phone_format"}), 400
        e164_phone = phonenumbers.format_number(parsed, PhoneNumberFormat.E164)
    except Exception:
        return jsonify({"error": "Invalid phone number format", "missing_element": "phone_format"}), 400

    if is_opted_out(e164_phone):
        return jsonify({
            "error": "Phone number is opted out; recipient must text UNSTOP to re-opt in",
            "status": "opted_out",
        }), 400

    name = _clean_intake_field(data.get("name"), 100)
    if not name:
        return jsonify({"error": "Name is required", "missing_element": "name"}), 400

    raw_copy = data.get("copy")
    if raw_copy is not None and not isinstance(raw_copy, str):
        return jsonify({"error": "copy must be a string"}), 400

    conn = state_store._get_conn()
    existing = conn.execute(
        "SELECT lead_id FROM lead WHERE phone_e164 = ? LIMIT 1", (e164_phone,)
    ).fetchone()
    if existing:
        # lead.phone_e164 carries a UNIQUE index, so a second row is impossible;
        # report that honestly instead of surfacing an integrity error.
        return jsonify({
            "error": "A request for this phone number was already received",
            "status": "already_received",
            "lead_id": existing[0],
        }), 409

    lead_id = f"lead_{_uuid.uuid4().hex[:12]}"
    consent_id = f"cns_{_secrets.token_hex(6)}"
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    copy_hash = hashlib.sha256((raw_copy or DEFAULT_CONSENT_COPY).strip()[:1000].encode()).hexdigest()
    user_agent = (request.headers.get("User-Agent", "unknown"))[:200]

    lead_data = {
        "name": name,
        "contact": name,
        "phone": e164_phone,
        "zip": _clean_intake_field(data.get("zip"), 10),
        "issue": _clean_intake_field(data.get("issue"), 120),
        "roof_size": _clean_intake_field(data.get("roof_size"), 60),
        "roof_age": _clean_intake_field(data.get("roof_age"), 60),
        "source": "consumer_web_form",
        "consent_source": "web_form",
    }

    try:
        with conn:
            # tenant_id is deliberately NULL: the lead is UNASSIGNED until a
            # contractor unlocks it. Never a client-supplied tenant.
            conn.execute(
                "INSERT INTO lead (lead_id, tenant_id, vertical, lead_data, quality_score, "
                "status, price_tier, phone_e164, consent_at, consent_source) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (lead_id, None, "roofing", _json.dumps(lead_data), 0.0, "new",
                 "standard", e164_phone, now, "web_form"),
            )
            conn.execute(
                "INSERT INTO consent_record (consent_id, phone, checkbox_copy_hash, consent_at, ip, user_agent) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (consent_id, e164_phone, copy_hash, now, ip, user_agent),
            )
    except Exception as e:
        logger.error(f"Consumer intake write failed for {lead_id}: {e}")
        try:
            conn.rollback()
        except Exception:
            pass
        return jsonify({"error": "Could not record your request. Please try again."}), 500

    logger.info(f"Consumer lead intake: {lead_id} ({e164_phone}) from {ip}")

    # Kick off the conversation. The success panel on the consumer page says
    # "Sent. A roofer will text you within 5 minutes.", but nothing on this path
    # ever produced a message: the handler wrote the lead and the consent record
    # and returned, so a homeowner who filled in the form was told a text was
    # coming and then heard nothing. The inbound-SMS webhook already enqueues a
    # turn; do the same here so the web form and a text open the same way.
    #
    # Consent was verified above, so this is the one place the two paths may share.
    # Non-fatal by design: a queue failure must not lose the lead that was just
    # written, so it is logged and the caller still gets its 201.
    try:
        from worker import enqueue_inbound_turn
        opening = data.get("issue") or "roofing quote"
        size = _clean_intake_field(data.get("roof_size"), 60)
        age = _clean_intake_field(data.get("roof_age"), 60)
        detail = ", ".join(p for p in (opening, f"~{size} sq ft" if size else "", f"{age} years old" if age else "") if p)
        enqueue_inbound_turn("sms", e164_phone, f"Roofing request: {detail}")
    except Exception as enqueue_err:
        logger.error(f"Lead {lead_id} recorded but could not open a conversation: {enqueue_err}")

    return jsonify({
        "status": "created",
        "lead_id": lead_id,
        "consent_id": consent_id,
        "received_at": now,
    }), 201


# --- Static frontend serving (README "Option A": one process serves the whole app) ---
_PKG_DIR = os.path.dirname(os.path.abspath(__file__))
_FRONTEND_CANDIDATES = (
    os.path.join(_PKG_DIR, "frontend"),
    os.path.join(_PKG_DIR, "..", "frontend"),
)
FRONTEND_DIR = os.environ.get(
    "T2B_FRONTEND_DIR",
    next((p for p in _FRONTEND_CANDIDATES if os.path.isdir(p)), _FRONTEND_CANDIDATES[0]),
)
if os.path.isdir(FRONTEND_DIR):
    logger.info(f"Serving frontend from {FRONTEND_DIR}")


@app.route("/")
def serve_frontend_index():
    """Serve the landing page from the frontend directory."""
    index = os.path.join(FRONTEND_DIR, "index.html")
    if not os.path.isfile(index):
        return jsonify({"error": "frontend not installed", "hint": "set T2B_FRONTEND_DIR or deploy frontend/ next to the app"}), 404
    return send_from_directory(FRONTEND_DIR, "index.html")


@app.route("/<path:frontend_path>")
def serve_frontend_files(frontend_path: str):
    """Serve static frontend assets with a path-traversal guard."""
    root = os.path.normpath(FRONTEND_DIR)
    if frontend_path in ("sms-optin", "sms_optin"):
        return send_from_directory(FRONTEND_DIR, "sms_optin.html")

    full = os.path.normpath(os.path.join(root, frontend_path))
    if full != root and not full.startswith(root + os.sep):
        return send_from_directory(FRONTEND_DIR, "404.html"), 404
    if os.path.isdir(full):
        # directory URLs resolve to their index.html (e.g. /app/ -> app/index.html)
        full = os.path.join(full, "index.html")
    if not os.path.isfile(full):
        page_404 = os.path.join(FRONTEND_DIR, "404.html")
        if os.path.isfile(page_404):
            return send_from_directory(FRONTEND_DIR, "404.html"), 404
        abort(404)
    return send_from_directory(FRONTEND_DIR, os.path.relpath(full, root))


@app.route("/health", methods=["GET"])
@app.route("/api/health", methods=["GET"])
def health_check():
    """Health check endpoint for reverse proxies and load balancers."""
    from circuit_breaker import deepseek_breaker, gemini_breaker, findymail_breaker
    return jsonify({
        "status": "healthy",
        "service": "t2b-engine",
        "circuit": {
            "deepseek": deepseek_breaker.state.value.upper(),
            "gemini": gemini_breaker.state.value.upper(),
            "findymail": findymail_breaker.state.value.upper(),
        }
    }), 200


@app.route("/umami/<path:subpath>", methods=["GET", "POST"])
def proxy_umami(subpath):
    """Same-origin proxy route for Umami analytics."""
    return jsonify({"status": "deferred", "note": "Umami container deferred per B9-T5 spec"}), 200
