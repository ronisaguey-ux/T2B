"""Trial manager: 7-day, 3-credit free trial for new contractors."""

import logging
import math
from datetime import datetime, timedelta
from typing import Dict, Optional
from state_store import _get_conn, get_user_state, save_user_state

logger = logging.getLogger("trial_manager")

TRIAL_DAYS = 7
TRIAL_CREDITS = 3


class TrialManager:
    """Manages the 7-day, 3-credit no-card trial lifecycle."""

    @staticmethod
    def grant_trial(tenant_id: str) -> Dict:
        now = datetime.now()
        expires_at = now + timedelta(days=TRIAL_DAYS)
        
        state = get_user_state(f"trial:{tenant_id}")
        state["trial_granted"] = True
        state["trial_started_at"] = now.isoformat()
        state["trial_expires_at"] = expires_at.isoformat()
        state["trial_credits"] = TRIAL_CREDITS
        state["card_required"] = False
        save_user_state(f"trial:{tenant_id}", state)

        conn = _get_conn()
        with conn:
            # Ensure credit balance reflects trial credits if newly registered
            conn.execute(
                "UPDATE contractor_account SET credit_balance = ? WHERE contractor_id = ?",
                (TRIAL_CREDITS, tenant_id)
            )

        logger.info(f"Granted {TRIAL_DAYS}-day trial with {TRIAL_CREDITS} credits to {tenant_id}")
        return {
            "success": True,
            "trial_started_at": state["trial_started_at"],
            "trial_expires_at": state["trial_expires_at"],
            "credits": TRIAL_CREDITS,
            "card_required": False
        }

    @staticmethod
    def is_trial_active(tenant_id: str) -> bool:
        state = get_user_state(f"trial:{tenant_id}")
        if not state.get("trial_granted"):
            return False
        expires_str = state.get("trial_expires_at")
        if not expires_str:
            return False
        try:
            return datetime.fromisoformat(expires_str) > datetime.now()
        except (ValueError, TypeError):
            logger.warning(f"Corrupted free_tier_expires_at for {tenant_id}: {expires_str}")
            return False

    @staticmethod
    def days_left(tenant_id: str) -> int:
        state = get_user_state(f"trial:{tenant_id}")
        if not state.get("trial_granted"):
            return 0
        expires_str = state.get("trial_expires_at")
        if not expires_str:
            return 0
        try:
            expires_at = datetime.fromisoformat(expires_str)
            diff = (expires_at - datetime.now()).total_seconds()
            if diff <= 0:
                return 0
            return max(1, math.ceil(diff / 86400))
        except (ValueError, TypeError):
            return 0

    @classmethod
    def check_and_expire_trial(cls, tenant_id: str) -> bool:
        """If trial has expired and user has no active paid plan, revoke remaining trial credits."""
        state = get_user_state(f"trial:{tenant_id}")
        if not state.get("trial_granted"):
            return False
        if cls.is_trial_active(tenant_id):
            return False

        # Check if user has an active paid subscription
        conn = _get_conn()
        row = conn.execute(
            "SELECT tier, status FROM subscription WHERE tenant_id = ? AND status = 'active'",
            (tenant_id,)
        ).fetchone()

        has_paid_plan = False
        if row and row[0] not in ('trial', 'free', None):
            has_paid_plan = True

        if not has_paid_plan:
            # Floor balance to 0 on trial expiry
            with conn:
                conn.execute(
                    "UPDATE contractor_account SET credit_balance = 0 WHERE contractor_id = ? AND credit_balance > 0",
                    (tenant_id,)
                )
            logger.info(f"Trial expired for {tenant_id} — revoked unspent trial credits")
            return True
        return False


class TenantBudgetManager:
    """Enforces daily abuse budgets per tenant: LLM tokens, outbound SMS, and Telegram.

    Also carries a PLATFORM-WIDE ceiling. A per-tenant budget alone is trivially
    dodged by spreading traffic across many phone numbers — each one is a
    different tenant key, so an attacker with N numbers gets N x the budget. The
    platform check is the backstop that makes the total bounded regardless.
    """
    MAX_DAILY_LLM_TOKENS = 50_000
    MAX_DAILY_SMS = 100
    MAX_DAILY_TELEGRAM = 500

    # Platform ceiling. Generous enough that normal traffic never touches it —
    # it exists to bound a runaway or an attack, not to ration real use.
    MAX_DAILY_PLATFORM_LLM_TOKENS = 5_000_000
    MAX_DAILY_PLATFORM_SMS = 5_000
    PLATFORM_KEY = "platform"

    @staticmethod
    def _get_today_key() -> str:
        return datetime.now().strftime("%Y-%m-%d")

    @classmethod
    def check_and_consume_llm_tokens(cls, tenant_id: str, estimated_tokens: int = 1000) -> tuple[bool, int]:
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
    def check_and_consume_platform_budget(cls, estimated_tokens: int = 1000) -> tuple[bool, int]:
        """The platform-wide ceiling. Returns (allowed: bool, retry_after_seconds: int).

        Call alongside the per-tenant check. Bounds total daily spend no matter
        how many distinct tenants the traffic is spread across.
        """
        state = get_user_state(f"budget:{cls.PLATFORM_KEY}")
        today = cls._get_today_key()
        usage = state.get(today, {})
        used = usage.get("llm_tokens", 0)

        if used + estimated_tokens > cls.MAX_DAILY_PLATFORM_LLM_TOKENS:
            now = datetime.now()
            midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
            retry_after = int((midnight - now).total_seconds())
            logger.critical(
                "PLATFORM LLM BUDGET EXHAUSTED: %s + %s > %s tokens today — refusing LLM work",
                used, estimated_tokens, cls.MAX_DAILY_PLATFORM_LLM_TOKENS,
            )
            return False, max(retry_after, 60)

        usage["llm_tokens"] = used + estimated_tokens
        state[today] = usage
        save_user_state(f"budget:{cls.PLATFORM_KEY}", state)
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
