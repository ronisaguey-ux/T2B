"""Referral system with compounding discounts."""

import uuid
import logging
from typing import Dict
from state_store import _get_conn, get_user_state, save_user_state
from config import settings

logger = logging.getLogger("referral")
MAX_DISCOUNT_PCT = float(getattr(settings, "referral_max_discount_pct", 45.0))
DISCOUNT_PER_REFERRAL_PCT = 15.0


class ReferralManager:

    @staticmethod
    def generate_referral_code(tenant_id: str) -> str:
        return f"REF_{tenant_id}_{uuid.uuid4().hex[:8]}".upper()

    @staticmethod
    def apply_referral_code(referee_tenant_id: str, referral_code: str) -> Dict:
        conn = _get_conn()
        cursor = conn.execute(
            "SELECT referrer_tenant_id, claimed_at FROM referral WHERE referral_code = ?",
            (referral_code,)
        )
        row = cursor.fetchone()
        if not row:
            return {"success": False, "error": "Invalid referral code"}
        referrer_tenant_id, claimed_at = row
        if claimed_at:
            return {"success": False, "error": "Referral code already claimed"}
        if referrer_tenant_id == referee_tenant_id:
            return {"success": False, "error": "Cannot apply your own referral code"}

        # Wrap claim + referrer update in single atomic transaction
        conn.execute("BEGIN IMMEDIATE")
        try:
            conn.execute(
                "UPDATE referral SET claimed_at = datetime('now'), referee_tenant_id = ? "
                "WHERE referral_code = ?",
                (referee_tenant_id, referral_code)
            )

            cursor = conn.execute(
                "SELECT COUNT(*) FROM referral WHERE referrer_tenant_id = ? AND claimed_at IS NOT NULL",
                (referrer_tenant_id,)
            )
            total_referrals = cursor.fetchone()[0]
            discount_pct = min(total_referrals * DISCOUNT_PER_REFERRAL_PCT, MAX_DISCOUNT_PCT)
            conn.commit()
        except Exception:
            conn.rollback()
            raise

        referrer_state = get_user_state(referrer_tenant_id)
        referrer_state["cumulative_discount_pct"] = discount_pct
        referrer_state["referral_count"] = total_referrals
        save_user_state(referrer_tenant_id, referrer_state)

        logger.info(f"Referral claimed: {referrer_tenant_id} now has {discount_pct}% discount ({total_referrals} referrals)")
        return {"success": True, "referrer_tenant_id": referrer_tenant_id, "discount_pct": discount_pct}

    @staticmethod
    def calculate_final_price(base_price_cents: int, tenant_id: str) -> Dict:
        tenant_state = get_user_state(tenant_id)
        discount_pct = tenant_state.get("cumulative_discount_pct", 0.0)
        discount_value_cents = int(base_price_cents * (discount_pct / 100.0))
        final_price_cents = max(0, base_price_cents - discount_value_cents)
        return {
            "base_price_cents": base_price_cents,
            "discount_pct": discount_pct,
            "discount_value_cents": discount_value_cents,
            "final_price_cents": final_price_cents,
        }
