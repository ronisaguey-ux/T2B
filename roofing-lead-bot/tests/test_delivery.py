"""Deliverable generation — CSV/XLSX/Markdown export of leads."""
from __future__ import annotations

import csv
import io

import pytest

from delivery import export_leads, mime_for, to_csv, to_markdown, to_xlsx

COMPANY_LEADS = [
    {
        "company": "Proven Plumbing & Air",
        "company_domain": "callproven.com",
        "phone_number": "5122651428",
        "website": "https://www.callproven.com",
        "address": "123 Main St", "city": "Austin", "state": "TX", "zip": "78701",
        "category": "plumber", "source": "overture",
    },
    {
        "company": "Westmoreland Plumbing",
        "company_domain": "westmorelandplumbing.com",
        "phone_number": "5122887590",
        "website": "https://www.westmorelandplumbing.com",
        "address": "", "city": "Austin", "state": "TX", "zip": "78704",
        "category": "plumber", "source": "overture",
    },
]

PERSON_LEADS = [
    {
        "first_name": "Carlos", "last_name": "Mendez",
        "company": "Miami Roof Pros", "company_domain": "miamiroofpros.com",
        "title": "Owner", "phone_number": "+13055550199",
        "email": "carlos@miamiroofpros.com",
    },
]


def test_csv_has_bom_and_header_and_rows():
    data = to_csv(COMPANY_LEADS)
    text = data.decode("utf-8")
    assert text.startswith("\ufeff"), "CSV must carry a UTF-8 BOM for Excel"
    lines = text.lstrip("\ufeff").splitlines()
    assert "company" in lines[0] and "phone_number" in lines[0]
    assert len(lines) == 1 + len(COMPANY_LEADS)
    assert "Proven Plumbing & Air" in text


def test_csv_round_trips():
    text = to_csv(COMPANY_LEADS).decode("utf-8-sig")
    reader = csv.DictReader(io.StringIO(text))
    rows = list(reader)
    assert rows[0]["company"] == "Proven Plumbing & Air"
    assert rows[0]["phone_number"] == "5122651428"


def test_xlsx_is_valid_and_contains_data():
    data = to_xlsx(COMPANY_LEADS)
    # XLSX is a ZIP; the workbook XML must contain the lead and the shared
    # strings the header/values.
    assert data[:2] == b"PK", "xlsx must be a ZIP archive"
    import zipfile
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        names = z.namelist()
        assert any(n == "xl/worksheets/sheet1.xml" for n in names)
        sheet = z.read("xl/worksheets/sheet1.xml").decode("utf-8")
        strings = z.read("xl/sharedStrings.xml").decode("utf-8")
    assert "Proven Plumbing &amp; Air" in strings or "Proven Plumbing & Air" in strings
    assert "5122651428" in strings


def test_markdown_table():
    text = to_markdown(COMPANY_LEADS).decode("utf-8")
    assert "| company |" in text
    assert "| Proven Plumbing & Air |" in text
    assert text.count("|") > 10


def test_company_and_person_leads_share_columns():
    # Both shapes must serialize without error and produce a consistent header.
    a = to_csv(COMPANY_LEADS).decode("utf-8-sig")
    b = to_csv(PERSON_LEADS).decode("utf-8-sig")
    assert a.splitlines()[0] == b.splitlines()[0]
    assert "Carlos" in b and "Miami Roof Pros" in b


def test_csv_injection_is_neutralized():
    leads = [{"company": "=HYPERLINK(\"http://evil\")", "phone_number": "+1512",
              "address": "@cmd|' /C calc", "first_name": "Bob"}]
    text = to_csv(leads).decode("utf-8-sig")
    assert "'=HYPERLINK" in text
    assert "'@cmd" in text


def test_export_leads_dispatches():
    assert export_leads(COMPANY_LEADS, "csv") == to_csv(COMPANY_LEADS)
    assert export_leads(COMPANY_LEADS, "xlsx") == to_xlsx(COMPANY_LEADS)
    assert export_leads(COMPANY_LEADS, "md") == to_markdown(COMPANY_LEADS)
    assert export_leads(COMPANY_LEADS) == to_csv(COMPANY_LEADS)  # default


def test_export_unknown_format_raises():
    with pytest.raises(ValueError):
        export_leads(COMPANY_LEADS, "pdf")


def test_mime_types():
    assert mime_for("csv") == "text/csv"
    assert mime_for("xlsx").startswith("application/vnd.openxmlformats")
    assert mime_for("md") == "text/markdown"
    assert mime_for("nope") == "application/octet-stream"
