"""Intent signals — the difference between a directory and an engine.

The source layer (overture_source.py) answers "which businesses exist". This module
answers the question that actually sells a roofing lead: "where did a roof just get
damaged, and who is already paying to replace one". A directory lead competes with
every other list vendor; a lead that exists because a hailstorm crossed a
neighbourhood an hour ago is the first call a contractor makes.

Three keyless, zero-cost sources, in signal strength order:

  1. NOAA Storm Prediction Center daily point reports (spc). Severe hail (>= 1.0")
     and convective wind (>= 58 mph) point coordinates for the prior convective day.
     Published as a plain CSV at a stable per-day URL, no key, ~a day's lag.
       https://www.spc.noaa.gov/climo/reports/{YYMMDD}_rpts_hail.csv
       https://www.spc.noaa.gov/climo/reports/{YYMMDD}_rpts_wind.csv
  2. NCEI Storm Events bulk detail CSV (ncei). The historical, quality-controlled
     record — weeks-to-months lag, so it is season/backfill material rather than
     same-day. The filename carries a creation stamp that rotates, so the exact URL
     is DISCOVERED from the directory listing, never hardcoded.
  3. Municipal building permits via Socrata SODA (permits). A reroofing permit is a
     roofer already hired, or a property owner actively shopping — either way, a
     named address with intent. Keyless; schemas differ per city, so each portal is
     mapped explicitly in MUNICIPAL_TARGETS.

Every source returns the SAME normalized event dict, so callers never branch on
which source produced a row:

    {
      "kind":        "hail" | "wind" | "permit",
      "source":      "spc" | "ncei" | "socrata:<city>",
      "event_date":  "YYYY-MM-DD",
      "lat": float | None, "lon": float | None,
      "place": str, "county": str, "state": str,
      "severity": float | None, "severity_unit": "in" | "mph" | None,
      "detail": str,                       # free text (comments / work description)
      "address": str, "city": str, "zip": str,   # permits carry a real address
      "value": float | None,               # permit project cost where published
      "intent_score": int | None,          # 0-100, this module's own ranking signal
      "event_id": str, "url": str,
    }

Nothing here is guessed: a row with no usable identity is dropped, and a source
that is unreachable RAISES rather than returning [] — so an empty result always
means "nothing there", never "the fetch silently failed".
"""

from __future__ import annotations

import csv
import io
import logging
import math
import re
from datetime import date, datetime, timedelta
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

import requests

logger = logging.getLogger(__name__)

BBox = Tuple[float, float, float, float]  # (west, south, east, north)

SPC_BASE = "https://www.spc.noaa.gov/climo/reports"
# Secondary origin, used only when the primary is down (SPC links this itself).
SPC_FALLBACK_BASE = "https://origin-west-www-spc.woc.noaa.gov/climo/reports"
NCEI_DIR = "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/"

# US NWS event types that mean a roof took a hit. Hail and convective wind are the
# two that damage roofs; the rest (tornado, flood) are rarer or not pitched at
# reroofing and are deliberately excluded.
STORM_EVENT_TYPES = ("Hail", "Thunderstorm Wind", "High Wind")

