"""Intent signals, contact verification, and the deliverable fixes they needed.

These pin the behaviour that decides whether the engine produces a USABLE roofing
lead list rather than a directory dump:

* storm/permits parse into one event shape and rank by real severity;
* a permit that merely mentions a roof (a solar array) is not roofing work;
* a phone number that starts with '+' survives the CSV injection guard intact;
* intent is attached only to leads genuinely near an event.
"""
from __future__ import annotations

import csv
import io
import json
from datetime import date

import pytest

import contact_verify
import delivery
import intent_engine as ie


# ── fakes ───────────────────────────────────────────────────────────────────────

class _Resp:
    def __init__(self, text="", status=200, payload=None, content=None):
        self.text = text
        self.status_code = status
        self._payload = payload
        self.content = content if content is not None else text.encode("utf-8")
        self.headers = {}

    def json(self):
        return self._payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")


class _Session:
    """A requests.Session stand-in keyed on a URL substring."""

    def __init__(self, routes):
        self.routes = routes

    def get(self, url, params=None, timeout=None, **kw):
        for frag, resp in self.routes.items():
            if frag in url:
                return resp
        return _Resp("", status=404)


SPC_HAIL_CSV = """Time,Size,Location,County,State,Lat,Lon,Comments
1235,125,6 ESE Custer,Custer,SD,43.72,-103.5,quarter size hail
1800,275,2 E Austin,Travis,TX,30.27,-97.74,golf ball hail
9999,50,No Coords,Nowhere,XX,,,missing lat/lon
"""


# ── SPC parsing + scoring ───────────────────────────────────────────────────────

def test_spc_hail_parses_and_converts_hundredths_to_inches():
    ev = ie.fetch_spc_point_reports(date(2025, 6, 29), "hail",
                                    session=_Session({"hail": _Resp(SPC_HAIL_CSV)}))
    # The row with no coordinates is dropped; the other two survive.
    assert len(ev) == 2
    first = ev[0]
    assert first["kind"] == "hail" and first["source"] == "spc"
    assert first["severity"] == pytest.approx(1.25)
    assert first["severity_unit"] == "in"
    assert first["lat"] == pytest.approx(43.72)


def test_spc_missing_day_is_empty_not_an_error():
    """A 404 is a calm/unpublished day — returning [] is correct; an outage raises."""
    assert ie.fetch_spc_point_reports(date(2025, 1, 1), "hail",
                                      session=_Session({})) == []


def test_spc_server_error_raises_rather_than_looking_empty():
    """A 500 must NOT be mistaken for 'no storms'."""
    with pytest.raises(RuntimeError):
        ie.fetch_spc_point_reports(date(2025, 6, 29), "hail",
                                   session=_Session({"hail": _Resp("boom", status=500)}))


def test_hail_score_tracks_insurance_tiers():
    assert ie.score_event({"kind": "hail", "severity": 2.75}) > ie.score_event({"kind": "hail", "severity": 1.0})
    assert ie.score_event({"kind": "hail", "severity": 1.25}) == 78


def test_wind_unknown_speed_still_scores():
    assert ie.score_event({"kind": "wind", "severity": None}) == 60


# ── permit relevance: the solar-install trap ────────────────────────────────────

@pytest.mark.parametrize("text", [
    "SCOPE: ROOF REPLACEMENT. AREA: 2000 SQ. FT.",
    "Tear off and re-roof existing shingles",
    "Re-roof layover, removing gravel",
    "Roof repair after storm damage",
])
def test_real_roofing_work_is_recognised(text):
    assert ie.permit_is_roofing(text) is True


@pytest.mark.parametrize("text", [
    "INSTALL SOLAR PANELS ON ROOF OF PRINCIPAL BUILDING. ROOF TYPE: STEEP",
    "SOLAR PERMIT. INSTALLATION OF A NEW 34 KW PHOTOVOLTAIC SYSTEM",
    "LIMITED REPAIR FOR WOOD DECK (NON-ROOFTOP)",
    "REPAIR/REPLACEMENT AFFECTING 1 SYSTEMS: 2 ROOFTOP PACKAGED UNIT (CARRIER)",
])
def test_non_roofing_roof_mentions_are_rejected(text):
    assert ie.permit_is_roofing(text) is False


def test_permit_harvest_drops_solar_locally():
    rows = [
        {"permit_": "1", "issue_date": "2026-10-01", "work_description": "ROOF REPLACEMENT",
         "street_number": "1", "street_name": "A ST", "latitude": "41.8", "longitude": "-87.6"},
        {"permit_": "2", "issue_date": "2026-10-01", "work_description": "INSTALL SOLAR PANELS ON ROOF",
         "street_number": "2", "street_name": "B ST", "latitude": "41.8", "longitude": "-87.6"},
    ]
    sess = _Session({"data.cityofchicago.org": _Resp(payload=rows)})
    out = ie.harvest_permits("chicago", session=sess)
    assert len(out) == 1
    assert out[0]["kind"] == "permit" and out[0]["address"].startswith("1 A ST")
    assert out[0]["intent_score"] >= 90


