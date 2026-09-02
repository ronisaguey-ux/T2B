import pytest
import json
import state_store
from app import app
from config import settings


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def contractor(monkeypatch):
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
    conn.commit()


def _balance(contractor_id):
    conn = state_store._get_conn()
    row = conn.execute(
        "SELECT credit_balance FROM contractor_account WHERE contractor_id = ?",
        (contractor_id,),
    ).fetchone()
    return row[0] if row else None


def test_stripe_webhook_idempotency(client):
    event_payload = {
        "id": "evt_test_unique_998877",
        "type": "checkout.session.completed",
        "data": {"object": {"customer": "cus_123", "amount_total": 4000}}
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
    """In production with a placeholder/blank secret, NO event is accepted —
    an anonymous POST must never become a payment (credit-for-free hole)."""
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "stripe_webhook_secret", "whsec_placeholder")
    res = client.post(
        "/webhooks/stripe",
        json={"id": "evt_prod_unsigned_1", "type": "checkout.session.completed",
              "data": {"object": {"customer": "cus_hax"}}},
    )
    assert res.status_code == 503
    assert "not configured" in res.get_json().get("error", "")


def test_stripe_webhook_credits_contractor_from_metadata(client, contractor):
    """checkout.session.completed with PaymentLink metadata credits the contractor."""
    before = _balance(contractor)
    event_payload = {
        "id": "evt_test_credit_1",
        "type": "checkout.session.completed",
        "data": {"object": {"customer": "cus_123", "metadata": {"contractor_id": contractor, "credits": "3"}}}
    }
    res = client.post("/webhooks/stripe", json=event_payload)
    assert res.status_code == 200
    assert _balance(contractor) == before + 3

    # Duplicate delivery must NOT double-credit
    res2 = client.post("/webhooks/stripe", json=event_payload)
    assert res2.status_code == 200
    assert res2.get_json().get("status") == "duplicate"
    assert _balance(contractor) == before + 3


def test_stripe_webhook_unlocks_lead_from_metadata(client, contractor):
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO lead (lead_id, tenant_id, status) VALUES ('lead_pay_test_1', ?, 'new')",
        (contractor,),
    )
    conn.commit()
    try:
        event_payload = {
            "id": "evt_test_unlock_1",
            "type": "checkout.session.completed",
            "data": {"object": {"metadata": {"contractor_id": contractor, "credits": "1", "lead_id": "lead_pay_test_1"}}}
        }
        res = client.post("/webhooks/stripe", json=event_payload)
        assert res.status_code == 200
        row = conn.execute("SELECT is_unlocked FROM lead WHERE lead_id = 'lead_pay_test_1'").fetchone()
        assert row is not None and row[0] == 1
    finally:
        conn.execute("DELETE FROM lead WHERE lead_id = 'lead_pay_test_1'")
        conn.commit()
