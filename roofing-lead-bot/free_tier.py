"""Free tier: one free lead for new customers."""

import logging
from datetime import datetime, timedelta
from typing import Dict
from pricing import LeadQuality
from state_store import get_user_state, save_user_state

logger = logging.getLogger("free_tier")


class FreeTierManager:

    @staticmethod
    def grant_free_tier(tenant_id: str) -> Dict:
        tenant_state = get_user_state(tenant_id)
        tenant_state["free_tier_granted"] = True
        tenant_state["free_tier_expires_at"] = (datetime.now() + timedelta(days=14)).isoformat()
        tenant_state["free_lead_budget_used"] = False
        tenant_state["free_lead_standard_used"] = False
        tenant_state["free_lead_premium_discounted"] = False
        save_user_state(tenant_id, tenant_state)
        return {
            "success": True,
            "expires_at": tenant_state["free_tier_expires_at"],
            "offers": [
                {"quality": "budget", "price": "$0 (was $10)"},
                {"quality": "standard", "price": "$0 (was $30)"},
                {"quality": "premium", "price": "$20 (was $80) - 75% off"},
            ],
        }

    @staticmethod
    def is_free_tier_active(tenant_id: str) -> bool:
        tenant_state = get_user_state(tenant_id)
        if not tenant_state.get("free_tier_granted"):
            return False
        expires_at = tenant_state.get("free_tier_expires_at")
        if not expires_at:
            return False
        try:
            return datetime.fromisoformat(expires_at) > datetime.now()
        except (ValueError, TypeError) as e:
            logger.error(f"Corrupted free_tier_expires_at for {tenant_id}: {expires_at} — {e}")
            return False

    @staticmethod
    def use_free_lead(tenant_id: str, quality: LeadQuality) -> Dict:
        if not FreeTierManager.is_free_tier_active(tenant_id):
            return {"success": False, "error": "Free tier expired or not active"}

        tenant_state = get_user_state(tenant_id)
        field_map = {
            LeadQuality.BUDGET: "free_lead_budget_used",
            LeadQuality.STANDARD: "free_lead_standard_used",
            LeadQuality.PREMIUM: "free_lead_premium_discounted",
        }
        field = field_map[quality]
        if tenant_state.get(field):
            return {"success": False, "error": f"Free {quality.label} lead already claimed"}

        tenant_state[field] = True
        save_user_state(tenant_id, tenant_state)

        price_paid_cents = 2000 if quality == LeadQuality.PREMIUM else 0
        return {"success": True, "price_paid_cents": price_paid_cents}


class TenantBudgetManager:
    """Enforces daily abuse budgets per tenant: LLM tokens, outbound SMS, and Telegram."""
    MAX_DAILY_LLM_TOKENS = 50_000
    MAX_DAILY_SMS = 100
    MAX_DAILY_TELEGRAM = 500

    @staticmethod
    def _get_today_key() -> str:
        return datetime.now().strftime("%Y-%m-%d")

    @classmethod
    def check_and_consume_llm_tokens(cls, tenant_id: str, estimated_tokens: int = 400) -> tuple[bool, int]:
        """Check daily LLM budget. Returns (allowed: bool, retry_after_seconds: int)."""
        state = get_user_state(f"budget:{tenant_id}")
        today = cls._get_today_key()
        usage = state.get(today, {})
        used = usage.get("llm_tokens", 0)

        if used + estimated_tokens > cls.MAX_DAILY_LLM_TOKENS:
            now = datetime.now()
            midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            retry_after = int((midnight - now).total_seconds())
            return False, max(retry_after, 60)

        usage["llm_tokens"] = used + estimated_tokens
        state[today] = usage
        save_user_state(f"budget:{tenant_id}", state)
        return True, 0

    @classmethod
    def check_and_consume_channel_budget(cls, tenant_id: str, channel: str) -> tuple[bool, int]:
        """Check daily channel send budget. Returns (allowed: bool, retry_after_seconds: int)."""
        state = get_user_state(f"budget:{tenant_id}")
        today = cls._get_today_key()
        usage = state.get(today, {})

        max_limit = cls.MAX_DAILY_TELEGRAM if channel == 'telegram' else cls.MAX_DAILY_SMS
        counter_key = f"{channel}_sends"
        used = usage.get(counter_key, 0)

        if used + 1 > max_limit:
            now = datetime.now()
            midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            retry_after = int((midnight - now).total_seconds())
            return False, max(retry_after, 60)

        usage[counter_key] = used + 1
        state[today] = usage
        save_user_state(f"budget:{tenant_id}", state)
        return True, 0