def test_unknown_city_raises_with_the_available_list():
    with pytest.raises(ValueError) as e:
        ie.harvest_permits("atlantis", session=_Session({}))
    assert "chicago" in str(e.value)


# ── geometry + annotation ───────────────────────────────────────────────────────

def test_haversine_is_sane():
    # Austin to Dallas is ~290 km.
    d = ie.haversine_km(30.27, -97.74, 32.78, -96.80)
    assert 270 < d < 310


def test_bbox_helpers():
    assert ie.in_bbox(30.27, -97.74, (-98.0, 30.0, -97.5, 30.5)) is True
    assert ie.in_bbox(None, -97.74, (-98.0, 30.0, -97.5, 30.5)) is False
    assert ie.bbox_intersects((-87.9, 41.6, -87.5, 42.0), (-87.95, 41.64, -87.52, 42.03)) is True
    assert ie.bbox_intersects((-87.9, 41.6, -87.5, 42.0), (-70.0, 42.0, -69.0, 43.0)) is False


def test_annotation_respects_the_radius():
    leads = [
        {"company": "Near", "lat": 30.27, "lon": -97.74},
        {"company": "Far", "lat": 32.78, "lon": -96.80},
        {"company": "NoCoords"},
    ]
    events = [{"kind": "hail", "lat": 30.27, "lon": -97.74, "intent_score": 88,
               "event_date": "2026-06-01", "severity": 1.75}]
    out = ie.annotate_leads_with_intent(leads, events, radius_km=5.0)
    assert out[0]["intent_score"] == 88 and out[0]["intent_events"] == 1
    assert "intent_score" not in out[1], "a lead 300km away must not be marked"
    assert "intent_score" not in out[2], "a lead with no coordinates must be left alone"


def test_permits_for_bbox_picks_the_right_city():
    assert "chicago" in ie.permit_cities_for_bbox((-87.9, 41.6, -87.5, 42.0))
    assert "chicago" not in ie.permit_cities_for_bbox((-122.5, 37.7, -122.3, 37.8))


# ── contact verification ────────────────────────────────────────────────────────

def test_phone_validation_classifies_and_normalises():
    v = contact_verify.validate_phone("+14155552671")
    assert v["is_valid"] is True
    assert v["e164"] == "+14155552671"
    assert v["line_type"] in ("FIXED_LINE_OR_MOBILE", "MOBILE")
    assert v["can_receive_sms"] is True


def test_phone_validation_rejects_junk():
    assert contact_verify.validate_phone("123-456")["is_valid"] is False
    assert contact_verify.validate_phone("")["is_valid"] is False


def test_verify_leads_never_overwrites_originals():
    leads = [{"phone_number": "+14155552671", "email": "x@y.com"}]
    out = contact_verify.verify_leads(leads)[0]
    assert out["phone_number"] == "+14155552671", "the original value must survive"
    assert out["phone_type"]


def test_smtp_probe_distinguishes_blocked_port_from_undeliverable(monkeypatch):
    """A blocked outbound :25 must never read as a bad address."""
    monkeypatch.setattr(contact_verify, "probe_mx",
                        lambda d: {"has_mx": True, "mx": "mx.example.com", "reason": ""})

    def _refused(addr, timeout=None):
        raise ConnectionRefusedError(111, "refused")
    monkeypatch.setattr(contact_verify.socket, "create_connection", _refused)
    res = contact_verify.smtp_verify("a@example.com")
    assert res["status"] in ("PORT_BLOCKED", "UNVERIFIED")
    assert res["status"] != "UNDELIVERABLE"


# ── deliverable fixes ───────────────────────────────────────────────────────────

def test_json_format_now_exists():
    data = delivery.export_leads([{"company": "A"}], "json")
    assert json.loads(data) == [{"company": "A"}]
    assert delivery.mime_for("json") == "application/json"


def test_plus_phone_is_not_corrupted_by_the_injection_guard():
    """A leading '+' phone is a number, not a spreadsheet formula."""
    text = delivery.to_csv([{"phone_number": "+14155552671"}]).decode("utf-8-sig")
    row = next(csv.DictReader(io.StringIO(text)))
    assert row["phone_number"] == "+14155552671"


def test_real_formulas_are_still_neutralised():
    text = delivery.to_csv([{"company": "=cmd|'/C calc'!A1", "address": "@SUM(1)"}]).decode("utf-8-sig")
    row = next(csv.DictReader(io.StringIO(text)))
    assert row["company"].startswith("'=")
    assert row["address"].startswith("'@")


