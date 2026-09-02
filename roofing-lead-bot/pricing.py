"""Pricing engine: credit-based subscription tiers and plan math."""

from enum import Enum
from dataclasses import dataclass
from typing import Dict, Optional, List


class SubscriptionTier(str, Enum):
    TRIAL = "trial"
    STARTER = "starter"
    GROWTH = "growth"
    PRO = "pro"

    @classmethod
    def from_string(cls, s: str) -> "SubscriptionTier":
        if not s:
            return cls.STARTER
        s_clean = str(s).lower().strip()
        for t in cls:
            if t.value == s_clean:
                return t
        return cls.STARTER


@dataclass(frozen=True)
class PricingPlan:
    id: str
    name: str
    monthly_price_cents: int
    credits: int
    per_lead_usd: float
    popular: bool = False
    card_required: bool = True
    trial_days: int = 0


PRICING_TIERS: Dict[str, PricingPlan] = {
    "trial": PricingPlan(
        id="trial",
        name="Trial",
        monthly_price_cents=0,
        credits=3,
        per_lead_usd=0.0,
        popular=False,
        card_required=False,
        trial_days=7,
    ),
    "starter": PricingPlan(
        id="starter",
        name="Starter",
        monthly_price_cents=500,     # $5.00
        credits=3,
        per_lead_usd=1.67,
        popular=False,
        card_required=True,
    ),
    "growth": PricingPlan(
        id="growth",
        name="Growth",
        monthly_price_cents=1500,    # $15.00
        credits=10,
        per_lead_usd=1.50,
        popular=True,
        card_required=True,
    ),
    "pro": PricingPlan(
        id="pro",
        name="Pro",
        monthly_price_cents=5000,    # $50.00
        credits=40,
        per_lead_usd=1.25,
        popular=False,
        card_required=True,
    ),
}


def get_plan(plan_id: str) -> Optional[PricingPlan]:
    return PRICING_TIERS.get(str(plan_id).lower().strip()) if plan_id else None


def credits_for_plan(plan_id: str) -> int:
    plan = get_plan(plan_id)
    return plan.credits if plan else 0


def price_for_plan(plan_id: str) -> int:
    plan = get_plan(plan_id)
    return plan.monthly_price_cents if plan else 0


def prorated_upgrade_credits(current_plan: str, new_plan: str, days_left_in_cycle: int, cycle_days: int = 30) -> int:
    """Calculate credit balance when upgrading mid-cycle.
    Prorates remaining days of current cycle and adds new plan credits:
    new balance = prorated_remaining_credits + new plan credits.
    """
    curr = get_plan(current_plan)
    new_p = get_plan(new_plan)
    if not new_p:
        return 0
    if not curr:
        return new_p.credits

    days_left = max(0, min(days_left_in_cycle, cycle_days))
    prorated_current = int(round((curr.credits * days_left) / cycle_days))
    return prorated_current + new_p.credits


def reset_at_renewal(plan_id: str) -> int:
    """Monthly reset: credits reset to plan credits on renewal date. No rollover of unused credits."""
    return credits_for_plan(plan_id)


class DisputeReason(Enum):
    WRONG_NUMBER = "wrong_number"
    OUT_OF_SERVICE_AREA = "out_of_service_area"
    ALREADY_CONTRACTED = "already_contracted"
    SPAM_OR_BOT = "spam_or_bot"
    DISCONNECTED = "disconnected"


def calculate_dispute_refund(reason: str = "wrong_number", quality_tier: str = "standard") -> dict:
    """Calculate dispute refund credit and auto-approval status: strictly 1 credit refund."""
    valid_reasons = {r.value for r in DisputeReason}
    if reason not in valid_reasons:
        return {
            "approved": False,
            "refund_credits": 0,
            "message": f"Invalid reason. Choose one of: {', '.join(valid_reasons)}"
        }
    return {
        "approved": True,
        "refund_credits": 1,
        "message": f"Dispute accepted for reason '{reason}'. 1 credit refunded to balance."
    }