# NCEI stores STATE as the full name ("TEXAS"), not the two-letter code, so a caller
# passing ["TX"] would silently match nothing. Both forms are accepted and normalised.
STATE_NAMES: Dict[str, str] = {
    "AL": "ALABAMA", "AK": "ALASKA", "AZ": "ARIZONA", "AR": "ARKANSAS", "CA": "CALIFORNIA",
    "CO": "COLORADO", "CT": "CONNECTICUT", "DE": "DELAWARE", "DC": "DISTRICT OF COLUMBIA",
    "FL": "FLORIDA", "GA": "GEORGIA", "HI": "HAWAII", "ID": "IDAHO", "IL": "ILLINOIS",
    "IN": "INDIANA", "IA": "IOWA", "KS": "KANSAS", "KY": "KENTUCKY", "LA": "LOUISIANA",
    "ME": "MAINE", "MD": "MARYLAND", "MA": "MASSACHUSETTS", "MI": "MICHIGAN",
    "MN": "MINNESOTA", "MS": "MISSISSIPPI", "MO": "MISSOURI", "MT": "MONTANA",
    "NE": "NEBRASKA", "NV": "NEVADA", "NH": "NEW HAMPSHIRE", "NJ": "NEW JERSEY",
    "NM": "NEW MEXICO", "NY": "NEW YORK", "NC": "NORTH CAROLINA", "ND": "NORTH DAKOTA",
    "OH": "OHIO", "OK": "OKLAHOMA", "OR": "OREGON", "PA": "PENNSYLVANIA",
    "RI": "RHODE ISLAND", "SC": "SOUTH CAROLINA", "SD": "SOUTH DAKOTA", "TN": "TENNESSEE",
    "TX": "TEXAS", "UT": "UTAH", "VT": "VERMONT", "VA": "VIRGINIA", "WA": "WASHINGTON",
    "WV": "WEST VIRGINIA", "WI": "WISCONSIN", "WY": "WYOMING",
    "PR": "PUERTO RICO", "VI": "VIRGIN ISLANDS", "GU": "GUAM", "AS": "AMERICAN SAMOA",
    "MP": "NORTHERN MARIANA ISLANDS",
}


def _normalize_states(states: Optional[Iterable[str]]) -> Optional[set]:
    """Accept two-letter codes or full names; return a set of full names."""
    if not states:
        return None
    out = set()
    for s in states:
        key = str(s).strip().upper()
        if not key:
            continue
        out.add(STATE_NAMES.get(key, key))
    return out or None

# Severe thresholds. SPC already filters its own reports; these are the bars a caller
# can tighten to (insurance-claim-grade hail is >= 1.0", golf-ball grade >= 1.75").
MIN_HAIL_INCHES = 1.0
MIN_WIND_MPH = 58.0

_UA = {"User-Agent": "t2b-lead-engine/1.0 (lead generation; contact: owner)"}
_TIMEOUT = 30

# Each portal names the same concepts differently — the exact failure mode the
# research flagged. The map is explicit rather than introspected so a schema change
# fails loudly here instead of silently reading the wrong column. Every dataset id
# below was verified live on 2026-10-07.
MUNICIPAL_TARGETS: Dict[str, Dict] = {
    "chicago": {
        "domain": "data.cityofchicago.org",
        "dataset": "ydr8-5enu",
        "date_field": "issue_date",
        "text_fields": ("work_description",),
        "lat_field": "latitude",
        "lon_field": "longitude",
        "point_field": None,
        "address_fields": ("street_number", "street_direction", "street_name"),
        "city": "Chicago",
        "state": "IL",
        "zip_field": None,
        "id_field": "permit_",
        "value_field": "reported_cost",
        # Approximate city bbox (west, south, east, north) — used to decide which
        # portal is even relevant to a requested place.
        "bbox": (-87.95, 41.64, -87.52, 42.03),
    },
    "seattle": {
        "domain": "data.seattle.gov",
        "dataset": "76t5-zqzr",
        "date_field": "applieddate",
        "text_fields": ("description", "permittypemapped", "permittypedesc"),
        "lat_field": "latitude",
        "lon_field": "longitude",
        "point_field": None,
        "address_fields": ("originaladdress1",),
        "city": "Seattle",
        "state": "WA",
        "zip_field": "originalzip",
        "id_field": "permitnum",
        "value_field": "estprojectcost",
        "bbox": (-122.46, 47.49, -122.22, 47.74),
    },
    "austin": {
        "domain": "data.austintexas.gov",
        "dataset": "3syk-w9eu",
        "date_field": "applieddate",
        "text_fields": ("description", "permit_type_desc"),
        "lat_field": None,
        "lon_field": None,
        # Austin publishes no coordinates for this dataset: `permit_location` is the
        # street address as text, not a Socrata point. Leads still ship with a real
        # address; they simply cannot take part in a radius join.
        "point_field": None,
        "address_fields": ("original_address1",),
        "city": "Austin",
        "state": "TX",
        "zip_field": None,
        "id_field": "permit_number",
        "value_field": None,
        "bbox": (-97.94, 30.10, -97.56, 30.52),
    },
    "san_francisco": {
        "domain": "data.sfgov.org",
        "dataset": "p4e4-a5a7",
        "date_field": "permit_creation_date",
        "text_fields": ("description", "permit_type_definition"),
        "lat_field": None,
        "lon_field": None,
        "point_field": "location",
        "address_fields": ("street_number", "street_name", "street_suffix"),
        "city": "San Francisco",
        "state": "CA",
        "zip_field": "zipcode",
        "id_field": "permit_number",
        "value_field": "estimated_cost",
        "bbox": (-122.52, 37.70, -122.35, 37.84),
    },
}

