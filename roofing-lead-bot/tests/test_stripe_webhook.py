import pytest
import json
from app import app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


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
