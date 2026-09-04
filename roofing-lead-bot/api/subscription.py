from flask import Blueprint, jsonify, g
from security.sessions import auth_required
from subscriptions import SubscriptionManager
from state_store import _get_conn

subscription_bp = Blueprint("subscription", __name__)


@subscription_bp.route("/subscription", methods=["GET"])
@auth_required
def get_subscription():
    contractor_id = g.contractor_id
    sub = SubscriptionManager.get_subscription_status(contractor_id)
    
    return jsonify({
        "tenant_id": contractor_id,
        "tier": sub.get("tier", "trial"),
        "status": "active",
        "monthly_limit": sub.get("monthly_limit", 3),
        "monthly_used": sub.get("monthly_used", 0),
        "credits_remaining": sub.get("credits", 0),
        "renewal_date": sub.get("renewal_date"),
        "pending_downgrade": sub.get("pending_downgrade"),
    }), 200
