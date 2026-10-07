"""The portal's checkout endpoint — the missing entry point for taking money.

A contractor could not start a payment at all: `create_stripe_payment_link` had
no callers, there was no checkout route, and the portal's UPGRADE control had no
handler. The Stripe webhook would credit a completed checkout, but nothing could
create one. These tests drive the endpoint itself so the gap cannot silently
reopen.
"""
import pytest

import state_store
from app import app
from security.sessions import create_session_token


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def contractor():
    cid = "ct_test_checkout_1"
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO contractor_account (contractor_id, email, credit_balance, business_name) "
        "VALUES (?, 'checkout@test.com', 3, 'Checkout Roofing')",
        (cid,),
    )
    conn.commit()
    yield cid
    conn = state_store._get_conn()
    conn.execute("DELETE FROM contractor_account WHERE contractor_id = ?", (cid,))
    conn.commit()


def _auth(cid):
    token = create_session_token({"contractor_id": cid, "email": "checkout@test.com"})
    return {"Authorization": f"Bearer {token}"}


def test_checkout_requires_authentication(client):
    res = client.post("/api/billing/checkout", json={"plan_id": "growth"})
    assert res.status_code == 401


def test_checkout_rejects_an_unknown_plan(client, contractor):
    res = client.post("/api/billing/checkout", json={"plan_id": "enterprise"}, headers=_auth(contractor))
    assert res.status_code == 400
    assert "plan" in res.get_json()["error"].lower()


def test_checkout_returns_a_stripe_url(client, contractor, monkeypatch):
    monkeypatch.setattr(
        "closing.create_stripe_payment_link",
        lambda plan_id, contractor_id: f"https://checkout.stripe.com/pay/{plan_id}?c={contractor_id}",
    )
    res = client.post("/api/billing/checkout", json={"plan_id": "growth"}, headers=_auth(contractor))
    assert res.status_code == 200
    body = res.get_json()
    assert body["url"] == f"https://checkout.stripe.com/pay/growth?c={contractor}"
    assert body["plan_id"] == "growth"


def test_checkout_passes_the_authenticated_contractor_not_a_client_supplied_one(client, contractor, monkeypatch):
    """Contractor identity must come from the session, never the request body."""
    seen = {}
    monkeypatch.setattr(
        "closing.create_stripe_payment_link",
        lambda plan_id, contractor_id: seen.update({"cid": contractor_id}) or "https://x/y",
    )
    client.post(
        "/api/billing/checkout",
        json={"plan_id": "pro", "contractor_id": "ct_someone_else"},
        headers=_auth(contractor),
    )
    assert seen["cid"] == contractor


def test_checkout_reports_a_payment_outage_instead_of_a_null_url(client, contractor, monkeypatch):
    monkeypatch.setattr("closing.create_stripe_payment_link", lambda plan_id, contractor_id: None)
    res = client.post("/api/billing/checkout", json={"plan_id": "starter"}, headers=_auth(contractor))
    assert res.status_code == 503
    assert "unavailable" in res.get_json()["error"].lower()
