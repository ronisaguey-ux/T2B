"""Overture Maps lead acquisition — free, keyless, worldwide business places.

The keystone of the whole engine (research g1/g4/g6, 2026-09-14). Overture
publishes a global places dataset as Parquet on S3 (CDLA-Permissive-2.0), so a
single duckdb query with httpfs returns real businesses — name, phone, website,
address, category — for an industry and a bounding box, with zero API key and
zero per-call cost. Measured on this box: 329 plumbing places in the Austin bbox
where OpenStreetMap's Overpass API returned 17.

Query shape (verified live against release 2026-08-19.0):

    read_parquet('s3://overturemaps-us-west-2/release/<date>/theme=places/type=place/*',
                 hive_partitioning=1)
    WHERE bbox.xmin > ... AND bbox.xmax < ... AND bbox.ymin > ... AND bbox.ymax < ...
      AND categories.primary ILIKE '%plumb%'

The schema's contact fields are arrays (a place can list several phones or
websites); we take the first of each. `names.primary` is the display name.
"""

from __future__ import annotations

import logging
import re
from typing import Dict, List, Optional, Sequence, Tuple

logger = logging.getLogger(__name__)

DEFAULT_RELEASE = "2026-08-19.0"
OVERTURE_PREFIX = "s3://overturemaps-us-west-2/release"

# Bounding box as (west, south, east, north) — lon/lat, in that order.
BBox = Tuple[float, float, float, float]


def domain_from_url(url: str) -> str:
    """Registered domain of a website URL, lowercased, via the Public Suffix List.

    'https://sub.example.co.uk/path' -> 'example.co.uk'
    'http://www.yelp.com/biz/americ' -> 'yelp.com'
    Returns '' when the input is not a plausible URL.
    """
    url = (url or "").strip()
    if not url or " " in url or "." not in url:
        return ""
    try:
        import tldextract
    except ImportError:
        m = re.match(r"^(?:[a-z][a-z0-9+.-]*://)?(?:www\d?\.)?([^/?#:]+)", url, re.I)
        if not m:
            return ""
        host = m.group(1).lower()
        return "" if re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", host) else host

    try:
        ext = tldextract.extract(url)
    except Exception:
        return ""
    if not ext.domain or not ext.suffix:
        return ""
    return f"{ext.domain}.{ext.suffix}".lower()


def normalize_phone(phone: str) -> str:
    """Strip to a comparable digit string, keeping a leading + when present.

    '(512) 265-1428' -> '5122651428'; '+15125663166' stays; '5122887590'
    stays. Used as the dedupe key and the stored value.
    """
    p = re.sub(r"[^\d+]", "", phone or "")
    if p.startswith("+"):
        return "+" + p.lstrip("+")
    return p


def _parse_record(row: tuple, columns: List[str]) -> Optional[Dict]:
    """Map one Overture duckdb row to a T2B lead dict.

    The SELECT projects `phones[1]`, `websites[1]` and `addresses[1].freeform`,
    so phone/website/address arrive as scalar strings (or None), not arrays.

    Returns None for rows with no usable identity (no name and no phone), so the
    caller drops them rather than shipping an empty lead.
    """
    rec = dict(zip(columns, row))
    name = (rec.get("name") or "").strip()
    phone = normalize_phone(rec.get("phone") or "")
    website = (rec.get("website") or "").strip()
    domain = domain_from_url(website)
    address = (rec.get("address") or "").strip()
    category = (rec.get("category") or "").strip()

    if not name and not phone:
        return None

    # bbox.* comes back as duckdb numerics; keep them as floats so the intent join can
    # measure a real distance. A place with no usable coordinate keeps the lead but
    # cannot take part in a spatial match.
    def _f(v):
        try:
            return float(v)
        except (TypeError, ValueError):
            return None

    return {
        "company": name or "Unknown",
        "company_domain": domain,
        "phone_number": phone,
        "email": "",
        "website": website,
        "address": address,
        "city": (rec.get("city") or "").strip(),
        "state": (rec.get("state") or "").strip(),
        "zip": (rec.get("zip") or "").strip(),
        "category": category,
        "lat": _f(rec.get("lat")),
        "lon": _f(rec.get("lon")),
        "source": "overture",
        "source_id": rec.get("source_id") or "",
    }


_SELECT = """
SELECT
  names.primary AS name,
  phones[1] AS phone,
  websites[1] AS website,
  addresses[1].freeform AS address,
  addresses[1].locality AS city,
  addresses[1].region AS state,
  addresses[1].postcode AS zip,
  categories.primary AS category,
  bbox.xmin AS lon,
  bbox.ymin AS lat,
  id AS source_id
"""


