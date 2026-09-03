"""Contact request API endpoint with per-IP rate limiting and Telegram notification."""

import re
import uuid
import logging
import threading
import subprocess
import os
from flask import Blueprint, jsonify, request
from rate_limiter import TokenBucketRateLimiter
from state_store import _get_conn

logger = logging.getLogger("api.contact")
contact_bp = Blueprint("contact", __name__)

# 5 requests per hour (5 / 3600 tokens/sec)
CAPACITY = 5
FILL_RATE = 5.0 / 3600.0

_limiters = {}
_limiters_lock = threading.Lock()

EMAIL_REGEX = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _get_limiter(ip: str) -> TokenBucketRateLimiter:
    with _limiters_lock:
        if ip not in _limiters:
            _limiters[ip] = TokenBucketRateLimiter(capacity=CAPACITY, fill_rate=FILL_RATE)
        return _limiters[ip]


def _ensure_contact_table():
    conn = _get_conn()
    conn.execute(
        """CREATE TABLE IF NOT EXISTS contact_request (
            contact_id TEXT PRIMARY KEY,
            name TEXT,
            company TEXT,
            email TEXT,
            message TEXT,
            ip TEXT,
            created_at TEXT DEFAULT (datetime('now')),
            handled INTEGER DEFAULT 0
        )"""
    )
    conn.commit()


@contact_bp.route("/contact", methods=["POST"])
def submit_contact():
    ip = request.remote_addr or "127.0.0.1"
    limiter = _get_limiter(ip)

    if not limiter.consume(1):
        logger.warning(f"Contact rate limit exceeded for IP: {ip}")
        return jsonify({"error": "Too many contact submissions. Please try again later."}), 429

    data = request.get_json(silent=True) or {}
    name = str(data.get("name", "")).strip()
    company = str(data.get("company", "")).strip()
    email = str(data.get("email", "")).strip().lower()
    message = str(data.get("message", "")).strip()

    if not name or not email or not message:
        return jsonify({"error": "Name, email, and message are required"}), 400

    if not EMAIL_REGEX.match(email):
        return jsonify({"error": "Invalid email address format"}), 400

    _ensure_contact_table()
    contact_id = f"cnt_{uuid.uuid4().hex[:12]}"

    conn = _get_conn()
    with conn:
        conn.execute(
            """INSERT INTO contact_request 
               (contact_id, name, company, email, message, ip)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (contact_id, name, company, email, message, ip)
        )

    # Best-effort notification to Bob via tg_send.sh (env-gated to prevent test spam)
    if os.environ.get("T2B_TG_NOTIFY", "1") != "0":
        tg_script = "/home/roni/Roni_workspace/telebridge/tg_send.sh"
        if os.path.isfile(tg_script):
            try:
                notification = f"📬 New T2B Contact Inquiry\nName: {name}\nCompany: {company}\nEmail: {email}\nMsg: {message[:200]}"
                subprocess.run([tg_script, notification], timeout=3, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except Exception as e:
                logger.warning(f"Failed to send Telegram notification for contact {contact_id}: {e}")

    logger.info(f"Contact inquiry received: {contact_id} from {email} (IP: {ip})")
    return jsonify({
        "status": "success",
        "contact_id": contact_id,
        "message": "Contact inquiry received"
    }), 200
