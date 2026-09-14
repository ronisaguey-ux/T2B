import pytest
import os
import json
import state_store
from app import app
from config import settings
from closing import create_stripe_payment_link


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def contractor():
    """Create a fresh contractor in the test DB; yields contractor_id."""
    cid = "test_contractor_stripe_1"
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO contractor_account (contractor_id, business_name, credit_balance) "
        "VALUES (?, 'Stripe Test Roofing', 5)",
        (cid,),
    )
    conn.commit()
    yield cid
    conn = state_store._get_conn()
    conn.execute("DELETE FROM contractor_account WHERE contractor_id = ?", (cid,))
    conn.execute("DELETE FROM audit_log WHERE tenant_id = ?", (cid,))
    conn.commit()


def _balance(contractor_id):
    conn = state_store._get_conn()
    row = conn.execute(
        "SELECT credit_balance FROM contractor_account WHERE contractor_id = ?",
        (contractor_id,),
    ).fetchone()
    return row[0] if row else None


def test_stripe_webhook_rejects_without_allow_mocks(client, monkeypatch):
    """Without ALLOW_MOCK_WEBHOOKS=1 and with placeholder secret, webhook returns 503."""
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "0")
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_placeholder")
    res = client.post("/webhooks/stripe", json={"id": "evt_dev_no_mock"})
    assert res.status_code == 503


def test_stripe_webhook_idempotency(client, monkeypatch):
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    event_payload = {
        "id": "evt_test_unique_998877",
        "type": "checkout.session.completed",
        "data": {"object": {"payment_status": "paid", "customer": "cus_123", "amount_total": 4000}}
    }
    
    # First delivery
    res1 = client.post("/webhooks/stripe", json=event_payload)
    assert res1.status_code == 200
    data1 = res1.get_json()
    assert data1.get("status") == "success"

    # Duplicate delivery
    res2 = client.post("/webhooks/stripe", json=event_payload)
    assert res2.status_code == 200
    data2 = res2.get_json()
    assert data2.get("status") == "duplicate"


def test_stripe_webhook_production_rejects_unsigned_events(client, monkeypatch):
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_placeholder")
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")  # even with mocks allowed, production rejects!
    res = client.post(
        "/webhooks/stripe",
        json={"id": "evt_prod_unsigned_1", "type": "checkout.session.completed",
              "data": {"object": {"payment_status": "paid", "customer": "cus_hax"}}},
    )
    assert res.status_code == 503
    assert "not configured" in res.get_json().get("error", "")


def test_stripe_webhook_credits_contractor_from_metadata(client, contractor, monkeypatch):
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    before = _balance(contractor)
    event_payload = {
        "id": "evt_test_credit_1",
        "type": "checkout.session.completed",
        "data": {"object": {"payment_status": "paid", "customer": "cus_123", "amount_total": 1500, "metadata": {"contractor_id": contractor, "credits": "3"}}}
    }
    res = client.post("/webhooks/stripe", json=event_payload)
    assert res.status_code == 200
    assert _balance(contractor) == before + 3

    # Verify audit_log entry
    conn = state_store._get_conn()
    audit = conn.execute(
        "SELECT amount_cents, delta_credits, action FROM audit_log WHERE tenant_id = ? AND action = 'payment_received'",
        (contractor,)
    ).fetchone()
    assert audit is not None
    assert audit[0] == 1500
    assert audit[1] == 3

    # Duplicate delivery must NOT double-credit
    res2 = client.post("/webhooks/stripe", json=event_payload)
    assert res2.status_code == 200
    assert res2.get_json().get("status") == "duplicate"
    assert _balance(contractor) == before + 3


def test_stripe_webhook_clamps_mismatched_plan_credits(client, contractor, monkeypatch):
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    before = _balance(contractor)
    # Plan 'growth' has 10 credits, but malicious metadata says 999
    event_payload = {
        "id": "evt_test_clamp_1",
        "type": "checkout.session.completed",
        "data": {"object": {"payment_status": "paid", "amount_total": 1500, "metadata": {"contractor_id": contractor, "plan_id": "growth", "credits": "999"}}}
    }
    res = client.post("/webhooks/stripe", json=event_payload)
    assert res.status_code == 200
    # Must be clamped to 10 (growth plan credits)
    assert _balance(contractor) == before + 10