# Words that carry no category signal. Overture stores a place's category as a short
# label ('roofing', 'plumber'), so a user asking for "roofing contractor" must not be
# matched literally against the whole phrase — measured: ILIKE '%roofing contractor%'
# returns 0 in a Miami bbox where '%roofing%' returns 116.
_CATEGORY_FILLER = {
    "contractor", "contractors", "company", "companies", "service", "services",
    "inc", "llc", "co", "corp", "business", "businesses", "shop", "store",
    "specialist", "specialists", "expert", "experts", "professional", "professionals",
    "local", "best", "near", "me", "and", "the", "of", "for",
}


def _category_patterns(category_terms: Sequence[str]) -> List[str]:
    """Turn user-facing terms into patterns that match Overture's short category labels.

    'roofing contractor' -> ['roofing']   (the meaningful token, filler dropped)
    'plumber'            -> ['plumber']
    A term that is ALL filler is kept as-is rather than dropped, so an unusual but
    deliberate query still runs instead of silently matching everything.
    """
    patterns: List[str] = []
    for term in category_terms or []:
        words = [w for w in re.split(r"\s+", str(term).strip().lower()) if w]
        significant = [w for w in words if w not in _CATEGORY_FILLER]
        # Single word is specific already; for a phrase, keep the meaningful tokens.
        chosen = significant or words
        if not chosen:
            continue
        # A multi-word significant phrase (e.g. "water damage") keeps its words joined
        # so the pattern stays specific; a single significant word is used alone.
        pattern = " ".join(chosen) if len(chosen) > 1 else chosen[0]
        if pattern and pattern not in patterns:
            patterns.append(pattern)
    return patterns


def _build_query(category_terms: Sequence[str], bbox: BBox, limit: int) -> str:
    west, south, east, north = bbox
    patterns = _category_patterns(category_terms)
    if not patterns:
        raise ValueError("category_terms must name at least one industry term")
    cats = " OR ".join(f"categories.primary ILIKE '%{c}%'" for c in patterns)
    return f"""{_SELECT}
FROM read_parquet(
  '{OVERTURE_PREFIX}/{DEFAULT_RELEASE}/theme=places/type=place/*',
  hive_partitioning=1)
WHERE bbox.xmin > {west} AND bbox.xmax < {east}
  AND bbox.ymin > {south} AND bbox.ymax < {north}
  AND ({cats})
LIMIT {int(limit)}
"""


def source_leads_from_overture(
    category_terms: Sequence[str],
    bbox: BBox,
    limit: int = 200,
) -> List[Dict]:
    """Acquire business leads for an industry inside a bounding box.

    Runs one duckdb query against the public Overture S3 dataset. No key, no
    quota, no rate limit. Returns normalized lead dicts (see _parse_record).

    Raises RuntimeError when duckdb is not importable or the query fails, so a
    caller can fall back to another source instead of silently returning [].
    """
    try:
        import duckdb
    except ImportError as exc:
        raise RuntimeError("duckdb is required for Overture sourcing") from exc

    terms = [t for t in (category_terms or []) if t and t.strip()]
    if not terms:
        raise ValueError("category_terms must name at least one industry term")

    con = duckdb.connect()
    try:
        # ★ ADMISSION CONTROL. This is the heaviest thing t2b does — a streaming Parquet scan
        # over S3 holding roughly a gigabyte of RSS — and it is pure discovery, so nothing
        # breaks if it waits. It therefore sits at the BOTTOM of the priority registry (150)
        # and is admitted only when the machine has room and no conversation is waiting.
        # Without this it competed with inbound texts for RAM on a box whose whole purpose is
        # answering those texts.
        from resource_guard import budgeted as _budgeted
        with _budgeted("overture_query"):
            con.execute("INSTALL httpfs; LOAD httpfs;")
            con.execute("INSTALL spatial; LOAD spatial;")
            rows = con.execute(_build_query(terms, bbox, limit)).fetchall()
            columns = [d[0] for d in con.description]
    except Exception as exc:
        raise RuntimeError(f"Overture query failed: {exc}") from exc
    finally:
        con.close()

    leads: List[Dict] = []
    for row in rows:
        lead = _parse_record(row, columns)
        if lead:
            leads.append(lead)
    logger.info("Overture: %d leads for %s in bbox %s", len(leads), terms, bbox)
    return leads


def deduplicate(leads: List[Dict]) -> List[Dict]:
    """Drop duplicate businesses keyed on phone (preferred) then domain."""
    by_phone: Dict[str, Dict] = {}
    by_domain: Dict[str, Dict] = {}
    seen_ids = set()
    out: List[Dict] = []
    for lead in leads:
        phone = lead.get("phone_number") or ""
        domain = lead.get("company_domain") or ""
        if phone and phone in by_phone:
            continue
        if domain and domain in by_domain:
            continue
        if phone:
            by_phone[phone] = lead
        if domain:
            by_domain[domain] = lead
        out.append(lead)
    return out
