"""PERF-01 — the latency gate must be able to fail.

The old probe counted a REFUSED webhook (status in (200, 403)) as a latency
sample, so an unsigned POST that was never accepted reported its ~6ms rejection
latency as "webhook ack" — a green gate for a request the pipeline never
entered. The fix is `is_accepted_sample`: only HTTP 200 + `status == "accepted"`
counts as a sample; a 403 (or any non-acceptance) is refused.

These tests exercise the sampling predicate directly and through the live app,
so they fail against the pre-fix `status_code in (200, 403)` code.
"""
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "perf"))

from probe_latency import is_accepted_sample  # noqa: E402
from app import app  # noqa: E402


def test_unsigned_webhook_is_refused_as_a_sample():
    # A 403 (unsigned / unconfigured) is NOT a latency sample.
    assert is_accepted_sample(403, {"error": "Forbidden: Invalid signature"}) is False
    # A 200 that is not an acceptance ("ignored", "duplicate", etc.) is not one either.
    assert is_accepted_sample(200, {"status": "duplicate"}) is False
    assert is_accepted_sample(200, {"status": "ignored"}) is False


def test_accepted_webhook_is_a_sample():
    assert is_accepted_sample(200, {"status": "accepted", "turn_id": "t_1"}) is True


def test_unsigned_webhook_post_returns_403(client, monkeypatch):
    """The live path: an unsigned POST is refused, and that refusal is not a sample."""
    monkeypatch.setattr("app.settings.twilio_auth_token", "whsec_placeholder")
    monkeypatch.setenv("ALLOW_MOCK_WEBHOOKS", "0")
    res = client.post(
        "/webhooks/twilio-sms",
        data={"From": "+19545551234", "Body": "hello"},
    )
    assert res.status_code == 403, "an unsigned webhook must be refused"
    assert is_accepted_sample(res.status_code, res.get_json()) is False


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client
