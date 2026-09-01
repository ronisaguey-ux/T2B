"""Subscription management: create, track usage, renew."""

import uuid
import logging
from datetime import datetime, timedelta
from typing import Dict
from pricing import SubscriptionTier, LeadQuality, PRICING_TIERS
from state_store import _get_conn, get_user_state

logger = logging.getLogger("subscriptions")


class SubscriptionManager:

    @staticmethod
    def create_subscription(tenant_id: str, tier: SubscriptionTier) -> Dict:
        pricing = PRICING_TIERS[tier]
        subscription_id = str(uuid.uuid4())
        renewal_date = (datetime.now() + timedelta(days=30)).isoformat()

        conn = _get_conn()
        conn.execute(
            "INSERT INTO subscription (subscription_id, tenant_id, tier, monthly_limit, "
            "monthly_used, price_cents, renewal_date, status) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (subscription_id, tenant_id, tier.value, pricing.monthly_lead_limit,
             0, pricing.monthly_price_cents, renewal_date, "active")
        )
        conn.commit()
        logger.info(f"Subscription {subscription_id} created for {tenant_id} ({tier.value})")
        return {"subscription_id": subscription_id, "tier": tier.value, "renewal_date": renewal_date}

    @staticmethod
    def get_subscription_status(tenant_id: str) -> Dict:
        conn = _get_conn()
        cursor = conn.execute(
            "SELECT tier, monthly_limit, monthly_used, renewal_date FROM subscription "
            "WHERE tenant_id = ? AND status = 'active' ORDER BY renewal_date DESC LIMIT 1",
            (tenant_id,)
        )
        row = cursor.fetchone()
        if not row:
            return {"tier": "free", "leads_remaining": None, "renewal_date": None}
        tier, limit, used, renewal_date = row
        leads_remaining = max(0, limit - used) if limit != 999999 else None
        return {"tier": tier, "monthly_limit": limit, "monthly_used": used,
                "leads_remaining": leads_remaining, "renewal_date": renewal_date}

    @staticmethod
    def record_lead_purchase(tenant_id: str, lead_id: str, quality: LeadQuality, final_price_cents: int) -> None:
        conn = _get_conn()
        conn.execute(
            "UPDATE subscription SET monthly_used = monthly_used + 1 "
            "WHERE tenant_id = ? AND status = 'active'",
            (tenant_id,)
        )
        conn.execute(
            "INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, created_at) "
            "VALUES (?, ?, ?, ?, datetime('now'))",
            (str(uuid.uuid4()), tenant_id, "lead_purchased", final_price_cents)
        )
        conn.commit()
        logger.info(f"Lead {lead_id} purchased by {tenant_id} for {final_price_cents} cents")
