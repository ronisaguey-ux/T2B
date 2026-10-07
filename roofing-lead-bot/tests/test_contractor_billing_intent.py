"""The contractor SMS billing path — a regression guard for a flow that went dead.

`docs/integration-plan.json` specifies that a contractor texting a renewal gets a
Stripe payment link and a scheduling request gets a booking link. That handling
was dropped when the inbound path moved from app.py's webhook into the async
worker, and nothing noticed because the only check was verify/verify_8_9.py, which
asserted the old string location rather than the behaviour.

These tests drive the real function and assert what it returns, so they fail if
the flow disappears again — not merely if the code moves.
"""
import pytest

import worker


@pytest.fixture
def contractor(monkeypatch):
    """A number that already has a subscription, and a Stripe link that is not a network call."""
    monkeypatch.setattr(
        "state_store.get_contractor_subscription_cached",
        lambda phone: ("ct_test_77", "growth"),
    )
    return "+15550001111"


def test_renewal_returns_a_payment_link(monkeypatch, contractor):
    monkeypatch.setattr(
        "closing.create_stripe_payment_link",
        lambda plan_id, contractor_id: f"https://checkout.stripe.com/{plan_id}/{contractor_id}",
    )
    reply = worker._contractor_billing_reply(contractor, "I want to renew my plan")
    assert reply == "Here is your plan renewal link: https://checkout.stripe.com/growth/ct_test_77"


def test_payment_failure_is_reported_not_silently_dropped(monkeypatch, contractor):
    """create_stripe_payment_link returns None on failure — the contractor must be told."""
    monkeypatch.setattr("closing.create_stripe_payment_link", lambda plan_id, contractor_id: None)
    reply = worker._contractor_billing_reply(contractor, "renew")
    assert reply is not None
    assert "temporarily unavailable" in reply
    assert "https://t2b.ai/pricing.html" in reply


def test_scheduling_returns_a_booking_link(monkeypatch, contractor):
    monkeypatch.setattr(
        "closing.get_calendly_booking_link",
        lambda name, email="": "https://calendly.com/t2b/intro",
    )
    reply = worker._contractor_billing_reply(contractor, "can I book a call?")
    assert "https://calendly.com/t2b/intro" in reply


def test_a_non_contractor_is_never_offered_a_payment_link(monkeypatch):
    """A homeowner mid-qualification must fall through to the lead pipeline."""
    monkeypatch.setattr("state_store.get_contractor_subscription_cached", lambda phone: None)
    assert worker._contractor_billing_reply("+15559998888", "I want to buy and pay now") is None


def test_a_contractor_with_no_plan_is_not_minted_a_link(monkeypatch):
    """A subscription row with no tier means no plan — point at pricing, mint nothing."""
    monkeypatch.setattr(
        "state_store.get_contractor_subscription_cached",
        lambda phone: ("ct_test_77", None),
    )
    called = []
    monkeypatch.setattr(
        "closing.create_stripe_payment_link",
        lambda plan_id, contractor_id: called.append(1) or "https://should.not/happen",
    )
    assert worker._contractor_billing_reply("+15550001111", "renew") is None
    assert called == []


def test_a_plain_roofing_message_is_left_alone(monkeypatch, contractor):
    """A contractor asking about a roof is not a billing intent."""
    monkeypatch.setattr(
        "closing.create_stripe_payment_link",
        lambda plan_id, contractor_id: pytest.fail("must not mint a link for a roofing question"),
    )
    assert worker._contractor_billing_reply(contractor, "how many squares is a 2000 sq ft roof?") is None
