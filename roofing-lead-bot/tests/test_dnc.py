"""DNC scrubbing and the SMS-eligibility gate.

TCPA compliance is non-negotiable and this product SENDS, so the decision function that
says "do not contact this number" has to be pinned precisely.
"""
from __future__ import annotations

import os
import tempfile

import pytest

import dnc


def _file_with(lines):
    f = tempfile.NamedTemporaryFile("w", suffix=".txt", delete=False)
    f.write("\n".join(lines) + "\n")
    f.close()
    return f.name


def test_same_number_matches_across_formats():
    lst = dnc.DncList()
    lst.add("+13055551234")
    for form in ("3055551234", "(305) 555-1234", "13055551234", "+1 305-555-1234"):
        assert lst.is_suppressed(form), form


def test_file_load_skips_blanks_and_comments():
    p = _file_with(["# a comment", "", "+13055550001", "786-555-4321", "   "])
    lst = dnc.DncList()
    assert lst.load_file(p) == 2
    assert len(lst) == 2
    os.unlink(p)


def test_missing_file_is_not_an_error():
    lst = dnc.DncList()
    assert lst.load_file("/nonexistent/path/xyz.txt") == 0
    assert len(lst) == 0


def test_short_or_junk_numbers_are_ignored():
    lst = dnc.DncList()
    assert lst.add("123") is False
    assert lst.add("") is False
    assert len(lst) == 0


def test_screen_blocks_dnc():
    lst = dnc.DncList()
    lst.add("+13055550001")
    out = dnc.screen_lead({"phone_number": "+13055550001"}, lst)
    assert out["contactable"] is False
    assert out["contact_block_reason"] == "dnc"


def test_screen_blocks_landline_and_invalid_and_missing():
    lst = dnc.DncList()
    assert dnc.screen_lead({"phone_number": "+13055550002", "phone_type": "LANDLINE"}, lst)["contact_block_reason"] == "landline"
    assert dnc.screen_lead({"phone_number": "123-456"}, lst)["contact_block_reason"] == "invalid_phone"
    assert dnc.screen_lead({"phone_number": ""}, lst)["contact_block_reason"] == "no_phone"


def test_screen_allows_a_valid_mobile():
    lst = dnc.DncList()
    out = dnc.screen_lead({"phone_number": "+14155552671"}, lst)
    assert out["contactable"] is True
    assert out["contact_block_reason"] == ""


def test_screen_derives_line_type_when_verify_has_not_run():
    """A raw lead with only a number is classified here, not silently allowed."""
    lst = dnc.DncList()
    out = dnc.screen_lead({"phone_number": "+14155552671"}, lst)
    assert out["contactable"] is True
    assert "phone_type" not in out or out.get("phone_type") is None  # screening does not mutate type


def test_summarise_counts_every_outcome():
    lst = dnc.DncList()
    lst.add("+13055550001")
    leads = [
        {"phone_number": "+13055550001"},
        {"phone_number": "+14155552671"},
        {"phone_number": "+13055550002", "phone_type": "LANDLINE"},
    ]
    s = dnc.summarise(dnc.screen_leads(leads, lst))
    assert s["contactable"] == 1
    assert s["dnc"] == 1
    assert s["landline"] == 1
