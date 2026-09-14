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
import re
from typing import Dict, List, Sequence

# Order matters: it is the column order of every export.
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
]

_CSV_INJECTION_RE = re.compile(r'^\s*[=+\-@\uFF1D]')


def _cell(value) -> str:
    if value is None:
        return ""
    text = str(value).strip()
    if _CSV_INJECTION_RE.match(text):
        text = "'" + text
    return text


def _rows(leads: Sequence[Dict]) -> List[List[str]]:
    """Normalize every lead to one ordered column set."""
    return [[_cell(lead.get(col)) for col in _COLUMNS] for lead in leads]


def to_csv(leads: Sequence[Dict]) -> bytes:
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(_COLUMNS)
    writer.writerows(_rows(leads))
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def to_xlsx(leads: Sequence[Dict]) -> bytes:
    import xlsxwriter

    out = io.BytesIO()
    workbook = xlsxwriter.Workbook(out, {"in_memory": True})
    worksheet = workbook.add_worksheet("Leads")

    header_fmt = workbook.add_format({
        "bold": True, "bg_color": "#1F2937", "font_color": "#FFFFFF",
        "border": 1, "align": "left",
    })
    cell_fmt = workbook.add_format({"border": 1})

    worksheet.write_row(0, 0, _COLUMNS, header_fmt)
    for r, row in enumerate(_rows(leads), start=1):
        worksheet.write_row(r, 0, row, cell_fmt)

    # Freeze the header and autofilter the whole table.
    worksheet.freeze_panes(1, 0)
    worksheet.autofilter(0, 0, max(len(leads), 1), len(_COLUMNS) - 1)

    # Column widths: fixed generous widths for long fields, modest for the rest.
    wide = {"company", "company_domain", "website", "address", "email"}
    for i, col in enumerate(_COLUMNS):
        worksheet.set_column(i, i, 28 if col in wide else 16)

    workbook.close()
    return out.getvalue()


def to_markdown(leads: Sequence[Dict]) -> bytes:
    rows = _rows(leads)
    lines = ["| " + " | ".join(_COLUMNS) + " |",
             "| " + " | ".join("---" for _ in _COLUMNS) + " |"]
    for row in rows:
        lines.append("| " + " | ".join(_cell(c) for c in row) + " |")
    return ("\n".join(lines) + "\n").encode("utf-8")


_FORMATS = {
    "csv": to_csv,
    "xlsx": to_xlsx,
    "md": to_markdown,
    "markdown": to_markdown,
}

_MIME = {
    "csv": "text/csv",
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "md": "text/markdown",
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
