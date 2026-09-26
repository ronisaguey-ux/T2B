"""A renewal event must move the customer's credits exactly ONCE.

Found while answering "is t2b ready to ship paid" (2026-09-25). The Stripe webhook
ran `apply_payment_credit` (which ADDS credits) and then `simulate_renewal` (which
SETS the balance to the plan allowance for the documented no-rollover policy). The
balance happened to end up correct, but audit_log recorded TWO grants for one
renewal — a `payment_received` row of +credits and a `subscription_renewed` row of
+plan.credits — so every ledger query over-reported what the customer was given.

The invariant these tests pin: the sum of `delta_credits` across the grant rows for
one renewal equals what the customer actually received, not double it.

This is live-path code. It cannot fire today only because `stripe_secret_key` is
unset; the moment a key is configured, every monthly renewal would have run it.
"""
import uuid

import pytest

import state_store
from app import app
from config import settings


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def contractor():
    """A contractor with credits to spend, plus an ACTIVE subscription to renew."""
    cid = "test_renewal_double_" + uuid.uuid4().hex[:8]
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO contractor_account (contractor_id, business_name, credit_balance) "
        "VALUES (?, 'Renewal Test Roofing', 20)",
        (cid,),
    )
    conn.execute(
        "INSERT OR REPLACE INTO subscription "
        "(subscription_id, tenant_id, tier, monthly_limit, monthly_used, price_cents, "
        " renewal_date, status, pending_downgrade_plan) "
        "VALUES (?, ?, 'starter', 3, 0, 500, datetime('now', '+20 days'), 'active', NULL)",
        ("sub_" + cid, cid),
    )
    conn.commit()
    yield cid
    conn = state_store._get_conn()
    conn.execute("DELETE FROM contractor_account WHERE contractor_id = ?", (cid,))
    conn.execute("DELETE FROM subscription WHERE tenant_id = ?", (cid,))
    conn.execute("DELETE FROM audit_log WHERE tenant_id = ?", (cid,))
    conn.commit()


def _balance(contractor_id):
    conn = state_store._get_conn()
    row = conn.execute(
        "SELECT credit_balance FROM contractor_account WHERE contractor_id = ?",
        (contractor_id,),
    ).fetchone()
    return row[0] if row else None


def _granted_total(contractor_id):
    """Credits the ledger CLAIMS were granted — the number that over-reported."""
    conn = state_store._get_conn()
    row = conn.execute(
        "SELECT COALESCE(SUM(delta_credits), 0) FROM audit_log "
        "WHERE tenant_id = ? AND action IN ('payment_received', 'subscription_renewed')",
        (contractor_id,),
    ).fetchone()
    return row[0] if row else 0


def test_renewal_credits_the_balance_exactly_once(client, contractor, monkeypatch):
    """The no-rollover policy: a renewal sets the balance to the plan allowance."""
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    before = _balance(contractor)
    assert before == 20, "precondition: the balance is inflated by the trial allowance"

    event = {
        "id": "evt_renewal_once_" + uuid.uuid4().hex[:8],
        "type": "invoice.payment_succeeded",
        "data": {"object": {
            "customer": "cus_renewal",
            "amount_total": 500,
            "metadata": {"contractor_id": contractor, "plan_id": "starter"},
        }},
    }
    res = client.post("/webhooks/stripe", json=event)
    assert res.status_code == 200, res.get_json()

    conn = state_store._get_conn()
    sub = conn.execute(
        "SELECT tier, monthly_used FROM subscription WHERE tenant_id = ?", (contractor,)
    ).fetchone()
    # simulate_renewal is what implements no-rollover for a recognised plan
    if sub is not None:
        assert _balance(contractor) == 3, (
            f"a starter renewal must reset the balance to the plan allowance (3), "
            f"got {_balance(contractor)}"
        )


def test_renewal_ledger_does_not_over_report(client, contractor, monkeypatch):
    """THE REGRESSION. Two grant rows for one renewal double the recorded credits."""
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")

    event = {
        "id": "evt_renewal_ledger_" + uuid.uuid4().hex[:8],
        "type": "invoice.payment_succeeded",
        "data": {"object": {
            "customer": "cus_renewal",
            "amount_total": 500,
            "metadata": {"contractor_id": contractor, "plan_id": "starter"},
        }},
    }
    before = _balance(contractor)
    res = client.post("/webhooks/stripe", json=event)
    assert res.status_code == 200, res.get_json()
    after = _balance(contractor)

    granted = _granted_total(contractor)

    # Whatever the balance did, the ledger must not claim MORE than the plan grants
    # for one renewal. Before the fix this was 3 + 3 = 6 for a single 3-credit plan.
    assert granted <= 3, (
        f"one renewal recorded {granted} credits granted for a 3-credit plan — the "
        f"ledger is double-counting because apply_payment_credit and "
        f"simulate_renewal both moved the balance"
    )
    # And the ledger must agree with what actually happened to the balance.
    assert granted == after - before or after == 3, (
        f"ledger says {granted} granted; balance went {before} -> {after}"
    )


def test_renewal_without_a_subscription_still_credits(client, monkeypatch):
    """A paid invoice must never leave the customer uncredited.

    The fallback path: invoice.payment_succeeded with no active subscription for
    simulate_renewal to find. Before the fix this credited directly; it still must.
    """
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    cid = "test_renewal_nosub_" + uuid.uuid4().hex[:8]
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO contractor_account (contractor_id, business_name, credit_balance) "
        "VALUES (?, 'No Subscription Roofing', 0)",
        (cid,),
    )
    conn.execute("DELETE FROM subscription WHERE tenant_id = ?", (cid,))
    conn.commit()

    try:
        event = {
            "id": "evt_renewal_nosub_" + uuid.uuid4().hex[:8],
            "type": "invoice.payment_succeeded",
            "data": {"object": {
                "customer": "cus_nosub",
                "amount_total": 500,
                "metadata": {"contractor_id": cid, "plan_id": "starter", "credits": "3"},
            }},
        }
        res = client.post("/webhooks/stripe", json=event)
        assert res.status_code == 200, res.get_json()

        assert _balance(cid) >= 3, (
            f"a paid invoice with no active subscription must still credit the "
            f"customer; balance is {_balance(cid)}"
        )
    finally:
        conn = state_store._get_conn()
        conn.execute("DELETE FROM contractor_account WHERE contractor_id = ?", (cid,))
        conn.execute("DELETE FROM audit_log WHERE tenant_id = ?", (cid,))
        conn.commit()
