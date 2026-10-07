import re
from datetime import datetime
from flask import Blueprint, jsonify, request, g
from state_store import _get_conn
from free_tier import TrialManager
from pricing import PRICING_TIERS, get_plan
from security.sessions import verify_session_token, auth_required

billing_bp = Blueprint("billing", __name__)


@billing_bp.route("/config", methods=["GET"])
def get_config():
    """Public system configuration: pricing plans and trial parameters."""
    plans = []
    for plan_id in ("starter", "growth", "pro"):
        p = PRICING_TIERS[plan_id]
        plans.append({
            "id": p.id,
            "name": p.name,
            "price": p.monthly_price_cents // 100,
            "credits": p.credits,
            "per_lead": p.per_lead_usd,
            "popular": p.popular
        })

    trial = {
        "days": PRICING_TIERS["trial"].trial_days,
        "credits": PRICING_TIERS["trial"].credits,
        "card_required": PRICING_TIERS["trial"].card_required
    }

    variant = request.args.get("variant", "A")
    return jsonify({
        "plans": plans,
        "trial": trial,
        "variant": variant
    }), 200


@billing_bp.route("/billing", methods=["GET"])
@auth_required
def get_billing():
    """Contractor billing status: trial state, active plan, credits left, and transaction history."""
    contractor_id = g.contractor_id
    conn = _get_conn()

    # Expire trial if needed
    TrialManager.check_and_expire_trial(contractor_id)
    in_trial = TrialManager.is_trial_active(contractor_id)
    days_left = TrialManager.days_left(contractor_id)

    # Get credit balance
    acct = conn.execute(
        "SELECT credit_balance FROM contractor_account WHERE contractor_id = ?",
        (contractor_id,)
    ).fetchone()
    credits_left = acct[0] if acct else 0

    # Get active subscription
    sub = conn.execute(
        "SELECT tier, monthly_limit, price_cents, renewal_date FROM subscription "
        "WHERE tenant_id = ? AND status = 'active' ORDER BY renewal_date DESC LIMIT 1",
        (contractor_id,)
    ).fetchone()

    plan_info = None
    if sub and sub[0] not in ('trial', 'free', None):
        plan_obj = get_plan(sub[0])
        plan_info = {
            "id": sub[0],
            "name": plan_obj.name if plan_obj else sub[0].capitalize(),
            "price": sub[2] // 100 if sub[2] else 0,
            "credits": sub[1]
        }
        in_trial = False

    # Get transactions from audit_log (latest 20 desc)
    tx_cursor = conn.execute(
        "SELECT created_at, action, delta_credits, amount_cents FROM audit_log "
        "WHERE tenant_id = ? AND action IN ('credit_spend', 'lead_unlock', 'credit_grant', 'trial_started', 'payment_received', 'subscription_created', 'subscription_renewed', 'subscription_upgrade') "
        "ORDER BY created_at DESC LIMIT 20",
        (contractor_id,)
    )

    action_label_map = {
        "credit_spend": "Lead unlocked",
        "lead_unlock": "Lead unlocked",
        "credit_grant": "Credits granted",
        "trial_started": "Trial started",
        "payment_received": "Payment received",
        "subscription_created": "Subscription started",
        "subscription_renewed": "Plan renewed",
        "subscription_upgrade": "Plan upgraded"
    }

    transactions = []
    for r in tx_cursor.fetchall():
        created_at_raw, action, delta_credits, amount_cents = r
        date_str = created_at_raw[:10] if created_at_raw else datetime.now().strftime("%Y-%m-%d")
        event_name = action_label_map.get(action, action.replace("_", " ").capitalize())
        usd_val = round((amount_cents or 0) / 100.0, 2)
        transactions.append({
            "date": date_str,
            "event": event_name,
            "delta": delta_credits or 0,
            "usd": usd_val
        })

    if not transactions:
        transactions = [
            {"date": datetime.now().strftime("%Y-%m-%d"), "event": "Trial started", "delta": 3, "usd": 0}
        ]

    return jsonify({
        "in_trial": in_trial,
        "days_left": days_left,
        "credits_left": credits_left,
        "plan": plan_info,
        "transactions": transactions
    }), 200


@billing_bp.route("/billing/checkout", methods=["POST"])
@auth_required
def create_checkout():
    """Start a Stripe checkout for a plan and return the URL.

    The portal's "UPGRADE NOW" control had no handler and no endpoint to call —
    `create_stripe_payment_link` existed in closing.py and was imported into app.py
    with zero callers — so there was no way for a contractor to pay. The Stripe
    webhook at /webhooks/stripe was reachable and would credit a completed
    checkout, but nothing could create one. This is that missing entry point.
    """
    data = request.get_json(silent=True) or {}
    plan_id = (data.get("plan_id") or "").strip().lower()

    if plan_id not in ("starter", "growth", "pro"):
        return jsonify({"error": "Unknown plan. Expected starter, growth or pro."}), 400

    from closing import create_stripe_payment_link
    url = create_stripe_payment_link(plan_id=plan_id, contractor_id=g.contractor_id)

    if not url:
        # Honest failure: say the payment system is down rather than return a
        # success shape with a null URL the UI would have to guess at.
        return jsonify({
            "error": "The payment system is temporarily unavailable. Please try again shortly."
        }), 503

    return jsonify({"url": url, "plan_id": plan_id}), 200
