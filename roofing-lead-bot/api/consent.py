import hashlib
import json
import logging
import secrets
import time
from datetime import datetime
from flask import Blueprint, request, jsonify, g
import phonenumbers
from phonenumbers import PhoneNumberFormat
from state_store import _get_conn
from security.sessions import auth_required

logger = logging.getLogger("api.consent")
consent_bp = Blueprint("consent", __name__)


@consent_bp.route("/consent", methods=["POST"])
def capture_consent():
    """Capture 10DLC compliant SMS consent from web form."""
    data = request.get_json(silent=True) or {}
    checkbox = data.get("checkbox")
    if not checkbox:
        return jsonify({
            "error": "Consent checkbox must be checked to receive SMS messages",
            "missing_element": "checkbox"
        }), 400

    phone_raw = data.get("phone", "").strip()
    if not phone_raw:
        return jsonify({"error": "Phone number is required", "missing_element": "phone"}), 400

    try:
        parsed = phonenumbers.parse(phone_raw, "US")
        if not phonenumbers.is_valid_number(parsed):
            return jsonify({"error": "Invalid phone number format", "missing_element": "phone_format"}), 400
        e164_phone = phonenumbers.format_number(parsed, PhoneNumberFormat.E164)
    except Exception as e:
        return jsonify({"error": "Invalid phone number format", "details": str(e)}), 400

    copy_text = data.get("copy", "I agree to receive recurring automated promotional and personalized marketing text messages (e.g. estimate follow-ups) from T2B Engine. Consent is not a condition of any purchase. Reply HELP for help and STOP to cancel. Msg frequency varies. Msg & data rates may apply.")
    copy_hash = hashlib.sha256(copy_text.strip().encode()).hexdigest()
    client_ip = request.remote_addr or "127.0.0.1"
    user_agent = request.headers.get("User-Agent", "unknown")
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    consent_id = f"cns_{secrets.token_hex(6)}"

    conn = _get_conn()
    with conn:
        conn.execute(
            "INSERT INTO consent_record (consent_id, phone, checkbox_copy_hash, consent_at, ip, user_agent) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (consent_id, e164_phone, copy_hash, now, client_ip, user_agent)
        )
        conn.execute(
            "UPDATE lead SET consent_at = ?, consent_source = 'web_form' "
            "WHERE json_extract(lead_data, '$.phone') = ? OR lead_id = ?",
            (now, e164_phone, e164_phone)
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
    """Retrieve privacy and compliance record for a phone number."""
    conn = _get_conn()
    consent_rows = conn.execute(
        "SELECT consent_id, phone, checkbox_copy_hash, consent_at, ip FROM consent_record WHERE phone = ?",
        (phone,)
    ).fetchall()

    optout_rows = conn.execute(
        "SELECT ledger_id, phone, action, ts, evidence FROM optout_ledger WHERE phone = ?",
        (phone,)
    ).fetchall()

    lead_row = conn.execute(
        "SELECT lead_id, tenant_id, status, consent_at, optout_at FROM lead "
        "WHERE json_extract(lead_data, '$.phone') = ? OR lead_id = ?",
        (phone, phone)
    ).fetchone()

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
        } if lead_row else None
    }), 200


@consent_bp.route("/privacy/<phone>", methods=["DELETE"])
@auth_required
def delete_privacy_data(phone: str):
    """CCPA-style deletion: redacts PII from lead and user_state, preserves immutable compliance ledgers."""
    conn = _get_conn()
    with conn:
        # Redact PII in lead
        conn.execute(
            "UPDATE lead SET lead_data = json_set(lead_data, '$.phone', '[REDACTED]', '$.email', '[REDACTED]', '$.name', '[REDACTED]') "
            "WHERE json_extract(lead_data, '$.phone') = ? OR lead_id = ?",
            (phone, phone)
        )
        # Delete user_state
        conn.execute("DELETE FROM user_state WHERE channel_key = ?", (phone,))

    logger.info(f"Redacted raw PII for phone {phone} per privacy request")
    return jsonify({
        "status": "success",
        "deleted_pii_for": phone,
        "compliance_ledger_retained": True
    }), 200