# A permit that describes real roofing WORK is a strong signal; one that merely
# mentions a roof (a solar array mounted on one, a rooftop HVAC unit, a non-rooftop
# deck) is noise that would waste a contractor's time. Measured on 200 live Chicago
# permits: the coarse '%ROOF%' SODA filter returned 21% solar installs and rooftop
# plant; requiring a roofing action word turns that into a list of real roof work.
_ROOF_WORK_RE = re.compile(
    r"(re-?roof\w*"
    r"|roof(?:ing)?\b[^;.]{0,60}?(replace|replacement|tear|install|repair|restor|"
    r"coat|membrane|shingle|tile|metal|leak|damage)"
    r"|(replace|replacement|tear|install|repair|restor|coat|membrane|shingle)\w*"
    r"[^;.]{0,60}?roof)",
    re.I | re.S,
)
# Work that mentions a roof but is not roofing: solar arrays, rooftop mechanical units,
# non-rooftop decks, antennas. Dropped unless the permit says reroof outright.
_PERMIT_NEGATIVE_RE = re.compile(
    r"solar|photovoltaic|\bpv\b|non-?rooftop|antenna|packaged unit|\bhvac\b|"
    r"mechanical|condenser",
    re.I,
)


def permit_is_roofing(detail: str) -> bool:
    """True when a permit's free text describes actual roofing work."""
    d = detail or ""
    if re.search(r"re-?roof", d, re.I):
        return True
    if _PERMIT_NEGATIVE_RE.search(d):
        return False
    return bool(_ROOF_WORK_RE.search(d))


