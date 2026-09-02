import pytest
from src.core.schemas import LeadExtraction, ExtractionSlot
from src.core.scoring import compute_score


def test_scoring_max_points_sum():
    """All maximum signals sum to exactly 100 points."""
    ext = LeadExtraction(
        sqft=ExtractionSlot(value=3500, confidence=1.0, evidence="3500 sqft"),
        budget_band=ExtractionSlot(value="30000", confidence=1.0, evidence="$30,000 budget"),
        leak_now=ExtractionSlot(value=True, confidence=1.0, evidence="leaking right now"),
        damage_type=ExtractionSlot(value="hurricane", confidence=1.0, evidence="hurricane damage"),
        membrane_type=ExtractionSlot(value="TPO", confidence=1.0, evidence="TPO"),
        slope=ExtractionSlot(value="flat", confidence=1.0, evidence="flat"),
        address_present=ExtractionSlot(value=True, confidence=1.0, evidence="123 Ocean Dr"),
    )
    # 5+ turns, reply in 2 minutes
    res = compute_score(ext, turns_count=5, first_reply_ms=120000.0, contact_offered="address")
    assert res["score"] == 100
    assert res["band"] == "hot"
    assert res["score_version"] == 2


def test_scoring_unstated_budget_gives_zero_points():
    """Unstated budget must yield 0 points and never be inferred."""
    ext = LeadExtraction(
        sqft=ExtractionSlot(value=2500, confidence=1.0, evidence="2500 sqft"),
        # budget_band omitted
    )
    res = compute_score(ext, turns_count=1)
    budget_factors = [f for f in res["factors"] if f["signal"] == "Budget band"]
    assert len(budget_factors) == 0
    assert res["score_fallback_used"] is True


def test_scoring_bands():
    """Score bands correctly separate hot (>=70), warm (45-69), nurture (<45)."""
    # Hot: 70+
    ext_hot = LeadExtraction(
        sqft=ExtractionSlot(value=3200, confidence=1.0, evidence="3200"),  # 20
        budget_band=ExtractionSlot(value="25k", confidence=1.0, evidence="25k"),  # 20
        leak_now=ExtractionSlot(value=True, confidence=1.0, evidence="leaking"),  # 15
        damage_type=ExtractionSlot(value="hail", confidence=1.0, evidence="hail"),  # 10
    )
    res_hot = compute_score(ext_hot, turns_count=3, first_reply_ms=60000.0)  # +10 eng, +10 resp = 85
    assert res_hot["band"] == "hot"
    assert res_hot["score"] >= 70

    # Warm: 45 - 69
    ext_warm = LeadExtraction(
        sqft=ExtractionSlot(value=1500, confidence=1.0, evidence="1500"),  # 10
        damage_type=ExtractionSlot(value="maintenance", confidence=1.0, evidence="aging"),  # 4
    )
    res_warm = compute_score(ext_warm, turns_count=3, first_reply_ms=200000.0, contact_offered="property")  # 10+4+10+10+3 = 37
    # Let's adjust to be in warm band
    ext_warm.timeline = ExtractionSlot(value="soon", confidence=1.0, evidence="soon")  # +10 => 47
    res_warm = compute_score(ext_warm, turns_count=3, first_reply_ms=200000.0, contact_offered="property")
    assert res_warm["band"] == "warm"
    assert 45 <= res_warm["score"] <= 69

    # Nurture: < 45
    ext_nurture = LeadExtraction(
        sqft=ExtractionSlot(value=500, confidence=1.0, evidence="500"),  # 5
    )
    res_nurture = compute_score(ext_nurture, turns_count=1, first_reply_ms=8000000.0)  # 5 + 3 + 0 = 8
    assert res_nurture["band"] == "nurture"
    assert res_nurture["score"] < 45
