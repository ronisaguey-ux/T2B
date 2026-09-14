import os
import json
import pytest
import sqlite3
from state_store import _get_conn, find_fuzzy_duplicate_lead
from lead_enrichment import enrich_lead_oss, probe_domain_mx, generate_email_permutations


def _patch_enrichment_network(monkeypatch, mx_ok=True):
    """Make enrich_lead_oss offline and deterministic.

    Two separate live lookups have to be neutralised: our own MX probe, and
    email-validator's `check_deliverability=True`, which does its own DNS query
    per candidate. Tests here previously passed only because a repo-root `dns/`
    shim fabricated an MX for every domain — so they asserted success without
    ever exercising a real lookup.
    """
    import lead_enrichment

    if mx_ok:
        monkeypatch.setattr(
            lead_enrichment, "probe_domain_mx",
            lambda domain: (True, f"MX found: mail.{domain}"),
        )
    else:
        monkeypatch.setattr(
            lead_enrichment, "probe_domain_mx",
            lambda domain: (False, "Null MX: no mail exchanger"),
        )

    class _Validated:
        def __init__(self, email):
            self.normalized = email
            self.email = email

    monkeypatch.setattr(
        lead_enrichment, "validate_email",
        lambda cand, check_deliverability=True: _Validated(cand.lower()),
    )
    lead_enrichment._domain_mx_cache.clear()


def test_oss_enrichment_dns_probe_valid_mx(monkeypatch):
    """B8-T1: Valid domain MX results in valid email status."""
    _patch_enrichment_network(monkeypatch, mx_ok=True)
    lead = {
        "first_name": "Carlos",
        "last_name": "Mendez",
        "company_domain": "miamiroofpros.com",
        "score": 60
    }
    enriched = enrich_lead_oss(lead)
    assert enriched["email_status"] == "valid"
    assert "@miamiroofpros.com" in enriched["email"]
    assert "MX found" in enriched["evidence"]


def test_oss_enrichment_dns_probe_null_mx(monkeypatch):
    """B8-T1: Null / nonexistent MX records results in invalid email status."""
    _patch_enrichment_network(monkeypatch, mx_ok=False)
    lead = {
        "first_name": "Test",
        "last_name": "User",
        "company_domain": "null-mx.com",
        "score": 60
    }
    enriched = enrich_lead_oss(lead)
    assert enriched["email_status"] == "invalid"
    assert enriched["email"] == ""
    assert enriched["enrichment_status"] == "no_mx"


def test_dns_probe_reports_failure_for_a_domain_with_no_mx(monkeypatch):
    """The MX probe must be able to FAIL.

    This is the regression guard for the removed shim: it returned a fabricated
    MX record for every domain that was not one of five hard-coded strings, so
    probe_domain_mx could never reject anything and bad leads were enriched as
    if valid.
    """
    import dns.resolver
    import lead_enrichment

    def _nxdomain(*a, **k):
        raise dns.resolver.NXDOMAIN("no such domain")

    monkeypatch.setattr(dns.resolver, "resolve", _nxdomain)
    lead_enrichment._domain_mx_cache.clear()

    has_mx, evidence = probe_domain_mx("this-domain-does-not-exist-xyz123.com")
    assert has_mx is False
    assert "error" in evidence.lower()


def test_oss_enrichment_score_gate(monkeypatch):
    """B8-T1: Enrichment is gated to score >= 45."""
    _patch_enrichment_network(monkeypatch, mx_ok=True)
    lead_low = {
        "first_name": "Low",
        "last_name": "Score",
        "company_domain": "validroofing.com",
        "score": 35
    }
    enriched_low = enrich_lead_oss(lead_low)
    assert enriched_low["enrichment_status"] == "skipped_low_score"
    assert enriched_low["email"] == ""

    lead_high = {
        "first_name": "High",
        "last_name": "Score",
        "company_domain": "validroofing.com",
        "score": 55
    }
    enriched_high = enrich_lead_oss(lead_high)
    assert enriched_high["email_status"] == "valid"


def test_fuzzy_dedupe_ingress_nickname_and_zip():
    """B8-T2: 'Bob Smith 78701' duplicates 'Robert Smith 78701' within 30d -> flagged."""
    conn = _get_conn()
    existing_lead_id = "lead_robert_78701"
    with conn:
        conn.execute("DELETE FROM lead WHERE lead_id = ?", (existing_lead_id,))
        conn.execute(
            """INSERT INTO lead (lead_id, tenant_id, vertical, lead_data, status, created_at)
               VALUES (?, 'tenant_1', 'roofing', ?, 'new', datetime('now'))""",
            (existing_lead_id, json.dumps({"first_name": "Robert", "last_name": "Smith", "zip": "78701"}))
        )

    # Ingress inquiry from "Bob Smith 78701"
    dup = find_fuzzy_duplicate_lead(name="Bob Smith", zip_code="78701", days=30)
    assert dup is not None
    assert dup["lead_id"] == existing_lead_id
    assert dup["similarity"] >= 80.0

    # Different zip code -> not a duplicate
    no_dup = find_fuzzy_duplicate_lead(name="Bob Smith", zip_code="33101", days=30)
    assert no_dup is None


def test_requirements_file_has_oss_pins():
    """B8-T1/T2: requirements.txt contains email-validator, dnspython, rapidfuzz, json-repair."""
    req_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "../requirements.txt"))
    with open(req_path, "r") as f:
        content = f.read()

    assert "email-validator" in content
    assert "dnspython" in content
    assert "rapidfuzz" in content
    assert "json-repair" in content
    assert "phonenumbers" in content
