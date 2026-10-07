"""Lead deliverable generation — the "we deliver a file" half of the product.

The audit's s5-delivery track and the product promise both say the customer pays
for a FILE of leads (CSV/PDF/MD), and there is no code that produces one: the
`export` lead action in api/leads.py returns `{"success": True}` and nothing
else. This module turns a list of lead dicts into a real deliverable.

Leads arrive in two shapes and this normalizes both into one column set:

  - Company-centric (Overture Maps, overture_source.py): company,
    company_domain, phone_number, website, address, city, state, zip, category.
  - Person-centric (LeadSchema): first_name, last_name, company,
    company_domain, title, phone_number, email.

Column order is the union, company/contact first, contact fields before the
ones that are empty in company leads, so a spreadsheet is readable rather than a
wall of blanks.

Formats:
  - csv   — stdlib csv, UTF-8 with BOM so Excel opens it correctly.
  - xlsx  — XlsxWriter (BSD-2, zero deps): a native Excel Table with a header
            row styled, autofilter, frozen header, column widths.
  - md    — a GitHub-flavored Markdown table.

CSV injection is neutralized on write: a value that would be interpreted as a
formula by a spreadsheet reader is prefixed with an apostrophe (the same rule
lead_sourcing applies on ingest; applied here too because a scraped company name
or address could legitimately start with '=' or '@').
"""

from __future__ import annotations

import csv
import io
import json
import re
from typing import Dict, List, Sequence

# Order matters: it is the column order of every export. The first block is identity
# and contact; the second is verification (contact_verify); the third is intent
# (intent_engine). Verification and intent columns are appended, never interleaved, so a
# spreadsheet stays readable when they are empty.
_COLUMNS: List[str] = [
    "company",
    "first_name",
    "last_name",
    "title",
    "phone_number",
    "email",
    "company_domain",
    "website",
    "address",
    "city",
    "state",
    "zip",
    "category",
    "source",
    # verification (contact_verify.verify_leads)
    "phone_e164",
    "phone_valid",
    "phone_type",
    "phone_can_sms",
    "email_status",
    # compliance (dnc.screen_leads)
    "contactable",
    "contact_block_reason",
    # intent (intent_engine.annotate_leads_with_intent)
    "intent_score",
    "intent_events",
    "nearest_intent_kind",
    "nearest_intent_date",
    "nearest_intent_km",
]

_CSV_INJECTION_RE = re.compile(r'^\s*[=+\-@\uFF1D]')
# Phone-like values start with + or a digit and are made only of dialling characters.
# They must NOT be apostrophe-prefixed by the injection guard: a valid E.164 number
# starts with '+', and neutralising it would corrupt the single most important field in
# the file (and break re-parsing, since our own importer reads the apostrophe literally).
_PHONE_LIKE_RE = re.compile(r"^\+?\d[\d\s().\-]{5,}$")


def _cell(value) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if _CSV_INJECTION_RE.match(text) and not _PHONE_LIKE_RE.match(text):
        text = "'" + text
    return text


def _rows(leads: Sequence[Dict]) -> List[List[str]]:
    """Normalize every lead to one ordered column set."""
    return [[_cell(lead.get(col)) for col in _COLUMNS] for lead in leads]