def test_stripe_payment_link_metadata_no_buyer(monkeypatch):
    """create_stripe_payment_link produces metadata with contractor_id and credits, never 'buyer'."""
    captured = {}
    class FakeSession:
        url = "https://checkout.stripe.com/pay/cs_test_123"
        @classmethod
        def create(cls, **kwargs):
            captured.update(kwargs)
            return FakeSession()

    import stripe
    monkeypatch.setattr(stripe.checkout.Session, "create", FakeSession.create)

    url = create_stripe_payment_link(plan_id="growth", contractor_id="ct_test_77")
    assert url == "https://checkout.stripe.com/pay/cs_test_123"
    meta = captured.get("metadata", {})
    assert meta.get("contractor_id") == "ct_test_77"
    assert meta.get("credits") == "10"
    assert meta.get("plan_id") == "growth"
    assert "buyer" not in meta


@pytest.mark.parametrize("placeholder", [
    "placeholder",
    "test",
    "",
    "whsec_placeholder",
    "whsec_test",
    "dummy",
    "mock",
    "token_placeholder",
])
def test_stripe_webhook_rejects_various_placeholder_secrets(client, monkeypatch, placeholder):
    """Placeholder or missing Stripe secrets fail closed with 503 when mocks not permitted."""
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "0")
    monkeypatch.setattr(settings, "stripe_webhook_secret", placeholder)
    res = client.post("/webhooks/stripe", json={"id": "evt_test_placeholder"})
    assert res.status_code == 503
    assert "not configured" in res.get_json().get("error", "")


def test_stripe_webhook_with_real_secret_rejects_unsigned_request(client, contractor, monkeypatch):
    """When a real webhook secret is configured, requests without Stripe-Signature return 400."""
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_real_secret_value_1234567890abcdef")
    event_payload = {
        "id": "evt_unsigned_attack_1",
        "type": "checkout.session.completed",
        "data": {"object": {"payment_status": "paid", "amount_total": 4000, "metadata": {"contractor_id": contractor, "credits": "40"}}}
    }
    before = _balance(contractor)
    res = client.post("/webhooks/stripe", json=event_payload)
    assert res.status_code == 400
    assert "Invalid signature" in res.get_json().get("error", "")
    assert _balance(contractor) == before  # No credits minted!


def test_stripe_webhook_with_real_secret_rejects_invalid_signature(client, contractor, monkeypatch):
    """When a real webhook secret is configured, invalid Stripe-Signature returns 400."""
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_real_secret_value_1234567890abcdef")
    event_payload = {
        "id": "evt_bad_sig_attack_1",
        "type": "checkout.session.completed",
        "data": {"object": {"payment_status": "paid", "amount_total": 4000, "metadata": {"contractor_id": contractor, "credits": "40"}}}
    }
    before = _balance(contractor)
    headers = {"Stripe-Signature": "t=1725200000,v1=invalid_forged_sig_deadbeef"}
    res = client.post("/webhooks/stripe", json=event_payload, headers=headers)
    assert res.status_code == 400
    assert "Invalid signature" in res.get_json().get("error", "")
    assert _balance(contractor) == before  # No credits minted!


def test_unsigned_stripe_events_cannot_mint_credits_in_production(client, contractor, monkeypatch):
    """In production, unsigned Stripe events are rejected with 503 even if ALLOW_MOCK_WEBHOOKS=1."""
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_placeholder")
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    before = _balance(contractor)
    event_payload = {
        "id": "evt_prod_fraud_mint",
        "type": "checkout.session.completed",
        "data": {"object": {"payment_status": "paid", "amount_total": 5000, "metadata": {"contractor_id": contractor, "credits": "40"}}}
    }
    res = client.post("/webhooks/stripe", json=event_payload)
    assert res.status_code == 503
    assert _balance(contractor) == before  # Balance is strictly untouched!


def test_unpaid_checkout_session_does_not_grant_credits(client, contractor, monkeypatch):
    """A checkout that COMPLETED but has not been PAID must not credit.

    checkout.session.completed means the checkout finished, not that the money
    settled: asynchronous methods complete the session while payment_status is
    still 'unpaid'. Before this guard, such a session granted credits and
    unlocked a lead immediately. Fulfilment must key on payment_status == 'paid'.
    """
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    before = _balance(contractor)
    event_payload = {
        "id": "evt_test_unpaid_1",
        "type": "checkout.session.completed",
        "data": {"object": {
            "payment_status": "unpaid",
            "customer": "cus_123",
            "amount_total": 1500,
            "metadata": {"contractor_id": contractor, "credits": "3"},
        }},
    }
    res = client.post("/webhooks/stripe", json=event_payload)
    assert res.status_code == 200
    assert res.get_json().get("status") == "awaiting_payment"
    assert _balance(contractor) == before, "an unpaid session must not change the balance"
