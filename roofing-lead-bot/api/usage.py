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
    stats = get_conversion_stats()
    budget_state = get_user_state(f"budget:{contractor_id}")
    today = TenantBudgetManager._get_today_key()
    today_usage = budget_state.get(today, {})

    return jsonify({
        "contractor_id": contractor_id,
        "metrics": {
            "sms_sent": stats.get("sms_sent", 0),
            "telegram_upgraded": stats.get("telegram_upgraded", 0),
            "sms_to_tg_conversion_rate": stats.get("sms_to_tg_conversion_rate", 0.0),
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
