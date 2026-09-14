"""Pipeline orchestrator — source -> filter -> deliver, joined."""
from __future__ import annotations

import pytest

from pipeline import run_lead_campaign

# A deterministic set of leads to feed the mocked source.
SAMPLE = [
    {"company": "Acme Electric", "company_domain": "acme.com",
     "phone_number": "5120001111", "category": "electrician", "source": "overture"},
    {"company": "Bob's HVAC", "company_domain": "bobshvac.com",
     "phone_number": "5120002222", "category": "hvac", "source": "overture"},
    {"company": "Carla's Solar", "company_domain": "carlasolar.com",
     "phone_number": "5120003333", "category": "solar", "source": "overture"},
]


def _fake_source(source, **kwargs):
    assert source == "overture"
    assert kwargs["place"]
    assert kwargs["category_terms"]
    return [dict(l) for l in SAMPLE]


def test_no_criteria_ships_broad_and_cheap(monkeypatch):
    monkeypatch.setattr("pipeline.source_leads", _fake_source)
    out = run_lead_campaign(place="Austin", category_terms=["electrician"], limit=50)
    assert out["report"]["sourced"] == 3
    assert out["report"]["kept"] == 3
    assert out["report"]["rejected"] == 0
    assert len(out["leads"]) == 3
    assert out["deliverable"].startswith(b"\xef\xbb\xbf")  # CSV BOM
    assert out["mime"] == "text/csv"


def test_criteria_runs_filter_and_reports_rejections(monkeypatch):
    monkeypatch.setattr("pipeline.source_leads", _fake_source)

    def fake_filter(leads, criteria):
        # keep only the electrician; reject the rest with a reason
        return [l for l in leads if l["category"] == "electrician"]

    out = run_lead_campaign(
        place="Austin", category_terms=["electrician", "hvac"],
        criteria="licensed electricians only", _filter=fake_filter)
    assert out["report"]["sourced"] == 3
    assert out["report"]["kept"] == 1
    assert out["report"]["rejected"] == 2
    assert out["leads"][0]["company"] == "Acme Electric"


def test_filter_can_drop_to_zero_and_that_is_reported(monkeypatch):
    monkeypatch.setattr("pipeline.source_leads", _fake_source)

    out = run_lead_campaign(
        place="Austin", category_terms=["electrician"],
        criteria="something impossible", _filter=lambda leads, c: [])
    assert out["report"]["sourced"] == 3
    assert out["report"]["kept"] == 0
    # 0 kept -> an empty deliverable, still a valid file, not a crash.
    assert out["deliverable"]


def test_unknown_source_raises(monkeypatch):
    with pytest.raises(ValueError):
        run_lead_campaign(place="Austin", category_terms=["x"], source="nope")


def test_unknown_format_raises(monkeypatch):
    monkeypatch.setattr("pipeline.source_leads", _fake_source)
    with pytest.raises(ValueError):
        run_lead_campaign(place="Austin", category_terms=["x"], fmt="pdf")


def test_xlsx_and_md_formats(monkeypatch):
    monkeypatch.setattr("pipeline.source_leads", _fake_source)
    for fmt, prefix in (("xlsx", b"PK"), ("md", b"| company |")):
        out = run_lead_campaign(place="Austin", category_terms=["x"], fmt=fmt)
        assert out["deliverable"].startswith(prefix) or prefix in out["deliverable"]