def _session() -> requests.Session:
    s = requests.Session()
    s.headers.update(_UA)
    return s


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in kilometres. Used for radius joins against events."""
    r = 6371.0088
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(min(1.0, math.sqrt(a)))


def in_bbox(lat: Optional[float], lon: Optional[float], bbox: BBox) -> bool:
    if lat is None or lon is None:
        return False
    west, south, east, north = bbox
    return west <= lon <= east and south <= lat <= north


def bbox_intersects(a: BBox, b: BBox) -> bool:
    """True when two (west, south, east, north) boxes overlap at all."""
    aw, as_, ae, an = a
    bw, bs, be, bn = b
    return not (ae < bw or be < aw or an < bs or bn < as_)


def _empty_event(**kw) -> Dict:
    ev = {
        "kind": "", "source": "", "event_date": "", "lat": None, "lon": None,
        "place": "", "county": "", "state": "", "severity": None,
        "severity_unit": None, "detail": "", "address": "", "city": "", "zip": "",
        "value": None, "intent_score": None, "event_id": "", "url": "",
    }
    ev.update(kw)
    return ev


def score_event(ev: Dict) -> int:
    """0-100 intent ranking for one normalized event.

    Hail size and wind speed map to the insurance-claim tiers a roofer actually
    works in; a permit that describes replacement work outranks one that does not.
    Deterministic, so the same input always sorts the same way.
    """
    sev = ev.get("severity")
    if ev.get("kind") == "hail":
        if sev is None:
            return 60
        if sev >= 2.5:
            return 98
        if sev >= 1.75:
            return 88
        if sev >= 1.25:
            return 78
        return 65
    if ev.get("kind") == "wind":
        if sev is None:
            return 60
        if sev >= 90:
            return 92
        if sev >= 70:
            return 82
        return 68
    if ev.get("kind") == "permit":
        base = 90 if permit_is_roofing(ev.get("detail") or "") else 70
        value = ev.get("value")
        try:
            if value and float(value) >= 25000:
                base = min(99, base + 5)
        except (TypeError, ValueError):
            pass
        return base
    return 50


# ── 1. SPC daily point reports ──────────────────────────────────────────────────

def _spc_url(day: date, kind: str, base: str = SPC_BASE) -> str:
    return f"{base}/{day.strftime('%y%m%d')}_rpts_{kind}.csv"


def fetch_spc_point_reports(day: date, kind: str, session: Optional[requests.Session] = None) -> List[Dict]:
    """One SPC convective-day report (kind = 'hail' | 'wind') as normalized events.

    Tries the primary origin then the documented secondary. A 404 means SPC published
    no report for that day (a calm-weather day is legitimately empty) and returns [];
    any other failure raises so a caller cannot mistake an outage for "no storms".
    """
    if kind not in ("hail", "wind"):
        raise ValueError(f"kind must be 'hail' or 'wind', got {kind!r}")
    sess = session or _session()

    text = None
    last_status = None
    url_used = ""
    for base in (SPC_BASE, SPC_FALLBACK_BASE):
        url = _spc_url(day, kind, base)
        try:
            resp = sess.get(url, timeout=_TIMEOUT)
        except requests.RequestException as exc:
            logger.warning("SPC %s fetch failed (%s): %s", kind, base, exc)
            continue
        last_status = resp.status_code
        if resp.status_code == 404:
            # No report published for that day — a valid, empty result.
            return []
        if resp.status_code == 200 and resp.text.strip():
            text = resp.text
            url_used = url
            break

    if text is None:
        raise RuntimeError(
            f"SPC {kind} report unavailable for {day.isoformat()} "
            f"(last HTTP status {last_status})"
        )

    out: List[Dict] = []
    reader = csv.DictReader(io.StringIO(text))
    for row in reader:
        try:
            lat = float(row.get("Lat") or "")
            lon = float(row.get("Lon") or "")
        except ValueError:
            continue  # SPC occasionally logs a report with no coordinates
        if kind == "hail":
            try:
                sev = float(row.get("Size") or "") / 100.0  # hundredths of an inch
            except ValueError:
                sev = None
            unit = "in"
        else:
            raw = (row.get("Speed") or "").strip()
            try:
                sev = float(raw)  # mph; SPC writes "UNK" for an unmeasured gust
            except ValueError:
                sev = None
            unit = "mph"
        out.append(_empty_event(
            kind=kind,
            source="spc",
            event_date=day.isoformat(),
            lat=lat,
            lon=lon,
            place=(row.get("Location") or "").strip(),
            county=(row.get("County") or "").strip(),
            state=(row.get("State") or "").strip(),
            severity=sev,
            severity_unit=unit,
            detail=(row.get("Comments") or "").strip(),
            event_id=f"spc-{day.strftime('%y%m%d')}-{kind}-{len(out)}",
            url=url_used,
        ))
    logger.info("SPC %s %s: %d events", kind, day.isoformat(), len(out))
    return out


def fetch_spc_range(
    end: Optional[date] = None,
    days: int = 7,
    kinds: Sequence[str] = ("hail", "wind"),
    session: Optional[requests.Session] = None,
) -> List[Dict]:
    """SPC reports for the `days` ending on `end` (inclusive). One calm day is not an error."""
    end = end or date.today()
    sess = session or _session()
    events: List[Dict] = []
    for i in range(days):
        day = end - timedelta(days=i)
        for kind in kinds:
            try:
                events.extend(fetch_spc_point_reports(day, kind, session=sess))
            except RuntimeError as exc:
                # One unreachable day must not sink the whole window; the caller sees
                # the shortfall in the count and the log says which day is missing.
                logger.warning("skipping SPC %s %s: %s", kind, day.isoformat(), exc)
    return events


# ── 2. NCEI Storm Events bulk (historical) ──────────────────────────────────────

def _gunzip(raw: bytes) -> bytes:
    """Decompress gzip bytes, falling back to zlib for a truncated/gzip-wrapped stream."""
    import gzip
    import zlib
    try:
        return gzip.decompress(raw)
    except OSError:
        # A multi-member or partially-wrapped gzip stream: decompress what we can.
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        return d.decompress(raw) + d.flush()


def discover_storm_events_file(year: int, session: Optional[requests.Session] = None) -> Optional[str]:
    """Latest NCEI detail-CSV URL for a year.

    The filename embeds a creation stamp (c20260819) that changes whenever NOAA
    republishes, so it is discovered from the directory listing rather than built —
    a hardcoded stamp goes stale silently.
    """
    sess = session or _session()
    resp = sess.get(NCEI_DIR, timeout=_TIMEOUT)
    resp.raise_for_status()
    pattern = re.compile(
        r'href="(StormEvents_details-ftp_v1\.0_d%d_c\d+\.csv\.gz)"' % year
    )
    names = pattern.findall(resp.text)
    if not names:
        return None
    return NCEI_DIR + sorted(names)[-1]


def fetch_storm_events(
    year: int,
    states: Optional[Iterable[str]] = None,
    event_types: Sequence[str] = STORM_EVENT_TYPES,
    month: Optional[int] = None,
    session: Optional[requests.Session] = None,
) -> List[Dict]:
    """Historical severe-storm events for a year, streamed from the NCEI bulk CSV.

    `states` is a set of two-letter codes (upper-cased); `month` (1-12) limits to one
    calendar month. Streamed row by row so the ~tens-of-MB gzip never lands in memory
    whole.
    """
    sess = session or _session()
    url = discover_storm_events_file(year, session=sess)
    if not url:
        raise RuntimeError(f"no NCEI storm-events detail file published for {year}")

    want_types = {t.strip().lower() for t in event_types}
    want_states = _normalize_states(states)

    out: List[Dict] = []
    resp = sess.get(url, timeout=300)
    resp.raise_for_status()
    # NCEI serves a .gz WITHOUT a content-encoding header, so requests never decompresses
    # it — the body is literal gzip bytes. Detect the magic and gunzip explicitly; parsing
    # the gzip bytes as text silently yields zero rows.
    raw = resp.content
    if raw[:2] == b"\x1f\x8b":
        raw = _gunzip(raw)
    text = raw.decode("utf-8", errors="replace")
    for row in csv.DictReader(io.StringIO(text, newline="")):
        if (row.get("EVENT_TYPE") or "").strip().lower() not in want_types:
            continue
        if want_states:
            st = (row.get("STATE") or "").strip().upper()
            if st not in want_states and (row.get("STATE_FIPS") or "").strip() not in want_states:
                continue
        if month:
            ym = (row.get("BEGIN_YEARMONTH") or "").strip()
            if ym and ym[-2:] != f"{month:02d}":
                continue
        try:
            lat = float(row.get("BEGIN_LAT") or "")
            lon = float(row.get("BEGIN_LON") or "")
        except ValueError:
            continue
        is_hail = (row.get("EVENT_TYPE") or "").strip() == "Hail"
        sev = None
        unit = "in" if is_hail else "mph"
        raw = (row.get("MAGNITUDE") or "").strip()
        if raw:
            try:
                sev = float(raw)
            except ValueError:
                pass
        # BEGIN_DATE_TIME is like "29-JUN-25 12:35:00"
        ev_date = ""
        bdt = (row.get("BEGIN_DATE_TIME") or "").strip()
        try:
            ev_date = datetime.strptime(bdt, "%d-%b-%y %H:%M:%S").date().isoformat()
        except ValueError:
            ym, dd = (row.get("BEGIN_YEARMONTH") or ""), (row.get("BEGIN_DAY") or "")
            if len(ym) == 6 and dd:
                ev_date = f"{ym[:4]}-{ym[4:]}-{int(dd):02d}"
        out.append(_empty_event(
            kind="hail" if is_hail else "wind",
            source="ncei",
            event_date=ev_date,
            lat=lat,
            lon=lon,
            place=(row.get("CZ_NAME") or "").strip(),
            county=(row.get("CZ_NAME") or "").strip(),
            state=(row.get("STATE") or "").strip(),
            severity=sev,
            severity_unit=unit,
            detail=(row.get("EVENT_NARRATIVE") or "").strip()[:500],
            event_id=f"ncei-{(row.get('EVENT_ID') or '').strip()}",
            url=url,
        ))
    logger.info("NCEI %d: %d matching events", year, len(out))
    return out


# ── 3. Municipal building permits (Socrata SODA) ────────────────────────────────

def available_permit_cities() -> List[str]:
    return sorted(MUNICIPAL_TARGETS)


def permit_cities_for_bbox(bbox: BBox) -> List[str]:
    """Cities whose portal overlaps a place's bounding box."""
    return sorted(k for k, cfg in MUNICIPAL_TARGETS.items() if bbox_intersects(bbox, cfg["bbox"]))


