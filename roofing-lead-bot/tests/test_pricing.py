import pytest
from pricing import PRICING_TIERS, LeadQuality, SubscriptionTier
from app import app


def test_lead_quality_pricing():
    assert LeadQuality.BUDGET.price_cents == 1000      # $10.00
    assert LeadQuality.STANDARD.price_cents == 3000    # $30.00
    assert LeadQuality.PREMIUM.price_cents == 8000     # $80.00


def test_pricing_plans_api():
    app.config["TESTING"] = True
    with app.test_client() as client:
        res = client.get("/api/plans")
        assert res.status_code == 200
        data = res.get_json()
        assert data["status"] == "success"
        tier_ids = [p["tier_id"] for p in data["plans"]]
        assert "free" in tier_ids
        assert "starter_5x10" in tier_ids
        assert "starter_5x30" in tier_ids
