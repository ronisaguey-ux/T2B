"""Subscription management: credit packs, monthly reset, no rollover, instant upgrade / downgrade-at-renewal."""

import uuid
import logging
import math
from datetime import datetime, timedelta
from typing import Dict, Optional
from pricing import PRICING_TIERS, get_plan, credits_for_plan, price_for_plan, prorated_upgrade_credits, reset_at_renewal
from state_store import _get_conn

logger = logging.getLogger("subscriptions")


class SubscriptionManager:

    @staticmethod
    def create_subscription(tenant_id: str, plan_id: str) -> Dict:
        plan = get_plan(plan_id)
        if not plan or plan.id == "trial":
            raise ValueError(f"Invalid paid subscription plan: {plan_id}")

        subscription_id = f"sub_{uuid.uuid4().hex[:12]}"
        now = datetime.now()
        renewal_date = (now + timedelta(days=30)).isoformat()

        conn = _get_conn()
        with conn:
            # Check if active subscription already exists
            existing = conn.execute(
                "SELECT subscription_id FROM subscription WHERE tenant_id = ? AND status = 'active'",
                (tenant_id,)
            ).fetchone()

            if existing:
                conn.execute(
                    "UPDATE subscription SET tier = ?, monthly_limit = ?, monthly_used = 0, "
                    "price_cents = ?, renewal_date = ?, pending_downgrade_plan = NULL WHERE subscription_id = ?",
                    (plan.id, plan.credits, plan.monthly_price_cents, renewal_date, existing[0])
                )
                subscription_id = existing[0]
            else:
                conn.execute(
                    "INSERT INTO subscription (subscription_id, tenant_id, tier, monthly_limit, "
                    "monthly_used, price_cents, renewal_date, status, pending_downgrade_plan) "
                    "VALUES (?, ?, ?, ?, 0, ?, ?, 'active', NULL)",
                    (subscription_id, tenant_id, plan.id, plan.credits, plan.monthly_price_cents, renewal_date)
                )

            # Set credit balance to plan credits
            conn.execute(
                "UPDATE contractor_account SET credit_balance = ? WHERE contractor_id = ?",
                (plan.credits, tenant_id)
            )

            # Audit log
            conn.execute(
                "INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, delta_credits, notes, created_at) "
                "VALUES (?, ?, 'subscription_created', ?, ?, ?, ?)",
                (str(uuid.uuid4()), tenant_id, plan.monthly_price_cents, plan.credits, f"Created plan {plan.id}", now.isoformat())
            )

        logger.info(f"Subscription {subscription_id} created for {tenant_id} ({plan.id}, {plan.credits} credits)")
        return {
            "subscription_id": subscription_id,
            "tier": plan.id,
            "credits": plan.credits,
            "renewal_date": renewal_date
        }

    @staticmethod
    def apply_upgrade(tenant_id: str, new_plan_id: str) -> Dict:
        """Instant upgrade: prorates remaining days of current cycle, sets new balance, renewal date unchanged."""
        new_plan = get_plan(new_plan_id)
        if not new_plan:
            raise ValueError(f"Unknown plan: {new_plan_id}")

        conn = _get_conn()
        sub = conn.execute(
            "SELECT subscription_id, tier, renewal_date FROM subscription WHERE tenant_id = ? AND status = 'active'",
            (tenant_id,)
        ).fetchone()

        if not sub:
            return SubscriptionManager.create_subscription(tenant_id, new_plan_id)

        sub_id, curr_tier, renewal_date_str = sub
        now = datetime.now()

        days_left = 0
        if renewal_date_str:
            try:
                renewal_dt = datetime.fromisoformat(renewal_date_str)
                diff = (renewal_dt - now).total_seconds()
                days_left = max(0, math.ceil(diff / 86400))
            except (ValueError, TypeError):
                days_left = 0

        new_balance = prorated_upgrade_credits(curr_tier, new_plan_id, days_left)

        with conn:
            conn.execute(
                "UPDATE subscription SET tier = ?, monthly_limit = ?, price_cents = ?, pending_downgrade_plan = NULL "
                "WHERE subscription_id = ?",
                (new_plan.id, new_plan.credits, new_plan.monthly_price_cents, sub_id)
            )
            conn.execute(
                "UPDATE contractor_account SET credit_balance = ? WHERE contractor_id = ?",
                (new_balance, tenant_id)
            )
            conn.execute(
                "INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, delta_credits, notes, created_at) "
                "VALUES (?, ?, 'subscription_upgrade', ?, ?, ?, ?)",
                (str(uuid.uuid4()), tenant_id, new_plan.monthly_price_cents, new_balance, f"Upgraded {curr_tier}->{new_plan.id}", now.isoformat())
            )

        logger.info(f"Upgraded {tenant_id} to {new_plan.id}, balance: {new_balance}, renewal unchanged: {renewal_date_str}")
        return {
            "tier": new_plan.id,
            "credits": new_balance,
            "renewal_date": renewal_date_str
        }

    @staticmethod
    def apply_downgrade(tenant_id: str, new_plan_id: str) -> Dict:
        """Schedule downgrade at renewal."""
        new_plan = get_plan(new_plan_id)
        if not new_plan:
            raise ValueError(f"Unknown plan: {new_plan_id}")

        conn = _get_conn()
        with conn:
            conn.execute(
                "UPDATE subscription SET pending_downgrade_plan = ? WHERE tenant_id = ? AND status = 'active'",
                (new_plan.id, tenant_id)
            )
        logger.info(f"Scheduled downgrade to {new_plan.id} at next renewal for {tenant_id}")
        return {"success": True, "pending_downgrade_plan": new_plan.id}

    @staticmethod
    def simulate_renewal(tenant_id: str) -> Dict:
        """Process renewal: resets balance to plan credits exactly (NO rollover). Downgrade applied if pending."""
        conn = _get_conn()
        sub = conn.execute(
            "SELECT subscription_id, tier, pending_downgrade_plan FROM subscription WHERE tenant_id = ? AND status = 'active'",
            (tenant_id,)
        ).fetchone()

        if not sub:
            return {"error": "No active subscription"}

        sub_id, curr_tier, pending_downgrade = sub
        effective_tier = pending_downgrade if pending_downgrade else curr_tier
        plan = get_plan(effective_tier)
        if not plan:
            return {"error": f"Unknown tier {effective_tier}"}

        now = datetime.now()
        new_renewal_date = (now + timedelta(days=30)).isoformat()

        with conn:
            conn.execute(
                "UPDATE subscription SET tier = ?, monthly_limit = ?, monthly_used = 0, "
                "price_cents = ?, renewal_date = ?, pending_downgrade_plan = NULL WHERE subscription_id = ?",
                (plan.id, plan.credits, plan.monthly_price_cents, new_renewal_date, sub_id)
            )
            # NO ROLLOVER: resets credit_balance to plan credits exactly
            conn.execute(
                "UPDATE contractor_account SET credit_balance = ? WHERE contractor_id = ?",
                (plan.credits, tenant_id)
            )
            conn.execute(
                "INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, delta_credits, notes, created_at) "
                "VALUES (?, ?, 'subscription_renewed', ?, ?, ?, ?)",
                (str(uuid.uuid4()), tenant_id, plan.monthly_price_cents, plan.credits, f"Renewed plan {plan.id}", now.isoformat())
            )

        logger.info(f"Renewed {tenant_id} on {plan.id} with {plan.credits} credits (no rollover)")
        return {
            "tier": plan.id,
            "credits": plan.credits,
            "renewal_date": new_renewal_date
        }

    @staticmethod
    def record_credit_spend(tenant_id: str, credits: int, reason: str = "lead_unlock") -> bool:
        """Decrement credit balance and record audit log atomically."""
        if credits <= 0:
            return True

        conn = _get_conn()
        try:
            conn.execute("BEGIN IMMEDIATE")
            cur = conn.execute(
                "UPDATE contractor_account SET credit_balance = credit_balance - ? WHERE contractor_id = ? AND credit_balance >= ?",
                (credits, tenant_id, credits)
            )
            if cur.rowcount == 0:
                conn.rollback()
                return False

            conn.execute(
                "UPDATE subscription SET monthly_used = monthly_used + ? WHERE tenant_id = ? AND status = 'active'",
                (credits, tenant_id)
            )
            conn.execute(
                "INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, delta_credits, notes, created_at) "
                "VALUES (?, ?, 'credit_spend', 0, ?, ?, datetime('now'))",
                (str(uuid.uuid4()), tenant_id, -credits, reason)
            )
            conn.commit()
            return True
        except Exception as e:
            try:
                conn.rollback()
            except Exception:
                pass
            logger.error(f"Error recording credit spend for {tenant_id}: {e}")
            raise

    @staticmethod
    def record_credit_grant(tenant_id: str, credits: int, reason: str = "credit_grant") -> None:
        """Increment credit balance and record audit log."""
        if credits <= 0:
            return

        conn = _get_conn()
        with conn:
            conn.execute(
                "UPDATE contractor_account SET credit_balance = credit_balance + ? WHERE contractor_id = ?",
                (credits, tenant_id)
            )
            conn.execute(
                "INSERT INTO audit_log (log_id, tenant_id, action, amount_cents, delta_credits, notes, created_at) "
                "VALUES (?, ?, 'credit_grant', 0, ?, ?, datetime('now'))",
                (str(uuid.uuid4()), tenant_id, credits, reason)
            )

    @staticmethod
    def get_subscription_status(tenant_id: str) -> Dict:
        conn = _get_conn()
        acct = conn.execute(
            "SELECT credit_balance FROM contractor_account WHERE contractor_id = ?",
            (tenant_id,)
        ).fetchone()
        credits_left = acct[0] if acct else 0

        cursor = conn.execute(
            "SELECT tier, monthly_limit, monthly_used, renewal_date, pending_downgrade_plan FROM subscription "
            "WHERE tenant_id = ? AND status = 'active' ORDER BY renewal_date DESC LIMIT 1",
            (tenant_id,)
        )
        row = cursor.fetchone()
        if not row:
            return {
                "tier": "trial",
                "credits": credits_left,
                "monthly_limit": 3,
                "monthly_used": 0,
                "renewal_date": None,
                "days_to_renewal": 0,
                "pending_downgrade": None
            }

        tier, limit, used, renewal_date, pending = row
        days_to_renewal = 0
        if renewal_date:
            try:
                diff = (datetime.fromisoformat(renewal_date) - datetime.now()).total_seconds()
                days_to_renewal = max(0, math.ceil(diff / 86400))
            except (ValueError, TypeError):
                days_to_renewal = 0

        return {
            "tier": tier,
            "credits": credits_left,
            "monthly_limit": limit,
            "monthly_used": used,
            "renewal_date": renewal_date,
            "days_to_renewal": days_to_renewal,
            "pending_downgrade": pending
        }
