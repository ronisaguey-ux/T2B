"""Overture Maps acquisition — unit + contract tests.

The live query path (duckdb httpfs over the public S3 dataset) is proven in a
separate smoke script and requires network; these tests mock duckdb so the
mapping, normalization and dedupe logic are deterministic and network-free.
"""
from __future__ import annotations

import duckdb
import pytest

from overture_source import (
    _build_query,
    _parse_record,
    deduplicate,
    domain_from_url,
    normalize_phone,
    source_leads_from_overture,
)


# ---- pure helpers ----------------------------------------------------------

@pytest.mark.parametrize("url,expected", [
    ("https://www.callproven.com/", "callproven.com"),
    ("http://www.yelp.com/biz/americ", "yelp.com"),
    ("https://sub.example.co.uk/path?q=1", "example.co.uk"),
    ("www.airruns.com", "airruns.com"),
    ("", ""),
    ("not a url", ""),
    ("192.168.1.1", ""),
])
def test_domain_from_url(url, expected):
    assert domain_from_url(url) == expected


@pytest.mark.parametrize("phone,expected", [
    ("(512) 265-1428", "5122651428"),
    ("+15125663166", "+15125663166"),
    ("5122887590", "5122887590"),
    ("+1 (512) 443-7060", "+15124437060"),
    ("", ""),
])
def test_normalize_phone(phone, expected):
    assert normalize_phone(phone) == expected


# ---- row mapping -----------------------------------------------------------

def test_parse_record_maps_overture_row():
    columns = ["name", "phone", "website", "address", "city", "state", "zip",
               "category", "source_id"]
    row = ("Proven Plumbing & Air", "(512) 265-1428",
           "https://www.callproven.com", "123 Main St", "Austin", "TX", "78701",
           "plumber", "08a1c2d3")
    lead = _parse_record(row, columns)
    assert lead["company"] == "Proven Plumbing & Air"
    assert lead["phone_number"] == "5122651428"
    assert lead["company_domain"] == "callproven.com"
    assert lead["city"] == "Austin"
    assert lead["source"] == "overture"
    assert lead["source_id"] == "08a1c2d3"


def test_parse_record_drops_identityless_row():
    columns = ["name", "phone", "website", "address", "city", "state", "zip",
               "category", "source_id"]
    row = ("", "", "", "", "", "", "", "plumber", "x")
    assert _parse_record(row, columns) is None


# ---- query builder ---------------------------------------------------------

def test_build_query_contains_terms_and_bbox():
    q = _build_query(["plumb", "hvac"], (-97.95, 30.10, -97.55, 30.52), 50)
    assert "ILIKE '%plumb%'" in q
    assert "ILIKE '%hvac%'" in q
    assert "-97.95" in q and "30.52" in q
    assert "LIMIT 50" in q
    assert "theme=places/type=place" in q


# ---- dedupe ----------------------------------------------------------------

def test_deduplicate_prefers_phone_then_domain():
    leads = [
        {"company": "A", "phone_number": "5122651428", "company_domain": "a.com"},
        {"company": "A dup", "phone_number": "5122651428", "company_domain": "a.com"},
        {"company": "B", "phone_number": "", "company_domain": "b.com"},
        {"company": "B dup", "phone_number": "", "company_domain": "b.com"},
        {"company": "C", "phone_number": "9990001111", "company_domain": ""},
    ]
    out = deduplicate(leads)
    assert [l["company"] for l in out] == ["A", "B", "C"]


# ---- acquisition (mocked duckdb) -------------------------------------------

class _FakeConnection:
    """Stands in for a duckdb connection: `execute` returns canned rows for the
    SELECT and is a no-op for the INSTALL/LOAD bootstrap statements."""

    def __init__(self, rows, columns):
        self._rows = rows
        self._columns = columns
        self.description = [(c,) for c in columns]

    def execute(self, sql):
        # INSTALL/LOAD statements are setup noise; only the real SELECT is
        # validated (the query builder has its own dedicated test).
        if sql.strip().upper().startswith("INSTALL") or sql.strip().upper().startswith("LOAD"):
            return self
        assert "theme=places/type=place" in sql, sql
        assert "hive_partitioning" in sql, sql
        self._last_query = sql
        return self

    def fetchall(self):
        return self._rows

    def close(self):
        pass


class _FakeDuckDB:
    """Module-level fake for `import duckdb`: exposes `connect()`."""

    def __init__(self, rows, columns):
        self.rows = rows
        self.columns = columns

    def connect(self):
        return _FakeConnection(self.rows, self.columns)


def test_source_leads_from_overture_returns_mapped_rows(monkeypatch):
    columns = ["name", "phone", "website", "address", "city", "state", "zip",
               "category", "source_id"]
    rows = [
        ("Proven Plumbing", "(512) 265-1428", "https://www.callproven.com",
         "123 Main St", "Austin", "TX", "78701", "plumber", "a1"),
        ("", "", "", "", "", "", "", "plumber", "drop-me"),
    ]
    monkeypatch.setitem(__import__("sys").modules, "duckdb", _FakeDuckDB(rows, columns))

    leads = source_leads_from_overture(["plumb"], (-97.95, 30.10, -97.55, 30.52), 50)
    assert len(leads) == 1
    assert leads[0]["company"] == "Proven Plumbing"
    assert leads[0]["company_domain"] == "callproven.com"


def test_source_leads_requires_category_terms(monkeypatch):
    monkeypatch.setitem(__import__("sys").modules, "duckdb",
                        _FakeDuckDB([], ["name", "phone"]))
    with pytest.raises(ValueError):
        source_leads_from_overture([], (-97.95, 30.10, -97.55, 30.52))


def test_source_leads_raises_on_duckdb_missing(monkeypatch):
    import sys
    # None in sys.modules makes `import duckdb` raise ImportError, so the
    # ImportError branch is exercised instead of hitting the live S3 dataset.
    monkeypatch.setitem(sys.modules, "duckdb", None)
    with pytest.raises(RuntimeError):
        source_leads_from_overture(["plumb"], (-97.95, 30.10, -97.55, 30.52))
