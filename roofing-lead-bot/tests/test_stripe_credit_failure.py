"""REL-01 — a failed credit write must not be acknowledged as success.

The Stripe webhook records the event as processed BEFORE applying the credit.
If the credit write fails and the handler still returns 200, the idempotency
row closes the only recovery path: Stripe never retries and the paid event is
silently lost. The fix releases the processed_events row and returns 5xx so
Stripe retries.

This test forces a credit failure (monkeypatching app.apply_payment_credit) and
asserts BOTH that the response is 5xx AND that no processed_events row remains
— against the pre-fix code it fails on the 5xx (returned 200) and on the row
(still present).
"""
import uuid

import pytest

import state_store
import app as app_module
from app import app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def _processed_event_exists(event_id: str) -> bool:
    conn = state_store._get_conn()
    row = conn.execute(
        "SELECT 1 FROM processed_events WHERE event_id = ? AND source = 'stripe'",
        (event_id,),
    ).fetchone()
    return row is not None


def test_failed_credit_yields_5xx_and_releases_event(client, monkeypatch):
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "1")
    event_id = f"evt_rel01_{uuid.uuid4().hex[:12]}"

    def _fail(*args, **kwargs):
        return {"credited": False, "balance": None, "unlocked": False, "error": "simulated credit failure"}

    monkeypatch.setattr(app_module, "apply_payment_credit", _fail)

    payload = {
        "id": event_id,
        "type": "checkout.session.completed",
        "data": {
            "object": {
                "payment_status": "paid",
                "amount_total": 4000,
                "metadata": {"contractor_id": "ct_does_not_exist", "credits": "10"},
            }
        },
    }

    try:
        res = client.post("/webhooks/stripe", json=payload)
        # REL-01: a credit failure must be a 5xx, not a 200 that lies to Stripe.
        assert res.status_code == 500, f"expected 500, got {res.status_code}: {res.get_json()}"

        # REL-01: the idempotency row must be gone so Stripe can retry.
        assert not _processed_event_exists(event_id), "processed_events row must be released on failure"
    finally:
        # Leave the shared DB tidy regardless of the outcome.
        conn = state_store._get_conn()
        conn.execute("DELETE FROM processed_events WHERE event_id = ?", (event_id,))
        conn.commit()