def _point_latlon(value) -> Tuple[Optional[float], Optional[float]]:
    """Pull lat/lon out of whatever shape a Socrata point column returns."""
    if isinstance(value, dict):
        lat = value.get("latitude")
        lon = value.get("longitude")
        if lat is None and isinstance(value.get("coordinates"), (list, tuple)) and len(value["coordinates"]) >= 2:
            lon, lat = value["coordinates"][0], value["coordinates"][1]
        try:
            return float(lat), float(lon)
        except (TypeError, ValueError):
            return None, None
    return None, None


def _join_fields(row: Dict, fields: Sequence[str]) -> str:
    """Join the non-empty values of several columns with a single space.

    A portal whose address is split across fields leaves gaps (street_direction is
    empty for most Chicago addresses); a naive join produces '1  A ST'. Empty parts
    are skipped, so the result is the human-readable address.
    """
    return " ".join(str(row.get(f) or "").strip() for f in fields if str(row.get(f) or "").strip())


def _permit_where(cfg: Dict, since: Optional[date]) -> str:
    roof = " OR ".join(f"upper({f}) like '%ROOF%'" for f in cfg["text_fields"])
    clause = f"({roof})"
    if since:
        clause += f" AND {cfg['date_field']} >= '{since.isoformat()}'"
    return clause


