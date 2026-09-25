import html
import hashlib
import json
import logging
import secrets
import threading
import time
import uuid
from datetime import datetime
from flask import Blueprint, request, jsonify, g
import phonenumbers
from phonenumbers import PhoneNumberFormat
from rate_limiter import TokenBucketRateLimiter
from state_store import _get_conn, is_opted_out
from security.sessions import auth_required

logger = logging.getLogger("api.consent")
consent_bp = Blueprint("consent", __name__)

# 10 consent submissions per hour per IP (public form — bounds cross-tenant marking)
CAPACITY = 10
FILL_RATE = 10.0 / 3600.0

# The TCPA consent language a caller is assumed to have displayed when the
# request does not carry the exact copy it rendered. Single source of truth:
# /api/leads/intake hashes the same default, so the consent_record hash means
# the same thing whichever form captured it. 10DLC requires the disclosures
# below (recurring/automated, frequency, rates, HELP/STOP, not-a-condition).
DEFAULT_CONSENT_COPY = (
    "I agree to receive recurring automated promotional and personalized "
    "marketing text messages (e.g. estimate follow-ups) from T2B Engine. "
    "Consent is not a condition of any purchase. Reply HELP for help and "
    "STOP to cancel. Msg frequency varies. Msg & data rates may apply."
)

_limiters = {}
_limiters_lock = threading.Lock()

# A public form creates one bucket per client IP and NOTHING ever removed a key, so the map
# grew with the number of distinct visitors for the life of the process. The per-IP bucket
# itself is tiny, but on a public endpoint that is still unbounded memory an anonymous
# caller controls. Same class as the auth limiter in helpotron; fixed the same way.
_LIMITER_MAX_KEYS = 5_000


def _get_limiter(ip: str) -> TokenBucketRateLimiter:
    with _limiters_lock:
        if ip not in _limiters:
            # Bound the map: a bucket that has refilled to capacity is indistinguishable
            # from one that was never used, so it is safe to drop. A bucket that is still
            # draining its window is kept, so an active client never loses its limit.
            if len(_limiters) >= _LIMITER_MAX_KEYS:
                for k in [k for k, v in _limiters.items()
                          if getattr(v, "tokens", 0) >= CAPACITY]:
                    del _limiters[k]
                    if len(_limiters) < _LIMITER_MAX_KEYS:
                        break
            _limiters[ip] = TokenBucketRateLimiter(capacity=CAPACITY, fill_rate=FILL_RATE)
        return _limiters[ip]


@consent_bp.route("/consent", methods=["POST"])
def capture_consent():
    """Capture 10DLC compliant SMS consent from web form."""
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON request body"}), 400

    checkbox = data.get("checkbox")
    if not checkbox:
        return jsonify({
            "error": "Consent checkbox must be checked to receive SMS messages",
            "missing_element": "checkbox"
        }), 400

    ip = request.remote_addr or "127.0.0.1"
    limiter = _get_limiter(ip)
    if not limiter.consume(1):
        logger.warning(f"Consent rate limit exceeded for IP: {ip}")
        return jsonify({"error": "Too many consent submissions. Please try again later."}), 429

    phone_val = data.get("phone")
    if not isinstance(phone_val, str) or not phone_val.strip():
        return jsonify({"error": "Phone number is required as a string", "missing_element": "phone"}), 400

    phone_raw = phone_val.strip()

    try:
        parsed = phonenumbers.parse(phone_raw, "US")
        if not phonenumbers.is_valid_number(parsed):
            return jsonify({"error": "Invalid phone number format", "missing_element": "phone_format"}), 400
        e164_phone = phonenumbers.format_number(parsed, PhoneNumberFormat.E164)
    except Exception:
        # Never leak a raw exception string to the browser (same contract as the intake route).
        return jsonify({"error": "Invalid phone number format", "missing_element": "phone_format"}), 400

    # H-03 guard: Do not allow re-consenting a number that has opted out
    if is_opted_out(e164_phone):
        return jsonify({
            "error": "Phone number is opted out; recipient must text UNSTOP to re-opt in",
            "status": "opted_out"
        }), 400

    copy_val = data.get("copy")
    if copy_val is not None and not isinstance(copy_val, str):
        return jsonify({"error": "Copy must be a string"}), 400

    raw_copy = copy_val or DEFAULT_CONSENT_COPY
    # M-05: Sanitize markup from stored copy
    sanitized_copy = html.escape(raw_copy[:1000])
    copy_hash = hashlib.sha256(sanitized_copy.strip().encode()).hexdigest()
    client_ip = request.remote_addr or "127.0.0.1"
    user_agent = html.escape((request.headers.get("User-Agent", "unknown"))[:200])
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    consent_id = f"cns_{secrets.token_hex(6)}"

    conn = _get_conn()
    with conn:
        conn.execute(
            "INSERT INTO consent_record (consent_id, phone, checkbox_copy_hash, consent_at, ip, user_agent) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (consent_id, e164_phone, copy_hash, now, client_ip, user_agent)
        )
        # Only an authenticated caller may scope by tenant; the public form must
        # NOT trust a client-supplied tenant_id (cross-tenant write). Consent is
        # a per-phone compliance record: mark matching leads' FIRST consent only
        # (consent_at IS NULL) so an existing consent can never be overwritten.
        # AUTHZ-VULN-01: the lead UPDATE is TENANT-SCOPED or it does not run.
        #
        # This endpoint is a public web form, so it is deliberately
        # unauthenticated — and that is exactly why it must not touch lead rows:
        # there is no tenant in the request to scope by. The previous `else`
        # branch ran the same UPDATE with NO tenant predicate, so an anonymous
        # POST of any phone number stamped consent on EVERY tenant's lead with
        # that number — a forged TCPA compliance record — and, via the
        # `lead_id = ?` arm, on any lead at all, since the parameter is a phone.
        #
        # The legal artifact is the consent_record row written above, which
        # happens either way. Consent is resolved by phone at SEND time
        # (sequences.py), so a genuine opt-in still lets the lead be messaged —
        # it just no longer rewrites other tenants' rows to achieve it.
        caller_tenant = getattr(g, "contractor_id", None)
        if caller_tenant and isinstance(caller_tenant, str):
            conn.execute(
                "UPDATE lead SET consent_at = ?, consent_source = 'web_form' "
                "WHERE (json_extract(lead_data, '$.phone') = ? OR phone_e164 = ? OR lead_id = ?) AND tenant_id = ? AND consent_at IS NULL",
                (now, e164_phone, e164_phone, e164_phone, caller_tenant)
            )

    logger.info(f"Recorded 10DLC consent for phone {e164_phone} (id: {consent_id})")
    return jsonify({
        "status": "success",
        "consent_id": consent_id,
        "phone": e164_phone,
        "consent_at": now
    }), 200


