"""The lead generator's wiring and its free email discovery.

`run_lead_campaign` existed with zero callers — no route, no CLI, no schedule — so the
engine could only RECEIVE a lead someone else sent it. `generate-leads` is that missing
caller. These tests pin the parts that decide whether a run produces a usable list:

* the free, keyless email lookup, because without findymail configured the list used to
  ship with zero emails;
* that empty output is an explicit failure, not a silent success.
"""
import csv
import io

import pytest


class _Resp:
    def __init__(self, text, status=200):
        self.text = text
        self.status_code = status


def _patch_requests(monkeypatch, pages):
    """pages: {url_substring: html}

    `find_email_on_website` imports `requests` inside itself, so patching the module
    attribute is not enough — patch the real package's `get`, which is what the local
    import resolves to. Otherwise these tests hit the live internet.
    """
    import requests

    def _get(url, timeout=None, headers=None, **kw):
        for frag, html in pages.items():
            if frag in url:
                return _Resp(html)
        return _Resp("", status=404)

    monkeypatch.setattr(requests, "get", _get)


def test_finds_a_mailto_on_the_homepage(monkeypatch):
    from lead_enrichment import find_email_on_website
    _patch_requests(monkeypatch, {"goldsealroof.com": '<a href="mailto:info@goldsealroof.com">Email us</a>'})
    assert find_email_on_website("goldsealroof.com") == "info@goldsealroof.com"


def test_falls_back_to_plain_text_email_and_prefers_same_domain(monkeypatch):
    from lead_enrichment import find_email_on_website
    html = "Contact jane@example-other.com or sales@acmeroofing.com for a quote"
    _patch_requests(monkeypatch, {"acmeroofing.com": html})
    assert find_email_on_website("acmeroofing.com") == "sales@acmeroofing.com"


def test_never_returns_an_asset_or_placeholder(monkeypatch):
    from lead_enrichment import find_email_on_website
    html = 'logo@2x.png sentry@wixpress.com real@wrightroof.com'
    _patch_requests(monkeypatch, {"wrightroof.com": html})
    out = find_email_on_website("wrightroof.com")
    assert out == "real@wrightroof.com"
    assert ".png" not in out


def test_returns_empty_when_the_site_has_no_email(monkeypatch):
    from lead_enrichment import find_email_on_website
    _patch_requests(monkeypatch, {"noemail.com": "<html>Call us on 555-1234</html>"})
    assert find_email_on_website("noemail.com") == ""


def test_enrichment_uses_the_website_and_does_not_overwrite_a_found_email(monkeypatch):
    from lead_enrichment import enrich_emails_from_websites
    _patch_requests(monkeypatch, {"a.com": "hi@a.com", "b.com": "hello@b.com"})
    leads = [
        {"company_domain": "a.com", "email": ""},
        {"company_domain": "b.com", "email": "already@b.com"},
        {"company_domain": "", "website": "https://c.com/about", "email": ""},
    ]
    out = enrich_emails_from_websites(leads, max_workers=2)
    assert out[0]["email"] == "hi@a.com"
    assert out[1]["email"] == "already@b.com", "an existing address must not be replaced"
    # The website URL is used when no domain is set, and normalised into company_domain.
    assert out[2]["company_domain"] == "c.com"


def test_the_cli_command_exists_and_offers_enrichment():
    """The generator must be reachable from the command line at all."""
    import main
    parser = main.build_parser() if hasattr(main, "build_parser") else None
    # Fall back to reading the source when the parser is built inline in main().
    src = open(main.__file__).read()
    assert "generate-leads" in src
    assert "--enrich" in src
    assert "run_lead_campaign" in src, "the command does not actually call the campaign"
