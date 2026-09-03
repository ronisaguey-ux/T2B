from flask import Blueprint, jsonify, g
from security.sessions import auth_required
from monitor import get_conversion_stats
from free_tier import TenantBudgetManager
from state_store import get_user_state

usage_bp = Blueprint("usage", __name__)


@usage_bp.route("/usage", methods=["GET"])
@auth_required
def get_usage():
    contractor_id = g.contractor_id or "demo_contractor_1"
    budget_state = get_user_state(f"budget:{contractor_id}")
    today = TenantBudgetManager._get_today_key()
    today_usage = budget_state.get(today, {})

    from state_store import _get_conn
    conn = _get_conn()
    try:
        sms_sent = conn.execute(
            "SELECT COUNT(*) FROM outbound_messages om JOIN lead l ON om.user_number = l.phone_e164 "
            "WHERE l.tenant_id = ? AND om.channel = 'sms'",
            (contractor_id,)
        ).fetchone()[0] or 0
    except Exception:
        sms_sent = 0

    try:
        tg_upgraded = conn.execute(
            "SELECT COUNT(*) FROM lead WHERE tenant_id = ? AND lead_data LIKE '%telegram%'",
            (contractor_id,)
        ).fetchone()[0] or 0
    except Exception:
        tg_upgraded = 0

    conv_rate = round((tg_upgraded / sms_sent), 4) if sms_sent > 0 else 0.0

    return jsonify({
        "contractor_id": contractor_id,
        "metrics": {
            "sms_sent": sms_sent,
            "telegram_upgraded": tg_upgraded,
            "sms_to_tg_conversion_rate": conv_rate,
        },
        "daily_budget": {
            "date": today,
            "llm_tokens_used": today_usage.get("llm_tokens", 0),
            "llm_tokens_cap": TenantBudgetManager.MAX_DAILY_LLM_TOKENS,
            "sms_sends_used": today_usage.get("sms_sends", 0),
            "sms_sends_cap": TenantBudgetManager.MAX_DAILY_SMS,
            "telegram_sends_used": today_usage.get("telegram_sends", 0),
            "telegram_sends_cap": TenantBudgetManager.MAX_DAILY_TELEGRAM,
        }
    }), 200
