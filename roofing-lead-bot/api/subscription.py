from flask import Blueprint, jsonify, g
from security.sessions import auth_required
from subscriptions import SubscriptionManager
from state_store import _get_conn

subscription_bp = Blueprint("subscription", __name__)


@subscription_bp.route("/subscription", methods=["GET"])
@auth_required
def get_subscription():
    contractor_id = g.contractor_id or "demo_contractor_1"
    sub = SubscriptionManager.get_subscription(contractor_id)
    
    conn = _get_conn()
    row = conn.execute("SELECT credit_balance FROM contractor_account WHERE contractor_id = ?", (contractor_id,)).fetchone()
    credits = row[0] if row else 0

    if not sub:
        return jsonify({
            "tenant_id": contractor_id,
            "tier": "free",
            "status": "active",
            "monthly_limit": 5,
            "monthly_used": 0,
            "credits_remaining": credits,
            "renewal_date": None,
        }), 200

    return jsonify({
        "tenant_id": contractor_id,
        "subscription_id": sub.get("subscription_id"),
        "tier": sub.get("tier"),
        "status": sub.get("status"),
        "monthly_limit": sub.get("monthly_limit"),
        "monthly_used": sub.get("monthly_used"),
        "credits_remaining": credits,
        "renewal_date": sub.get("renewal_date"),
    }), 200