def test_event_export_keeps_the_payload_columns():
    events = [{"event_date": "2026-06-01", "kind": "permit", "intent_score": 95,
               "address": "1 A ST", "detail": "ROOF REPLACEMENT"}]
    text = delivery.export_events(events, "csv").decode("utf-8-sig")
    row = next(csv.DictReader(io.StringIO(text)))
    assert row["detail"] == "ROOF REPLACEMENT"
    assert row["event_date"] == "2026-06-01"
    with pytest.raises(ValueError):
        delivery.export_events(events, "pdf")


# ── NCEI historical storm events ────────────────────────────────────────────────

NCEI_CSV = (
    "BEGIN_YEARMONTH,BEGIN_DAY,BEGIN_TIME,END_YEARMONTH,END_DAY,END_TIME,EPISODE_ID,EVENT_ID,"
    "STATE,STATE_FIPS,YEAR,CZ_TYPE,CZ_NAME,BEGIN_LAT,BEGIN_LON,EVENT_TYPE,SOURCE,"
    "MAGNITUDE,MAGNITUDE_TYPE,BEGIN_DATE_TIME,EVENT_NARRATIVE\n"
    "202506,05,1400,202506,05,1430,100,9001,TEXAS,48,2025,C,ZONE,33.60,-101.80,Hail,"
    "Trained Spotter,5.00,,05-JUN-25 14:00:00,\"Golf ball to baseball hail\"\n"
    "202506,06,1600,202506,06,1615,101,9002,TEXAS,48,2025,C,ZONE,35.10,-100.20,"
    "\"Thunderstorm Wind\",Mesonet,65,,06-JUN-25 16:00:00,\"Measured gust\"\n"
    "202503,10,1200,202503,10,1210,102,9003,GEORGIA,13,2025,C,ZONE,33.00,-84.00,Hail,"
    "Public,1.00,,10-MAR-25 12:00:00,\"Nickel\"\n"
)


def _gzip_bytes(text: str) -> bytes:
    import gzip
    return gzip.compress(text.encode("utf-8"))


class _NceiSession:
    """A fake session: the directory listing, then a gzip body with NO content-encoding
    (which is exactly how NCEI serves it)."""

    def __init__(self, year=2025):
        self.year = year

    def get(self, url, timeout=None, **kw):
        if url.endswith("/csvfiles/"):
            name = f"StormEvents_details-ftp_v1.0_d{self.year}_c20260819.csv.gz"
            return _Resp(f'<a href="{name}">x</a>')
        return _Resp(payload=None, raw=_gzip_bytes(NCEI_CSV))

def _ncei_resp(content):
    return _Resp("", 200, content=content)


def test_ncei_gzip_body_is_decompressed(monkeypatch):
    """NCEI sends gzip with no content-encoding; parsing it raw yields zero rows."""
    import intent_engine as ie

    class S:
        def get(self, url, timeout=None, **kw):
            if url.endswith("/csvfiles/"):
                return _Resp('<a href="StormEvents_details-ftp_v1.0_d2025_c20260819.csv.gz">x</a>')
            return _ncei_resp(_gzip_bytes(NCEI_CSV))

    events = ie.fetch_storm_events(2025, session=S())
    assert len(events) == 3, "all three rows must survive the gzip decode + parse"


def test_ncei_two_letter_state_selects_the_full_name():
    """STATE is the full name; ['TX'] must match TEXAS, and GA must be excluded."""
    import intent_engine as ie

    class S:
        def get(self, url, timeout=None, **kw):
            if url.endswith("/csvfiles/"):
                return _Resp('<a href="StormEvents_details-ftp_v1.0_d2025_c20260819.csv.gz">x</a>')
            return _ncei_resp(_gzip_bytes(NCEI_CSV))

    events = ie.fetch_storm_events(2025, states=["TX"], session=S())
    assert len(events) == 2, "the Georgia row must be filtered out"
    assert all(e["state"] == "TEXAS" for e in events)


def test_ncei_month_filter():
    import intent_engine as ie

    class S:
        def get(self, url, timeout=None, **kw):
            if url.endswith("/csvfiles/"):
                return _Resp('<a href="StormEvents_details-ftp_v1.0_d2025_c20260819.csv.gz">x</a>')
            return _ncei_resp(_gzip_bytes(NCEI_CSV))

    events = ie.fetch_storm_events(2025, month=3, session=S())
    assert len(events) == 1
    assert events[0]["state"] == "GEORGIA"


def test_ncei_missing_file_for_a_year_raises():
    import intent_engine as ie

    class S:
        def get(self, url, timeout=None, **kw):
            return _Resp("<html>no files</html>")

    with pytest.raises(RuntimeError):
        ie.fetch_storm_events(1999, session=S())


def test_state_normalizer_accepts_code_and_name():
    assert ie._normalize_states(["TX"]) == {"TEXAS"}
    assert ie._normalize_states(["texas"]) == {"TEXAS"}
    assert ie._normalize_states(["TX", "Georgia"]) == {"TEXAS", "GEORGIA"}
    assert ie._normalize_states([]) is None
    assert ie._normalize_states(None) is None