@consent_bp.route("/privacy/<phone>", methods=["GET"])
@auth_required
def get_privacy_record(phone: str):
    """Retrieve privacy and compliance record for a phone number scoped to caller's tenant."""
    contractor_id = g.contractor_id
    conn = _get_conn()

    # H-01: Verify phone belongs to caller's tenant
    lead_row = conn.execute(
        "SELECT lead_id, tenant_id, status, consent_at, optout_at FROM lead "
        "WHERE (json_extract(lead_data, '$.phone') = ? OR phone_e164 = ? OR lead_id = ?) AND tenant_id = ?",
        (phone, phone, phone, contractor_id)
    ).fetchone()

    if not lead_row:
        return jsonify({"error": "Lead not found or access denied", "phone": phone}), 404

    consent_rows = conn.execute(
        "SELECT consent_id, phone, checkbox_copy_hash, consent_at, ip FROM consent_record WHERE phone = ?",
        (phone,)
    ).fetchall()

    optout_rows = conn.execute(
        "SELECT ledger_id, phone, action, ts, evidence FROM optout_ledger WHERE phone = ?",
        (phone,)
    ).fetchall()

    return jsonify({
        "phone": phone,
        "consents": [{"id": r[0], "hash": r[2], "consent_at": r[3], "ip": r[4]} for r in consent_rows],
        "optouts": [{"id": r[0], "action": r[2], "ts": r[3], "evidence": r[4]} for r in optout_rows],
        "lead": {
            "lead_id": lead_row[0],
            "tenant_id": lead_row[1],
            "status": lead_row[2],
            "consent_at": lead_row[3],
            "optout_at": lead_row[4]
        }
    }), 200


@consent_bp.route("/privacy/<phone>", methods=["DELETE"])
@auth_required
def delete_privacy_data(phone: str):
    """CCPA-style deletion: redacts PII from lead scoped strictly to caller's tenant."""
    contractor_id = g.contractor_id
    conn = _get_conn()

    # C-01: Guard lead lookup strictly to caller's tenant
    lead_row = conn.execute(
        "SELECT lead_id FROM lead "
        "WHERE (json_extract(lead_data, '$.phone') = ? OR phone_e164 = ? OR lead_id = ?) AND tenant_id = ?",
        (phone, phone, phone, contractor_id)
    ).fetchone()

    if not lead_row:
        return jsonify({"error": "Lead not found or access denied", "phone": phone}), 404

    lead_id = lead_row[0]
    with conn:
        # Redact PII in lead belonging to caller
        conn.execute(
            "UPDATE lead SET lead_data = json_set(lead_data, '$.phone', '[REDACTED]', '$.email', '[REDACTED]', '$.name', '[REDACTED]', '$.first_name', '[REDACTED]', '$.last_name', '[REDACTED]'), phone_e164 = NULL "
            "WHERE lead_id = ? AND tenant_id = ?",
            (lead_id, contractor_id)
        )
        # Delete user_state if scoped
        conn.execute("DELETE FROM user_state WHERE channel_key = ?", (phone,))

        # Audit log the deletion
        conn.execute(
            "INSERT INTO audit_log (log_id, tenant_id, action, delta_credits, notes, created_at) "
            "VALUES (?, ?, 'privacy_delete', 0, ?, datetime('now'))",
            (str(uuid.uuid4()), contractor_id, f"Redacted PII for lead {lead_id} ({hashlib.sha256(phone.encode()).hexdigest()[:10]})")
        )

    logger.info(f"Redacted raw PII for lead {lead_id} (phone: {phone}) requested by tenant {contractor_id}")
    return jsonify({
        "status": "success",
        "deleted_pii_for": phone,
        "lead_id": lead_id,
        "compliance_ledger_retained": True
    }), 200
