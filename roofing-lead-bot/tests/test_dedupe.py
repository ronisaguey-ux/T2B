"""Fuzzy deduplication of a generated lead list.

The acquisition layer drops exact repeats; these tests pin the near-duplicate merge —
the same business listed twice with a slightly different name — and, just as important,
that two DIFFERENT businesses are never merged.
"""
from __future__ import annotations

import pytest

from dedupe import dedupe_leads


def test_shared_phone_merges_even_with_different_names():
    leads = [
        {"company": "Apex Roofing", "phone_number": "+13055550001"},
        {"company": "Apex Roofing Specialists", "phone_number": "(305) 555-0001"},
    ]
    out = dedupe_leads(leads)
    assert len(out) == 1
    assert out[0]["merged_from"] == 2


def test_merging_fills_blanks_without_overwriting():
    leads = [
        {"company": "A-1 All American Roofing", "phone_number": "+19545550192", "zip": "33301"},
        {"company": "A1 All American Roofing Solutions", "company_domain": "a1roofingfl.com",
         "website": "http://a1roofingfl.com", "zip": "33301"},
    ]
    out = dedupe_leads(leads)
    assert len(out) == 1
    # The survivor keeps its own phone and gains the website/domain from the duplicate.
    assert out[0]["phone_number"] == "+19545550192"
    assert out[0]["website"] == "http://a1roofingfl.com"


def test_same_name_different_zip_is_not_merged():
    leads = [
        {"company": "Biscayne Roofing", "phone_number": "+19045550003", "zip": "99999"},
        {"company": "Biscayne Roofing", "phone_number": "+13055550004", "zip": "33137"},
    ]
    assert len(dedupe_leads(leads)) == 2


def test_distinct_businesses_in_the_same_zip_are_kept():
    leads = [
        {"company": "Biscayne Roofing", "phone_number": "+13055550001", "zip": "33137"},
        {"company": "Brightwater Roofing", "phone_number": "+13055550002", "zip": "33137"},
        {"company": "Ace Plumbing", "phone_number": "+13055550003", "zip": "33137"},
    ]
    assert len(dedupe_leads(leads)) == 3


def test_shared_domain_merges():
    leads = [
        {"company": "Sunshine Roofing", "company_domain": "sunshineroof.com"},
        {"company": "Sunshine Roofing & Construction", "company_domain": "sunshineroof.com"},
    ]
    assert len(dedupe_leads(leads)) == 1


def test_every_survivor_reports_how_many_it_absorbed():
    leads = [
        {"company": "X Roofing", "phone_number": "+13055550001"},
        {"company": "Y Roofing", "phone_number": "+13055550002"},
        {"company": "X Roofing Co", "phone_number": "+13055550001"},
    ]
    out = dedupe_leads(leads)
    assert sum(l["merged_from"] for l in out) == 3
    assert all(l["merged_from"] >= 1 for l in out)


def test_single_and_empty_list_are_safe():
    assert dedupe_leads([]) == []
    one = dedupe_leads([{"company": "Solo Roofing"}])
    assert len(one) == 1 and one[0]["merged_from"] == 1


def test_deterministic():
    leads = [
        {"company": "Biscayne Roofing LLC", "phone_number": "+13055550001", "zip": "33137"},
        {"company": "Biscayne Roofing", "phone_number": "+13055550001", "zip": "33137"},
        {"company": "Other Co", "phone_number": "+13055559999", "zip": "33137"},
    ]
    a = dedupe_leads(leads)
    b = dedupe_leads(leads)
    assert [(l["company"], l["merged_from"]) for l in a] == [(l["company"], l["merged_from"]) for l in b]


def test_campaign_reports_the_dedupe_count(monkeypatch):
    """The pipeline must surface how many records were merged, not hide it."""
    import pipeline

    dupes = [
        {"company": "Apex Roofing", "phone_number": "+13055550001", "company_domain": ""},
        {"company": "Apex Roofing Specialists", "phone_number": "+13055550001", "company_domain": ""},
        {"company": "Solo Roofing", "phone_number": "+13055550099", "company_domain": ""},
    ]
    monkeypatch.setattr("pipeline.source_leads", lambda source, **kw: [dict(l) for l in dupes])
    res = pipeline.run_lead_campaign(place="Austin", category_terms=["roofing"], limit=5)
    assert res["report"]["acquired"] == 3
    assert res["report"]["sourced"] == 2
    assert res["report"]["deduped"] == 1