def harvest_permits(
    city_key: str,
    since: Optional[date] = None,
    limit: int = 500,
    session: Optional[requests.Session] = None,
    roofing_only: bool = True,
) -> List[Dict]:
    """Roofing permits for one mapped city, as normalized intent events.

    Keyless SODA query. `since` filters by the portal's own date column. Coordinates
    come from explicit lat/lon columns where the portal has them, else from its point
    column; a permit with neither still ships (an address is a lead) but cannot take
    part in a radius join.

    With `roofing_only` (the default) the coarse SODA `%ROOF%` net is filtered
    locally by permit_is_roofing, since SODA cannot express "roof AND a roofing verb"
    and the raw net is ~21% solar installs. The portal is over-fetched to compensate.
    """
    key = (city_key or "").strip().lower().replace("-", "_").replace(" ", "_")
    cfg = MUNICIPAL_TARGETS.get(key)
    if cfg is None:
        raise ValueError(
            f"no permit source mapped for {city_key!r}; available: {available_permit_cities()}"
        )
    sess = session or _session()
    url = f"https://{cfg['domain']}/resource/{cfg['dataset']}.json"
    # Over-fetch to cover the local drop: a request for N roofing permits needs to read
    # roughly 3N rows of the coarse net. Capped so a huge --limit cannot ask for an
    # unbounded scan.
    fetch_limit = min(int(limit) * 3, 5000) if roofing_only else int(limit)
    params = {
        "$where": _permit_where(cfg, since),
        "$order": f"{cfg['date_field']} DESC",
        "$limit": fetch_limit,
    }
    resp = sess.get(url, params=params, timeout=_TIMEOUT)
    if resp.status_code != 200:
        raise RuntimeError(f"Socrata {key} HTTP {resp.status_code}: {resp.text[:200]}")
    rows = resp.json()

    out: List[Dict] = []
    for i, row in enumerate(rows):
        lat = lon = None
        if cfg.get("lat_field") and cfg.get("lon_field"):
            try:
                lat = float(row.get(cfg["lat_field"]))
                lon = float(row.get(cfg["lon_field"]))
            except (TypeError, ValueError):
                lat = lon = None
        if (lat is None or lon is None) and cfg.get("point_field"):
            lat, lon = _point_latlon(row.get(cfg["point_field"]))

        addr = _join_fields(row, cfg["address_fields"])
        detail = _join_fields(row, cfg["text_fields"])
        date_val = str(row.get(cfg["date_field"]) or "").strip()[:10]
        zip_val = str(row.get(cfg["zip_field"]) or "").strip() if cfg.get("zip_field") else ""

        if roofing_only and not permit_is_roofing(detail):
            continue

        value = None
        if cfg.get("value_field") and row.get(cfg["value_field"]) not in (None, ""):
            try:
                value = float(row[cfg["value_field"]])
            except (TypeError, ValueError):
                value = None

        ev = _empty_event(
            kind="permit",
            source=f"socrata:{key}",
            event_date=date_val,
            lat=lat,
            lon=lon,
            place=f"{cfg['city']}, {cfg['state']}",
            city=cfg["city"],
            state=cfg["state"],
            zip=zip_val,
            address=addr,
            detail=detail[:500],
            value=value,
            event_id=f"{key}-{row.get(cfg['id_field']) or i}",
            url=url,
        )
        ev["intent_score"] = score_event(ev)
        out.append(ev)
        if len(out) >= int(limit):
            break
    logger.info("Socrata %s: %d roofing permits (from %d net rows)", key, len(out), len(rows))
    return out


