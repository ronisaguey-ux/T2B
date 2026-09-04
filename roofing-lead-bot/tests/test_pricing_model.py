import pytest
from datetime import datetime, timedelta
import state_store
from pricing import (
    PRICING_TIERS,
    SubscriptionTier,
    credits_for_plan,
    price_for_plan,
    prorated_upgrade_credits,
    reset_at_renewal,
    calculate_dispute_refund,
)
from subscriptions import SubscriptionManager
from free_tier import TrialManager


@pytest.fixture
def clean_tenant():
    tid = "test_tenant_price_model_1"
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO contractor_account (contractor_id, business_name, credit_balance) VALUES (?, 'Price Roofing', 0)",
        (tid,)
    )
    conn.execute(
        "INSERT OR REPLACE INTO tenant (tenant_id, business_name) VALUES (?, 'Price Roofing')",
        (tid,)
    )
    conn.commit()
    yield tid
    conn = state_store._get_conn()
    conn.execute("DELETE FROM contractor_account WHERE contractor_id = ?", (tid,))
    conn.execute("DELETE FROM subscription WHERE tenant_id = ?", (tid,))
    conn.execute("DELETE FROM tenant WHERE tenant_id = ?", (tid,))
    conn.execute("DELETE FROM audit_log WHERE tenant_id = ?", (tid,))
    conn.commit()


def test_pricing_tiers_enum_and_constants():
    assert set(PRICING_TIERS.keys()) == {"trial", "starter", "growth", "pro"}
    assert credits_for_plan("starter") == 3
    assert credits_for_plan("growth") == 10
    assert credits_for_plan("pro") == 25
    assert price_for_plan("starter") == 500
    assert price_for_plan("growth") == 1500
    assert price_for_plan("pro") == 3000
    assert calculate_dispute_refund("wrong_number")["refund_credits"] == 1


def test_growth_spend_and_renewal_no_rollover(clean_tenant):
    """Create growth -> balance 10; spend 4 -> 6; simulate renewal -> balance 10 (not 16)."""
    sub = SubscriptionManager.create_subscription(clean_tenant, "growth")
    assert sub["tier"] == "growth"
    assert sub["credits"] == 10

    status = SubscriptionManager.get_subscription_status(clean_tenant)
    assert status["credits"] == 10

    # Spend 4 credits
    spent = SubscriptionManager.record_credit_spend(clean_tenant, 4, reason="lead_unlock")
    assert spent is True
    status = SubscriptionManager.get_subscription_status(clean_tenant)
    assert status["credits"] == 6

    # Simulate renewal -> balance resets to 10 (NO rollover of remaining 6)
    renewal = SubscriptionManager.simulate_renewal(clean_tenant)
    assert renewal["credits"] == 10
    status = SubscriptionManager.get_subscription_status(clean_tenant)
    assert status["credits"] == 10


def test_upgrade_mid_cycle_keeps_renewal_and_prorates(clean_tenant):
    """Upgrade mid-cycle keeps renewal_date and adds prorated credits."""
    sub = SubscriptionManager.create_subscription(clean_tenant, "starter")
    orig_renewal = sub["renewal_date"]

    # Upgrade to growth mid-cycle
    upgrade = SubscriptionManager.apply_upgrade(clean_tenant, "growth")
    assert upgrade["tier"] == "growth"
    assert upgrade["renewal_date"] == orig_renewal

    # Prorated credits: ~3 starter prorated + 10 growth = 13 credits
    status = SubscriptionManager.get_subscription_status(clean_tenant)
    assert status["credits"] >= 10
    assert status["renewal_date"] == orig_renewal


def test_pending_downgrade_applies_only_at_renewal(clean_tenant):
    """Pending downgrade only applies at renewal."""
    SubscriptionManager.create_subscription(clean_tenant, "pro")
    status = SubscriptionManager.get_subscription_status(clean_tenant)
    assert status["tier"] == "pro"
    assert status["credits"] == 25

    # Request downgrade to growth
    downgrade = SubscriptionManager.apply_downgrade(clean_tenant, "growth")
    assert downgrade["pending_downgrade_plan"] == "growth"

    # Status before renewal: still pro
    status = SubscriptionManager.get_subscription_status(clean_tenant)
    assert status["tier"] == "pro"
    assert status["pending_downgrade"] == "growth"

    # Simulate renewal -> switches to growth and resets balance to 10
    renewal = SubscriptionManager.simulate_renewal(clean_tenant)
    assert renewal["tier"] == "growth"
    assert renewal["credits"] == 10

    status = SubscriptionManager.get_subscription_status(clean_tenant)
    assert status["tier"] == "growth"
    assert status["pending_downgrade"] is None


def test_trial_lifecycle(clean_tenant):
    """Trial manager: grants 3 credits, active 7 days; after simulated 8 days -> expired and credits revoked."""
    res = TrialManager.grant_trial(clean_tenant)
    assert res["success"] is True
    assert res["credits"] == 3

    conn = state_store._get_conn()
    bal = conn.execute("SELECT credit_balance FROM contractor_account WHERE contractor_id = ?", (clean_tenant,)).fetchone()[0]
    assert bal == 3
    assert TrialManager.is_trial_active(clean_tenant) is True
    assert TrialManager.days_left(clean_tenant) == 7

    # Simulate 8 days passed by adjusting trial state
    state = state_store.get_user_state(f"trial:{clean_tenant}")
    past = (datetime.now() - timedelta(days=1)).isoformat()
    state["trial_expires_at"] = past
    state_store.save_user_state(f"trial:{clean_tenant}", state)

    assert TrialManager.is_trial_active(clean_tenant) is False
    assert TrialManager.days_left(clean_tenant) == 0

    # Expiration revokes credits
    expired = TrialManager.check_and_expire_trial(clean_tenant)
    assert expired is True
    bal_after = conn.execute("SELECT credit_balance FROM contractor_account WHERE contractor_id = ?", (clean_tenant,)).fetchone()[0]
    assert bal_after == 0
