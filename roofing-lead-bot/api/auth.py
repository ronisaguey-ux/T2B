import logging
import uuid
from flask import Blueprint, request, jsonify, make_response, g
from security.passwords import hash_password, verify_password
from security.sessions import create_session_token, auth_required
from security.otp import request_otp, verify_otp
from security.csrf import set_csrf_cookie, CSRF_COOKIE
from state_store import _get_conn

logger = logging.getLogger("api.auth")
auth_bp = Blueprint("auth", __name__)


@auth_bp.route("/auth/register", methods=["POST"])
def register():
    data = request.get_json(silent=True) or {}
    email = data.get("email", "").strip().lower()
    password = data.get("password", "")
    phone = data.get("phone", "").strip()
    business_name = data.get("business_name", "").strip() or "Contractor Business"

    if not email or "@" not in email:
        return jsonify({"error": "Valid email is required"}), 400
    if not password or len(password) < 8:
        return jsonify({"error": "Password must be at least 8 characters"}), 400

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
        return jsonify({"error": "An account with this email already exists"}), 409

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
    resp.set_cookie(
        "t2b_session",
        token,
        httponly=True,
        samesite="Lax",
        secure=False,
        max_age=86400 * 7
    )
    set_csrf_cookie(resp)
    return resp


@auth_bp.route("/auth/login", methods=["POST"])
def login():
    data = request.get_json(silent=True) or {}
    email = data.get("email", "").strip().lower()
    password = data.get("password", "")

    if not email or not password:
        return jsonify({"error": "Email and password are required"}), 400

    conn = _get_conn()
    row = conn.execute(
        "SELECT contractor_id, password_hash, phone, business_name, credit_balance FROM contractor_account WHERE email = ?",
        (email,)
    ).fetchone()

    if not row or not verify_password(password, row[1]):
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
    resp.set_cookie(
        "t2b_session",
        token,
        httponly=True,
        samesite="Lax",
        secure=False,
        max_age=86400 * 7
    )
    set_csrf_cookie(resp)
    return resp


@auth_bp.route("/auth/request-otp", methods=["POST"])
def api_request_otp():
    data = request.get_json(silent=True) or {}
    target = data.get("target", "").strip()
    channel = data.get("channel", "sms").lower()

    if not target:
        return jsonify({"error": "Target (phone or email) is required"}), 400

    result = request_otp(target, channel=channel)
    if not result.get("success"):
        return jsonify(result), 429 if "locked out" in result.get("error", "") else 400

    return jsonify(result), 200


@auth_bp.route("/auth/verify-otp", methods=["POST"])
def api_verify_otp():
    data = request.get_json(silent=True) or {}
    target = data.get("target", "").strip()
    code = data.get("code", "").strip()

    if not target or not code:
        return jsonify({"error": "Target and code are required"}), 400

    success, message = verify_otp(target, code)
    if not success:
        return jsonify({"success": False, "error": message}), 400

    return jsonify({"success": True, "message": message}), 200


@auth_bp.route("/auth/logout", methods=["POST"])
def logout():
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
