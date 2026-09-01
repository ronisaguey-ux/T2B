import logging
from flask import Blueprint, jsonify
from pricing import PRICING_TIERS, LeadQuality, SubscriptionTier

logger = logging.getLogger("api.plans")
plans_bp = Blueprint("plans", __name__)


@plans_bp.route("/plans", methods=["GET"])
def get_plans():
    """Return all pricing plans and lead tiers. Used to dynamically render frontend pricing."""
    plans = []
    for tier_enum, tier in PRICING_TIERS.items():
        plans.append({
            "tier_id": tier.tier_id,
            "name": tier.name,
            "monthly_price_usd": tier.monthly_price_cents / 100.0,
            "monthly_price_cents": tier.monthly_price_cents,
            "monthly_lead_limit": tier.monthly_lead_limit,
            "price_per_lead_cents": tier.price_per_lead_cents,
            "features": tier.features,
        })

    lead_qualities = [
        {"tier": q.label, "price_usd": q.price_cents / 100.0, "price_cents": q.price_cents}
        for q in LeadQuality
    ]

    return jsonify({
        "status": "success",
        "plans": plans,
        "lead_quality_tiers": lead_qualities,
        "currency": "USD"
    }), 200