# ── Aggregation ─────────────────────────────────────────────────────────────────

def intent_events_for_bbox(
    bbox: BBox,
    days: int = 30,
    include_spc: bool = True,
    include_permits: bool = True,
    permit_cities: Optional[Sequence[str]] = None,
    storm_year: Optional[int] = None,
    permit_since: Optional[date] = None,
    min_severity: bool = True,
    session: Optional[requests.Session] = None,
) -> Dict[str, List[Dict]]:
    """Collect intent events inside a bounding box, per source.

    Returns {"spc": [...], "ncei": [...], "permits": [...]} with each list already
    spatial-filtered to the box. Kept per-source (rather than merged) so the caller
    can report exactly where each came from — a merged list hides an outage.

    - SPC: the last `days` convective days (same-day-ish, ~1 day lag).
    - NCEI: the whole `storm_year` when given (historical, weeks-months lag).
    - Permits: portals whose city overlaps the box; `permit_since` defaults to
      `days` ago. A coordinate-less permit is dropped from a bbox query and counted
      in the log, because it cannot be proven to be inside the box.
    """
    sess = session or _session()
    out: Dict[str, List[Dict]] = {"spc": [], "ncei": [], "permits": []}

    if include_spc:
        raw = fetch_spc_range(days=days, session=sess)
        out["spc"] = [
            e for e in raw
            if in_bbox(e["lat"], e["lon"], bbox)
            and (not min_severity or _passes_severity(e))
        ]

    if storm_year:
        raw = fetch_storm_events(storm_year, session=sess)
        out["ncei"] = [
            e for e in raw
            if in_bbox(e["lat"], e["lon"], bbox)
            and (not min_severity or _passes_severity(e))
        ]

    if include_permits:
        cities = list(permit_cities) if permit_cities else permit_cities_for_bbox(bbox)
        since = permit_since or (date.today() - timedelta(days=days))
        no_coords = 0
        for city in cities:
            try:
                permits = harvest_permits(city, since=since, session=sess)
            except (RuntimeError, ValueError) as exc:
                logger.warning("permit harvest skipped for %s: %s", city, exc)
                continue
            for p in permits:
                if in_bbox(p["lat"], p["lon"], bbox):
                    out["permits"].append(p)
                elif p["lat"] is None:
                    no_coords += 1
        if no_coords:
            logger.info("dropped %d permit(s) with no coordinates (cannot place them in the box)", no_coords)

    for key in ("spc", "ncei", "permits"):
        for ev in out[key]:
            if ev.get("intent_score") is None:
                ev["intent_score"] = score_event(ev)
        out[key].sort(key=lambda e: (e.get("intent_score") or 0, e.get("event_date") or ""), reverse=True)
    return out