def _csv_bytes(columns: Sequence[str], rows: Sequence[Sequence[str]]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(columns)
    writer.writerows(rows)
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def _markdown_bytes(columns: Sequence[str], rows: Sequence[Sequence[str]]) -> bytes:
    lines = ["| " + " | ".join(columns) + " |",
             "| " + " | ".join("---" for _ in columns) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(_cell(c) for c in row) + " |")
    return ("\n".join(lines) + "\n").encode("utf-8")


def _xlsx_bytes(columns: Sequence[str], rows: Sequence[Sequence[str]],
                wide: Sequence[str] = ()) -> bytes:
    import xlsxwriter

    out = io.BytesIO()
    workbook = xlsxwriter.Workbook(out, {"in_memory": True})
    worksheet = workbook.add_worksheet("Leads")

    header_fmt = workbook.add_format({
        "bold": True, "bg_color": "#1F2937", "font_color": "#FFFFFF",
        "border": 1, "align": "left",
    })
    cell_fmt = workbook.add_format({"border": 1})

    worksheet.write_row(0, 0, list(columns), header_fmt)
    for r, row in enumerate(rows, start=1):
        worksheet.write_row(r, 0, list(row), cell_fmt)

    # Freeze the header and autofilter the whole table.
    worksheet.freeze_panes(1, 0)
    worksheet.autofilter(0, 0, max(len(rows), 1), len(columns) - 1)

    wide_set = set(wide)
    for i, col in enumerate(columns):
        worksheet.set_column(i, i, 28 if col in wide_set else 16)

    workbook.close()
    return out.getvalue()


def _json_bytes(records: Sequence[Dict]) -> bytes:
    return json.dumps(list(records), indent=2, default=str).encode("utf-8")


def to_csv(leads: Sequence[Dict]) -> bytes:
    return _csv_bytes(_COLUMNS, _rows(leads))


def to_xlsx(leads: Sequence[Dict]) -> bytes:
    # Column widths: fixed generous widths for long fields, modest for the rest.
    wide = {"company", "company_domain", "website", "address", "email",
            "phone_e164", "email_status", "nearest_intent_kind"}
    return _xlsx_bytes(_COLUMNS, _rows(leads), wide)


def to_markdown(leads: Sequence[Dict]) -> bytes:
    return _markdown_bytes(_COLUMNS, _rows(leads))


def to_json(leads: Sequence[Dict]) -> bytes:
    return _json_bytes(leads)


# ── Intent events ───────────────────────────────────────────────────────────────
# Storm reports and permits are a different shape from a business lead — the permit's
# work description and the event date are the payload, and the contact columns are
# meaningless — so they get their own column set rather than being squeezed into the
# lead columns and losing the detail that makes the event useful.
_EVENT_COLUMNS: List[str] = [
    "event_date",
    "kind",
    "intent_score",
    "severity",
    "severity_unit",
    "address",
    "city",
    "state",
    "zip",
    "county",
    "place",
    "value",
    "detail",
    "source",
    "event_id",
    "url",
]

_EVENT_WIDE = {"address", "detail", "place", "url", "county"}


def _event_rows(events: Sequence[Dict]) -> List[List[str]]:
    return [[_cell(ev.get(col)) for col in _EVENT_COLUMNS] for ev in events]


def export_events(events: Sequence[Dict], fmt: str = "csv") -> bytes:
    """Serialize intent events. Same format set as export_leads; raises on unknown."""
    key = (fmt or "csv").lower()
    rows = _event_rows(events)
    if key == "csv":
        return _csv_bytes(_EVENT_COLUMNS, rows)
    if key == "xlsx":
        return _xlsx_bytes(_EVENT_COLUMNS, rows, _EVENT_WIDE)
    if key in ("md", "markdown"):
        return _markdown_bytes(_EVENT_COLUMNS, rows)
    if key == "json":
        return _json_bytes(events)
    raise ValueError(f"unknown deliverable format: {fmt!r}")


_FORMATS = {
    "csv": to_csv,
    "xlsx": to_xlsx,
    "md": to_markdown,
    "markdown": to_markdown,
    "json": to_json,
}

_MIME = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "md": "text/markdown",
    "json": "application/json",
}


def export_leads(leads: Sequence[Dict], fmt: str = "csv") -> bytes:
    """Serialize a list of lead dicts to a deliverable. Raises ValueError on an
    unknown format (never silently returns an empty file)."""
    producer = _FORMATS.get((fmt or "csv").lower())
    if producer is None:
        raise ValueError(f"unknown deliverable format: {fmt!r}")
    return producer(list(leads))


def mime_for(fmt: str) -> str:
    return _MIME.get((fmt or "csv").lower(), "application/octet-stream")
