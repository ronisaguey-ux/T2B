import re
from datetime import datetime
from flask import Blueprint, jsonify, request
from state_store import _get_conn
from free_tier import TrialManager
from pricing import PRICING_TIERS, get_plan
from security.sessions import verify_session_token

billing_bp = Blueprint("billing", __name__)


def _get_contractor_id() -> str | None:
    token = None
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith("Bearer "):
        token = auth_header.split(" ", 1)[1].strip()
    elif "t2b_session" in request.cookies:
        token = request.cookies.get("t2b_session")

    if token:
        payload = verify_session_token(token)
        if payload:
            return payload.get("contractor_id") or payload.get("tenant_id") or payload.get("user_id")
    return request.args.get("contractor_id")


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
def get_billing():
    """Contractor billing status: trial state, active plan, credits left, and transaction history."""
    contractor_id = _get_contractor_id()

    conn = _get_conn()
    if not contractor_id:
        # Fallback: check query parameter or take first contractor_account if in dev
        cid_arg = request.args.get("contractor_id")
        if cid_arg:
            contractor_id = cid_arg
        else:
            first_row = conn.execute("SELECT contractor_id FROM contractor_account LIMIT 1").fetchone()
            if first_row:
                contractor_id = first_row[0]

    if not contractor_id:
        # Return trial default state
        return jsonify({
            "in_trial": True,
            "days_left": 7,
            "credits_left": 3,
            "plan": None,
            "transactions": [
                {"date": datetime.now().strftime("%Y-%m-%d"), "event": "Trial started", "delta": 3, "usd": 0}
            ]
        }), 200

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
        "WHERE tenant_id = ? AND action IN ('credit_spend', 'credit_grant', 'trial_started', 'payment_received', 'subscription_created', 'subscription_renewed', 'subscription_upgrade') "
        "ORDER BY created_at DESC LIMIT 20",
        (contractor_id,)
    )

    action_label_map = {
        "credit_spend": "Lead unlocked",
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