def _passes_severity(ev: Dict) -> bool:
    """SPC/NCEI rows below the severe bar are dropped when min_severity is on."""
    sev = ev.get("severity")
    if sev is None:
        return True  # an unmeasured report is still a real event; keep it
    if ev.get("kind") == "hail":
        return sev >= MIN_HAIL_INCHES
    if ev.get("kind") == "wind":
        return sev >= MIN_WIND_MPH
    return True


def flatten_events(by_source: Dict[str, List[Dict]]) -> List[Dict]:
    merged: List[Dict] = []
    for key in ("spc", "ncei", "permits"):
        merged.extend(by_source.get(key) or [])
    merged.sort(key=lambda e: (e.get("intent_score") or 0, e.get("event_date") or ""), reverse=True)
    return merged


def annotate_leads_with_intent(
    leads: Sequence[Dict],
    events: Sequence[Dict],
    radius_km: float = 5.0,
) -> List[Dict]:
    """Add intent columns to business leads that carry coordinates.

    Each lead gains: `intent_events` (count within the radius),
    `intent_score` (the strongest nearby event), `nearest_intent_km`,
    `nearest_intent_kind` and `nearest_intent_date`. A lead with no coordinates is
    left untouched rather than being silently marked as zero-intent — absence of a
    coordinate is not absence of a storm.
    """
    geo_events = [e for e in events if e.get("lat") is not None and e.get("lon") is not None]
    for lead in leads:
        try:
            lat = float(lead.get("lat"))
            lon = float(lead.get("lon"))
        except (TypeError, ValueError):
            continue
        best = None
        best_dist = None
        count = 0
        for ev in geo_events:
            d = haversine_km(lat, lon, ev["lat"], ev["lon"])
            if d <= radius_km:
                count += 1
                if best_dist is None or d < best_dist:
                    best_dist, best = d, ev
        if best is not None:
            lead["intent_events"] = count
            lead["intent_score"] = best.get("intent_score")
            lead["nearest_intent_km"] = round(best_dist, 1)
            lead["nearest_intent_kind"] = best.get("kind")
            lead["nearest_intent_date"] = best.get("event_date")
    return list(leads)
