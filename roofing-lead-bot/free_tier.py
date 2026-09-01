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
