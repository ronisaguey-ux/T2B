"""A lead dropped by a filter ERROR must be recorded, not silently deleted.

The old code did `continue` on any exception: the lead was neither kept nor
recorded, so a transient provider blip silently deleted real prospects and
nobody could tell how many. These tests pin the three dispositions in place.
"""
import asyncio
import pytest

import ai_filter
from ai_filter import LeadFilterResult, filter_leads


def _run(coro):
    return asyncio.run(coro)


def test_failed_lead_is_recorded_not_dropped(monkeypatch):
    """An exception on one lead must appear in report['failed']."""
    async def boom(lead, criteria, sem):
        if lead["company"] == "bad":
            raise RuntimeError("provider 503")
        return LeadFilterResult(keep=True, reason="ok")

    monkeypatch.setattr(ai_filter, "_filter_single_lead", boom)
    report = {}
    leads = [{"company": "good"}, {"company": "bad"}, {"company": "good2"}]
    kept = _run(filter_leads(leads, report=report))

    assert [l["company"] for l in kept] == ["good", "good2"]
    assert len(report["failed"]) == 1, "the failed lead must be recorded"
    _, err = report["failed"][0]
    assert "provider 503" in err
    assert report["rejected"] == []


def test_rejected_lead_records_its_reason(monkeypatch):
    """A deliberate keep=False must carry its reason, not just disappear."""
    async def decide(lead, criteria, sem):
        if lead["company"] == "nope":
            return LeadFilterResult(keep=False, reason="not a roofing company")
        return LeadFilterResult(keep=True, reason="ok")

    monkeypatch.setattr(ai_filter, "_filter_single_lead", decide)
    report = {}
    kept = _run(filter_leads([{"company": "yes"}, {"company": "nope"}], report=report))

    assert len(kept) == 1
    assert len(report["rejected"]) == 1
    lead, reason = report["rejected"][0]
    assert lead["company"] == "nope"
    assert "roofing" in reason


def test_unexpected_result_type_is_a_failure_not_a_rejection(monkeypatch):
    """A contract violation must not masquerade as a considered decision."""
    async def weird(lead, criteria, sem):
        return "i am not a LeadFilterResult"

    monkeypatch.setattr(ai_filter, "_filter_single_lead", weird)
    report = {}
    kept = _run(filter_leads([{"company": "x"}], report=report))

    assert kept == []
    assert len(report["failed"]) == 1
    assert report["rejected"] == []
