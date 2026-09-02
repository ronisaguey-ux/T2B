import pytest
from pricing import PRICING_TIERS, SubscriptionTier, credits_for_plan, price_for_plan
from app import app


def test_pricing_tiers_structure():
    assert set(PRICING_TIERS.keys()) == {"trial", "starter", "growth", "pro"}
    assert PRICING_TIERS["starter"].monthly_price_cents == 500
    assert PRICING_TIERS["starter"].credits == 3
    assert PRICING_TIERS["growth"].monthly_price_cents == 1500
    assert PRICING_TIERS["growth"].credits == 10
    assert PRICING_TIERS["pro"].monthly_price_cents == 5000
    assert PRICING_TIERS["pro"].credits == 40


def test_pricing_plans_api():
    app.config["TESTING"] = True
    with app.test_client() as client:
        res = client.get("/api/plans")
        assert res.status_code == 200
        data = res.get_json()
        assert data["status"] == "success"
        tier_ids = [p["tier_id"] for p in data["plans"]]
        assert "starter" in tier_ids
        assert "growth" in tier_ids
        assert "pro" in tier_ids
        assert "free" not in tier_ids
