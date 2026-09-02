import logging
from flask import Blueprint, jsonify
from pricing import PRICING_TIERS

logger = logging.getLogger("api.plans")
plans_bp = Blueprint("plans", __name__)


@plans_bp.route("/plans", methods=["GET"])
def get_plans():
    """Return all pricing plans. Used to dynamically render frontend pricing."""
    plans = []
    for plan_id, plan in PRICING_TIERS.items():
        if plan_id == "trial":
            continue
        plans.append({
            "tier_id": plan.id,
            "name": plan.name,
            "monthly_price_usd": plan.monthly_price_cents / 100.0,
            "monthly_price_cents": plan.monthly_price_cents,
            "monthly_lead_limit": plan.credits,
            "credits": plan.credits,
            "price_per_lead_cents": int(plan.per_lead_usd * 100),
            "popular": plan.popular,
            "features": [
                f"{plan.credits} leads per month",
                f"${plan.per_lead_usd:.2f} per verified lead",
                "Instant AI qualification",
                "Dedicated contractor dashboard"
            ],
        })

    return jsonify({
        "status": "success",
        "plans": plans,
        "currency": "USD"
    }), 200
