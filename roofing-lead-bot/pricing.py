"""Pricing engine: subscription tiers, lead quality levels, and price calculation."""

from enum import Enum
from dataclasses import dataclass
from typing import List


class SubscriptionTier(Enum):
    FREE = "free"
    PAY_PER_USE = "pay_per_use"
    STARTER_5x10 = "starter_5x10"
    STARTER_5x30 = "starter_5x30"
    PRO_5x80 = "pro_5x80"
    ENTERPRISE = "enterprise"


class LeadQuality(Enum):
    BUDGET = ("budget", 1000)       # $10.00
    STANDARD = ("standard", 3000)   # $30.00
    PREMIUM = ("premium", 8000)     # $80.00
    
    def __init__(self, label: str, price_cents: int):
        self.label = label
        self.price_cents = price_cents

    @classmethod
    def from_string(cls, s: str) -> "LeadQuality":
        for q in cls:
            if q.label == s:
                return q
        return cls.STANDARD


@dataclass(frozen=True)
class PricingTier:
    tier_id: str
    name: str
    monthly_price_cents: int
    monthly_lead_limit: int
    price_per_lead_cents: int | None
    features: List[str]


PRICING_TIERS = {
    SubscriptionTier.FREE: PricingTier(
        tier_id="free",
        name="Free Tier",
        monthly_price_cents=0,
        monthly_lead_limit=0,
        price_per_lead_cents=0,
        features=["1 free lead ($10 or $30 value)", "75% off $80 premium leads"],
    ),
    SubscriptionTier.PAY_PER_USE: PricingTier(
        tier_id="pay_per_use",
        name="Pay Per Lead",
        monthly_price_cents=0,
        monthly_lead_limit=999999,
        price_per_lead_cents=None,
        features=["No monthly commitment", "$10, $30, $80 per lead"],
    ),
    SubscriptionTier.STARTER_5x10: PricingTier(
        tier_id="starter_5x10",
        name="Starter - $10 Leads",
        monthly_price_cents=2000,
        monthly_lead_limit=5,
        price_per_lead_cents=1000,
        features=["5 x $10 leads/month", "Save 50% vs pay-per-use"],
    ),
    SubscriptionTier.STARTER_5x30: PricingTier(
        tier_id="starter_5x30",
        name="Starter - $30 Leads",
        monthly_price_cents=4000,
        monthly_lead_limit=5,
        price_per_lead_cents=3000,
        features=["5 x $30 leads/month", "Save 33% vs pay-per-use"],
    ),
    SubscriptionTier.PRO_5x80: PricingTier(
        tier_id="pro_5x80",
        name="Pro - $80 Leads",
        monthly_price_cents=10000,
        monthly_lead_limit=5,
        price_per_lead_cents=8000,
        features=["5 x $80 premium leads/month", "Save 37% vs pay-per-use"],
    ),
}


class DisputeReason(Enum):
    WRONG_NUMBER = "wrong_number"
    OUT_OF_SERVICE_AREA = "out_of_service_area"
    ALREADY_CONTRACTED = "already_contracted"
    SPAM_OR_BOT = "spam_or_bot"
    DISCONNECTED = "disconnected"


def calculate_dispute_refund(reason: str, quality_tier: str = "standard") -> dict:
    """Calculate dispute refund credit and auto-approval status."""
    valid_reasons = {r.value for r in DisputeReason}
    if reason not in valid_reasons:
        return {"approved": False, "refund_credits": 0, "message": f"Invalid reason. Choose one of: {', '.join(valid_reasons)}"}
    return {
        "approved": True,
        "refund_credits": 1,
        "message": f"Dispute accepted for reason '{reason}'. 1 credit refunded to balance."
    }
