from flask import Blueprint, request, jsonify, g
from security.sessions import auth_required
from security.csrf import csrf_protect
from state_store import _get_conn, get_user_state, save_user_state
from config import settings

settings_bp = Blueprint("settings", __name__)


@settings_bp.route("/settings", methods=["GET"])
@auth_required
def get_settings():
    contractor_id = g.contractor_id or "demo_contractor_1"
    conn = _get_conn()
    row = conn.execute(
        "SELECT email, phone, business_name FROM contractor_account WHERE contractor_id = ?",
        (contractor_id,)
    ).fetchone()

    state = get_user_state(f"settings:{contractor_id}")
    return jsonify({
        "contractor_id": contractor_id,
        "email": row[0] if row else "",
        "phone": row[1] if row else "",
        "business_name": row[2] if row else "",
        "telegram_bot_connected": bool(state.get("telegram_bot_connected", True)),
        "telegram_bot_username": state.get("telegram_bot_username", "t2b_sales_bot"),
        "twilio_configured": bool(settings.twilio_account_sid and not settings.twilio_account_sid.startswith("AC_placeholder")),
        "twilio_phone": row[1] if row else "",
        "agent_mode": state.get("agent_mode", "auto"),  # manual, auto, yolo
    }), 200


@settings_bp.route("/settings", methods=["POST"])
@auth_required
@csrf_protect
def update_settings():
    contractor_id = g.contractor_id or "demo_contractor_1"
    data = request.get_json(silent=True) or {}
    
    conn = _get_conn()
    with conn:
        if "business_name" in data or "phone" in data:
            conn.execute(
                """UPDATE contractor_account 
                   SET business_name = COALESCE(?, business_name), 
                       phone = COALESCE(?, phone) 
                   WHERE contractor_id = ?""",
                (data.get("business_name"), data.get("phone"), contractor_id)
            )

    state = get_user_state(f"settings:{contractor_id}")
    if "agent_mode" in data:
        state["agent_mode"] = data["agent_mode"]
    if "telegram_bot_username" in data:
        state["telegram_bot_username"] = data["telegram_bot_username"]
    save_user_state(f"settings:{contractor_id}", state)

    return jsonify({"success": True, "message": "Settings updated successfully"}), 200
