import logging
import re
import uuid
from flask import Blueprint, request, jsonify, make_response, g
from security.passwords import hash_password, verify_password
from security.sessions import create_session_token, verify_session_token, auth_required
from security.otp import request_otp, verify_otp
from security.csrf import set_csrf_cookie, CSRF_COOKIE
from state_store import _get_conn
from rate_limiter import check_sliding_rate_limit
from config import settings

logger = logging.getLogger("api.auth")
auth_bp = Blueprint("auth", __name__)

# M-01: Constant dummy Argon2id hash to ensure uniform execution timing (~138ms)
# regardless of whether an account exists.
_DUMMY_HASH = hash_password("timing_dummy_constant_pad_pass_99!")


def _is_request_secure() -> bool:
    """L-03: Determine if cookie Secure flag should be set based on environment and protocol headers."""
    return (
        settings.environment.lower() == "production"
        or request.is_secure
        or request.headers.get("X-Forwarded-Proto") == "https"
    )


@auth_bp.route("/auth/register", methods=["POST"])
def register():
    ip = request.remote_addr or "127.0.0.1"
    allowed, retry = check_sliding_rate_limit(f"reg:{ip}", 3, 3600)
    if not allowed:
        return jsonify({"error": "Registration rate limit exceeded", "retry_after": retry}), 429, {"Retry-After": str(retry)}

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid JSON request body"}), 400

    raw_email = data.get("email")
    raw_password = data.get("password")
    raw_phone = data.get("phone", "")
    raw_bname = data.get("business_name", "")

    if not isinstance(raw_email, str) or not isinstance(raw_password, str):
        return jsonify({"error": "Valid email and password (minimum 8 chars) required"}), 400

    email = re.sub(r"[\r\n\t\x00-\x1f]", "", raw_email).strip().lower()
    password = raw_password
    phone = re.sub(r"[\r\n\t\x00-\x1f]", "", str(raw_phone)).strip() if isinstance(raw_phone, str) else ""
    business_name = (re.sub(r"[\r\n\t\x00-\x1f]", "", str(raw_bname)).strip()[:100] if isinstance(raw_bname, str) else "Contractor Business") or "Contractor Business"

    if not email or "@" not in email:
        return jsonify({"error": "Valid email is required"}), 400
    if not password or len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters"}), 400

    # L-06: Check disposable email domains to prevent trial farming
    domain = email.split("@")[-1].strip().lower()
    from disposable_domains import DISPOSABLE_DOMAINS
    if domain in DISPOSABLE_DOMAINS:
        return jsonify({"error": "Disposable email addresses are not allowed for registration"}), 400

    contractor_id = f"ct_{uuid.uuid4().hex[:12]}"
    pw_hash = hash_password(password)

    conn = _get_conn()
    try:
        with conn:
            conn.execute(
                """INSERT INTO contractor_account 
                   (contractor_id, email, password_hash, phone, business_name, credit_balance)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (contractor_id, email, pw_hash, phone, business_name, 3)  # 3 trial credits
            )
            conn.execute(
                """INSERT OR REPLACE INTO tenant 
                   (tenant_id, business_name, vertical, subscription_tier)
                   VALUES (?, ?, 'roofing', 'trial')""",
                (contractor_id, business_name)
            )
    except Exception as e:
        logger.warning(f"Registration conflict for {email}: {e}")
        # 400 + generic body: must not reveal whether the email is registered
        return jsonify({"error": "Registration could not be completed. Check your details and try again."}), 400

    from free_tier import TrialManager
    TrialManager.grant_trial(contractor_id)

    token = create_session_token({
        "contractor_id": contractor_id,
        "tenant_id": contractor_id,
        "email": email,
        "business_name": business_name,
    })

    resp = make_response(jsonify({
        "success": True,
        "message": "Registration successful",
        "token": token,
        "contractor": {
            "contractor_id": contractor_id,
            "email": email,
            "business_name": business_name,
            "credit_balance": 3
        }
    }), 201)
    is_secure = _is_request_secure()
    resp.set_cookie(
        "t2b_session",
        token,
        httponly=True,
        samesite="Lax",
        secure=is_secure,
        max_age=86400 * 7
    )
    set_csrf_cookie(resp)
    return resp


@auth_bp.route("/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Email and password are required"}), 400

    raw_email = data.get("email")
    raw_password = data.get("password")
    if not isinstance(raw_email, str) or not isinstance(raw_password, str):
        return jsonify({"error": "Email and password are required"}), 400

    email = re.sub(r"[\r\n\t\x00-\x1f]", "", raw_email).strip().lower()
    password = raw_password

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400

    ip = request.remote_addr or "127.0.0.1"
    allowed_ip, retry_ip = check_sliding_rate_limit(f"login_ip:{ip}", 30, 300)
    if not allowed_ip:
        return jsonify({"error": "Too many failed login attempts", "retry_after": retry_ip}), 429, {"Retry-After": str(retry_ip)}

    allowed, retry = check_sliding_rate_limit(f"login:{ip}:{email}", 5, 300)
    if not allowed:
        return jsonify({"error": "Too many failed login attempts", "retry_after": retry}), 429, {"Retry-After": str(retry)}

    conn = _get_conn()
    row = conn.execute(
        "SELECT contractor_id, password_hash, phone, business_name, credit_balance FROM contractor_account WHERE email = ?",
        (email,)
    ).fetchone()

    # M-01: Constant-time verification: Always run Argon2id verify, even when user is nonexistent
    pw_hash = row[1] if row else _DUMMY_HASH
    is_valid = verify_password(password, pw_hash)

    if not row or not is_valid:
        return jsonify({"error": "Invalid email or password"}), 401

    contractor_id, _, phone, business_name, credit_balance = row
    token = create_session_token({
        "contractor_id": contractor_id,
        "tenant_id": contractor_id,
        "email": email,
        "business_name": business_name,
    })

    resp = make_response(jsonify({
        "success": True,
        "message": "Login successful",
        "token": token,
        "contractor": {
            "contractor_id": contractor_id,
            "email": email,
            "business_name": business_name,
            "credit_balance": credit_balance,
            "phone": phone
        }
    }), 200)
    is_secure = _is_request_secure()
    resp.set_cookie(
        "t2b_session",
        token,
        httponly=True,
        samesite="Lax",
        secure=is_secure,
        max_age=86400 * 7
    )
    set_csrf_cookie(resp)
    return resp


@auth_bp.route("/auth/request-otp", methods=["POST"])
def api_request_otp():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid request body"}), 400

    raw_target = data.get("target")
    if not isinstance(raw_target, str) or not raw_target.strip():
        return jsonify({"error": "Target (phone or email) is required"}), 400

    raw_channel = data.get("channel", "sms")
    if not isinstance(raw_channel, str):
        return jsonify({"error": "Channel must be a string"}), 400

    target = re.sub(r"[\r\n\t\x00-\x1f]", "", raw_target).strip()
    channel = raw_channel.strip().lower()

    if channel not in ("sms", "phone"):
        return jsonify({"error": f"Channel '{channel}' is not supported. Please use SMS.", "channel": "sms"}), 400

    ip = request.remote_addr or "127.0.0.1"
    allowed_ip, retry_ip = check_sliding_rate_limit(f"otp_ip:{ip}", 10, 86400)
    if not allowed_ip:
        return jsonify({"error": "Daily OTP request limit exceeded for this IP", "retry_after": retry_ip}), 429, {"Retry-After": str(retry_ip)}

    target_norm = re.sub(r"[\r\n\t\x00-\x1f]", "", raw_target).strip().lower()
    allowed_target, retry_target = check_sliding_rate_limit(f"otp_target:{target_norm}", 3, 300)
    if not allowed_target:
        return jsonify({
            "error": "OTP request rate limit exceeded (maximum 3 requests per 300 seconds)",
            "retry_after": retry_target
        }), 429, {"Retry-After": str(retry_target)}

    result = request_otp(target, channel=channel)
    if not result.get("success"):
        status = 429 if "locked out" in result.get("error", "").lower() else 400
        headers = {}
        if "retry_after_seconds" in result:
            headers["Retry-After"] = str(result["retry_after_seconds"])
        return jsonify(result), status, headers

    return jsonify(result), 200


@auth_bp.route("/auth/verify-otp", methods=["POST"])
def api_verify_otp():
    ip = request.remote_addr or "127.0.0.1"
    allowed_ip, retry_ip = check_sliding_rate_limit(f"otp_verify_ip:{ip}", 30, 300)
    if not allowed_ip:
        return jsonify({"error": "Verification rate limit exceeded", "retry_after": retry_ip}), 429, {"Retry-After": str(retry_ip)}

    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify({"error": "Invalid request body"}), 400

    raw_target = data.get("target")
    raw_code = data.get("code")
    if not isinstance(raw_target, str) or not isinstance(raw_code, str):
        return jsonify({"error": "Target and code are required"}), 400

    target = re.sub(r"[\r\n\t\x00-\x1f]", "", raw_target).strip()
    code = re.sub(r"[\r\n\t\x00-\x1f]", "", raw_code).strip()

    if not target or not code:
        return jsonify({"error": "Target and code are required"}), 400

    success, message = verify_otp(target, code)
    if not success:
        status_code = 429 if "locked out" in message.lower() else 400
        return jsonify({"success": False, "error": message}), status_code

    # Ensure contractor account exists and issue real session token
    conn = _get_conn()
    row = conn.execute(
        "SELECT contractor_id, email, phone, business_name, credit_balance FROM contractor_account WHERE phone = ? OR email = ?",
        (target, target)
    ).fetchone()

    if row:
        cid, email, phone, bname, bal = row
    else:
        cid = f"ct_{uuid.uuid4().hex[:12]}"
        email = target if "@" in target else f"{target}@contractor.t2b.ai"
        phone = target if "@" not in target else ""
        bname = "Contractor Business"
        bal = 3
        with conn:
            conn.execute(
                "INSERT INTO contractor_account (contractor_id, email, phone, business_name, credit_balance) "
                "VALUES (?, ?, ?, ?, ?)",
                (cid, email, phone, bname, bal)
            )
            conn.execute(
                "INSERT OR REPLACE INTO tenant (tenant_id, business_name, vertical, subscription_tier) "
                "VALUES (?, ?, 'roofing', 'trial')",
                (cid, bname)
            )
        from free_tier import TrialManager
        TrialManager.grant_trial(cid)

    token = create_session_token({
        "contractor_id": cid,
        "tenant_id": cid,
        "email": email,
        "business_name": bname,
    })

    resp = make_response(jsonify({
        "success": True,
        "message": message,
        "token": token,
        "contractor": {
            "contractor_id": cid,
            "email": email,
            "phone": phone,
            "business_name": bname,
            "credit_balance": bal
        }
    }), 200)

    is_secure = _is_request_secure()
    resp.set_cookie(
        "t2b_session",
        token,
        httponly=True,
        samesite="Lax",
        secure=is_secure,
        max_age=86400 * 7
    )
    set_csrf_cookie(resp)
    return resp


@auth_bp.route("/auth/logout", methods=["POST"])
def logout():
    # Bump the caller's session_epoch so ALL of their outstanding tokens
    # (stateless, 7-day TTL) become invalid — real revocation instead of
    # just deleting the browser cookie.
    token = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
    elif "t2b_session" in request.cookies:
        token = request.cookies.get("t2b_session")
    if token:
        payload = verify_session_token(token)
        if payload:
            cid = payload.get("contractor_id") or payload.get("tenant_id") or payload.get("user_id")
            if cid:
                try:
                    conn = _get_conn()
                    conn.execute(
                        "UPDATE contractor_account SET session_epoch = session_epoch + 1 WHERE contractor_id = ?",
                        (cid,)
                    )
                    conn.commit()
                except Exception as e:
                    logger.warning(f"Logout session_epoch bump failed for {cid}: {e}")
    resp = make_response(jsonify({"success": True, "message": "Logged out successfully"}), 200)
    resp.delete_cookie("t2b_session")
    resp.delete_cookie(CSRF_COOKIE)
    return resp


@auth_bp.route("/auth/me", methods=["GET"])
@auth_required
def get_me():
    contractor_id = g.contractor_id
    conn = _get_conn()
    row = conn.execute(
        "SELECT contractor_id, email, phone, business_name, credit_balance, created_at FROM contractor_account WHERE contractor_id = ?",
        (contractor_id,)
    ).fetchone()

    if not row:
        return jsonify({"error": "Contractor not found"}), 404

    resp = make_response(jsonify({
        "contractor_id": row[0],
        "email": row[1],
        "phone": row[2],
        "business_name": row[3],
        "credit_balance": row[4],
        "created_at": row[5]
    }), 200)
    set_csrf_cookie(resp)
    return resp
