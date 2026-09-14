"""A4 contract tests for the performance-fix batch (EVIDENCE agent).

Each test below encodes a behavior contract one of the perf fixers must
satisfy. Two classes of test:

  * INVARIANTS  — must pass both before AND after the fix (they encode the
    public behavior the fix must not break). Run today they pass.

  * GATE TESTS  — encode the FIX contract itself. Against the pre-batch
    code they fail (the fix has not landed); they must pass once the
    matching fixer lands. The docstring names the fixer lane.

All DB access goes through the repo conftest isolation (temp DB), never the
real user_state.db. No network, no external deps.
"""

import json
import time
import inspect

import pytest

import state_store
from state_store import _get_conn, find_fuzzy_duplicate_lead

import app
from app import (
    _append_context,
    MAX_CONTEXT_LENGTH,
    _get_user_rate_limiter,
    _user_rate_limiters,
)

# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------

_LIMITER_EVICT_CANDIDATES = [
    "_cleanup_stale_limiters", "cleanup_stale_limiters",
    "_evict_stale_limiters", "evict_stale_limiters",
    "_evict_idle_limiters", "evict_idle_limiters",
    "evict_expired_limiters", "_evict_expired_limiters",
    "prune_user_rate_limiters", "_prune_user_rate_limiters",
    "cleanup_rate_limiters", "_cleanup_rate_limiters",
    "_evict_user_rate_limiters", "evict_user_rate_limiters",
]

_EVENT_CLEANUP_CANDIDATES = [
    "_maybe_cleanup_processed_events", "maybe_cleanup_processed_events",
    "cleanup_processed_events", "_cleanup_processed_events",
    "prune_processed_events", "_prune_processed_events",
    "purge_processed_events", "_purge_processed_events",
    "cleanup_old_events", "_cleanup_old_events",
    "cleanup_processed_events_ttl", "_cleanup_processed_events_ttl",
]


def _find_evictor():
    """Locate the rate-limiter eviction callable (fixer API name is free-ish)."""
    for name in _LIMITER_EVICT_CANDIDATES:
        fn = getattr(app, name, None)
        if callable(fn):
            return fn
    for name in dir(app):
        obj = getattr(app, name)
        if callable(obj) and ("evict" in name.lower() or (
                ("cleanup" in name.lower() or "prune" in name.lower()
                 or "purge" in name.lower()) and "limit" in name.lower())):
            return obj
    return None


def _find_event_cleanup():
    """Locate the processed_events TTL-cleanup callable."""
    for name in _EVENT_CLEANUP_CANDIDATES:
        fn = getattr(state_store, name, None)
        if callable(fn):
            return fn
        fn = getattr(app, name, None)
        if callable(fn):
            return fn
    for mod in (state_store, app):
        for name in dir(mod):
            obj = getattr(mod, name)
            if callable(obj) and (
                    ("cleanup" in name.lower() or "prune" in name.lower()
                     or "purge" in name.lower())
                    and ("processed" in name.lower() or "event" in name.lower())):
                return obj
    return None


def _limiter_ttl_seconds() -> float:
    return float(
        getattr(app, "_LIMITER_IDLE_TTL_SECONDS", None)
        or getattr(app, "LIMITER_IDLE_TTL_SECONDS", None)
        or getattr(app, "_RATE_LIMITER_TTL_SECONDS", None)
        or getattr(app, "RATE_LIMITER_TTL_SECONDS", None)
        or 24 * 3600
    )


@pytest.fixture(autouse=True)
def _reset_limiter_state():
    """Isolate the module-level limiter dicts (and restore them afterwards)."""
    last_seen = getattr(app, "_limiter_last_seen", None)
    snap = dict(_user_rate_limiters)
    snap_seen = dict(last_seen) if hasattr(last_seen, "copy") else {}
    _user_rate_limiters.clear()
    if last_seen is not None:
        last_seen.clear()
    yield
    _user_rate_limiters.clear()
    _user_rate_limiters.update(snap)
    if last_seen is not None:
        last_seen.clear()
        last_seen.update(snap_seen)


def _reference_fuzzy_dedupe(name: str, zip_code: str, days: int = 30):
    """ORACLE: inlined pre-fix semantics of find_fuzzy_duplicate_lead.

    Full 30-day scan, per-row json parse, exact zip equality, nickname-canonical
    rapidfuzz token_sort_ratio >= 80, FIRST match in scan (rowid) order wins.
    Fixers may speed the SQL up but must keep this observable behavior.

    Canonicalization is explicit because it used to be hidden inside a vendored
    rapidfuzz shim; the real library does not map nicknames, so the oracle and
    the production path both normalize through name_normalize.
    """
    from rapidfuzz import fuzz
    from name_normalize import canonical_text

    conn = _get_conn()
    rows = conn.execute(
        "SELECT lead_id, lead_data, created_at FROM lead "
        "WHERE created_at >= datetime('now', ? || ' days')",
        (f"-{days}",)
    ).fetchall()

    clean_name = name.strip()
    clean_zip = str(zip_code).strip()

    for lead_id, lead_data_str, created_at in rows:
        try:
            data = json.loads(lead_data_str or "{}")
            lead_name = (data.get("name") or f"{data.get('first_name', '')} {data.get('last_name', '')}").strip()
            lead_zip = str(data.get("zip") or data.get("zip_code") or "").strip()

            if clean_zip and lead_zip and clean_zip == lead_zip:
                sim = fuzz.token_sort_ratio(
                    canonical_text(clean_name), canonical_text(lead_name)
                )
                if sim >= 80.0:
                    return {
                        "lead_id": lead_id,
                        "matched_name": lead_name,
                        "similarity": sim,
                        "created_at": created_at,
                    }
        except Exception:
            pass
    return None


def _seed_dedupe_leads(rows):
    """Insert (lead_id, first, last, zip, days_ago) tuples into the isolated DB."""
    conn = _get_conn()
    with conn:
        conn.execute("DELETE FROM lead")
        now = time.time()
        for lead_id, first, last, zip_, days_ago in rows:
            created_at = time.strftime(
                "%Y-%m-%d %H:%M:%S", time.gmtime(now - days_ago * 86400)
            )
            conn.execute(
                "INSERT INTO lead (lead_id, tenant_id, vertical, lead_data, status, created_at) "
                "VALUES (?, 'tenant_1', 'roofing', ?, 'new', ?)",
                (lead_id, json.dumps({"first_name": first, "last_name": last,
                                      "zip": zip_}), created_at),
            )


# --------------------------------------------------------------------------
# 1. Rate limiter (fixer lane: idle-TTL eviction of _user_rate_limiters)
# --------------------------------------------------------------------------

def test_eviction_api_present():
    """GATE (rate-limiter fixer): an idle-TTL eviction callable exists."""
    evictor = _find_evictor()
    if evictor is None:
        pytest.fail(
            "No eviction callable found on app module (expected one of "
            f"{_LIMITER_EVICT_CANDIDATES}). The unbounded per-user limiter "
            "dict is NOT fixed."
        )


def test_eviction_removes_idle_entries_and_recreates():
    """GATE (rate-limiter fixer): after the TTL window, idle entries are
    removed, and the SAME user still gets a fresh (re-creatable) limiter."""
    evictor = _find_evictor()
    if evictor is None:
        pytest.fail("eviction callable missing")

    ttl = _limiter_ttl_seconds()
    user = "perf_evict_0001"
    _get_user_rate_limiter(user)

    last_seen = getattr(app, "_limiter_last_seen", None)
    if last_seen is not None:
        last_seen[user] = time.monotonic() - ttl - 60.0  # idle past window

    before = len(_user_rate_limiters)
    evictor()
    assert user not in _user_rate_limiters, "idle entry survived eviction"
    assert len(_user_rate_limiters) == before - 1, "nothing else was evicted"

    # Re-creatable: a fresh bucket with full burst capacity.
    fresh = _get_user_rate_limiter(user)
    assert user in _user_rate_limiters
    assert all(fresh.consume(1) for _ in range(app.MAX_BURST))
    assert not fresh.consume(1)

    if last_seen is not None:
        assert user in last_seen  # re-seen on access


def test_limiter_cold_path_user_not_in_dict():
    """INVARIANT: a user never seen before gets a working limiter; burst
    capacity is exactly MAX_BURST."""
    user = "perf_cold_5555"
    assert user not in _user_rate_limiters
    limiter = _get_user_rate_limiter(user)
    assert user in _user_rate_limiters
    assert all(limiter.consume(1) for _ in range(app.MAX_BURST))
    assert not limiter.consume(1)


# --------------------------------------------------------------------------
# 2. Context window (fixer lane: bounded _append_context allocation)
# --------------------------------------------------------------------------

def test_append_context_len_bounded_empty_existing():
    """INVARIANT: entry stored intact when it fits; never exceeds the cap."""
    result = _append_context("", "hello world")
    assert result == "hello world"
    assert len(result) <= MAX_CONTEXT_LENGTH


def test_append_context_entry_longer_than_max():
    """INVARIANT: entry longer than MAX is tail-sliced, newest text kept."""
    entry = "x" * 500 + "ENDMARKER" + "y" * (MAX_CONTEXT_LENGTH)
    result = _append_context("", entry)
    assert len(result) <= MAX_CONTEXT_LENGTH
    assert result == entry[-MAX_CONTEXT_LENGTH:]
    assert result.endswith("y" * 100)


def test_append_context_exactly_at_max():
    """INVARIANT: entry sized exactly MAX_CONTEXT_LENGTH survives whole."""
    entry = "q" * MAX_CONTEXT_LENGTH
    result = _append_context("", entry)
    assert result == entry
    assert len(result) == MAX_CONTEXT_LENGTH


def test_append_context_tail_preserved_with_long_existing():
    """INVARIANT: with a window already 3x the cap, the NEW text survives
    and the result never exceeds MAX_CONTEXT_LENGTH."""
    existing = "a" * (MAX_CONTEXT_LENGTH * 3) + "\nlead_old: k"
    entry = ("new_entry_" + "n" * 80).strip()
    result = _append_context(existing, entry)
    assert len(result) <= MAX_CONTEXT_LENGTH
    assert result.endswith(entry[-64:])  # newest text not dropped


def test_append_context_bounded_over_many_turns():
    """INVARIANT: 500 simulated turns keep the window <= MAX and the
    newest turn always present."""
    ctx = ""
    for i in range(500):
        ctx = _append_context(ctx, f"turn {i}: " + "t" * 60)
        assert len(ctx) <= MAX_CONTEXT_LENGTH
    assert ctx.endswith("turn 499: " + "t" * 60)


# --------------------------------------------------------------------------
# 3. Dedup pre-filter (fixer lane: SQL pre-filter on find_fuzzy_duplicate_lead)
# --------------------------------------------------------------------------

_DEDUPE_LEADS = [
    # (lead_id, first, last, zip, days_ago)
    ("rl_001", "Robert", "Smith", "78701", 29),   # old nickname source
    ("rl_002", "Rob", "Smith", "78701", 28),      # same zip, also matches "Rob"
    ("rl_003", "Maria", "Garcia", "78701", 27),   # same zip, different name
    ("rl_004", "Robert", "Smith", "33101", 20),   # same NAME, different zip
    ("rl_005", "Carlos", "Lopez", "78702", 15),   # distinct
    ("rl_006", "Chris", "Novak", "33125", 12),    # distinct
    ("rl_007", "Robert", "Smith", "78701", 31),   # outside 30-day window
    ("rl_008", "Jose", "Martinez", "78745", 9),
    ("rl_009", "Juana", "Hernandez", "78745", 8),
    ("rl_010", "Bob", "Smith", "78701", 7),       # second zip-78701 Smith
    ("rl_011", "Ana", "Ortiz", "77001", 5),
    ("rl_012", "Luis", "Campos", "77001", 4),
]
_QUERY_NAMES = [
    ("Rob Smith", "78701"),            # nickname hit -> rl_001 (first in order)
    ("Robert Smith", "78701"),         # exact hit -> rl_001
    ("Bob Smith", "78701"),            # nickname hit
    ("Maria Garcia", "78701"),
    ("Robert Smith", "33101"),         # same name, wrong zip -> miss
    ("Carlos Lopez", "78702"),
    ("Chris Novak", "33125"),
    ("Jose Martinez", "78745"),
    ("Ana Ortiz", "77001"),
    ("Luis Campos", "77001"),
    ("Joe Nobody", "78701"),           # absent
    ("Robert Smith", "78703"),         # absent zip
    ("  Rob    Smith  ", "78701"),     # whitespace edge (strip semantics)
    ("rob smith", "78701"),            # lower-case edge
    ("Carlos Lopez", "33133"),         # absent
    ("Tom Riddle", "12345"),           # absent
    ("Maria Garcia", "33101"),         # present name, absent zip
    ("Juana Hernandez", "78745"),
    ("Robert Smith", "33113"),         # absent zip
    ("Luis Campos", "77001"),          # repeat heavy query
]


def test_dedup_oracle_matches_full_scan_reference():
    """GATE-AS-ORACLE (dedup fixer): leads written through the standard
    connection path with literal-style INSERT SQL (mixed placeholders and
    literals — the shape the insert-normalization wrapper must handle) MUST
    stay dedupable: the pre-filtered find_fuzzy_duplicate_lead must return
    EXACTLY what the inlined full-scan reference returns, whether rows were
    normalized at write time or covered by a NULL-column fallback. This
    failed on the first fixer attempt (pre-filter silently dropped
    un-normalized rows); it guards against a regression."""
    _seed_dedupe_leads(_DEDUPE_LEADS)

    # The oracle itself must be sane: nickname Rob/Robert hits RL_001.
    oracle_hit = _reference_fuzzy_dedupe("Rob Smith", "78701")
    assert oracle_hit is not None, "oracle did not find its own known duplicate"
    assert oracle_hit["lead_id"] == "rl_001"
    assert oracle_hit["similarity"] >= 80.0

    for name, zip_ in _QUERY_NAMES:
        actual = find_fuzzy_duplicate_lead(name=name, zip_code=zip_, days=30)
        expected = _reference_fuzzy_dedupe(name, zip_, days=30)
        if expected is None:
            assert actual is None, f"'{name} {zip_}': expected miss, got {actual}"
        else:
            assert actual is not None, f"'{name} {zip_}': expected hit {expected['lead_id']}, got miss"
            assert actual["lead_id"] == expected["lead_id"], f"'{name} {zip_}': lead_id mismatch"
            assert actual["similarity"] == pytest.approx(expected["similarity"], abs=0.5)
            assert actual["created_at"] == expected["created_at"]


def test_dedup_oracle_matches_full_scan_reference_populated():
    """GATE-AS-ORACLE (dedup fixer): with the normalized dedup columns
    populated (the prod steady state after the first backfill), the
    pre-filtered find_fuzzy_duplicate_lead must return EXACTLY what the
    inlined full-scan reference returns — every query shape, first-match
    ordering included."""
    _seed_dedupe_leads(_DEDUPE_LEADS)
    backfill = getattr(state_store, "backfill_dedup_columns", None)
    if backfill is not None:
        backfill(_get_conn())  # idempotent; no-op if insert-time normalization ran
    conn = _get_conn()
    norm_count = conn.execute(
        "SELECT COUNT(*) FROM lead WHERE normalized_name IS NOT NULL"
    ).fetchone()[0]
    assert norm_count == len(_DEDUPE_LEADS), (
        f"dedup columns not populated ({norm_count}/{len(_DEDUPE_LEADS)})"
    )

    # Sanity: oracle still finds its known duplicate after backfill.
    oracle_hit = _reference_fuzzy_dedupe("Rob Smith", "78701")
    assert oracle_hit is not None
    assert oracle_hit["lead_id"] == "rl_001"

    for name, zip_ in _QUERY_NAMES:
        actual = find_fuzzy_duplicate_lead(name=name, zip_code=zip_, days=30)
        expected = _reference_fuzzy_dedupe(name, zip_, days=30)
        if expected is None:
            assert actual is None, f"'{name} {zip_}': expected miss, got {actual}"
        else:
            assert actual is not None, f"'{name} {zip_}': expected hit {expected['lead_id']}, got miss"
            assert actual["lead_id"] == expected["lead_id"], f"'{name} {zip_}': lead_id mismatch"
            assert actual["similarity"] == pytest.approx(expected["similarity"], abs=0.5)
            assert actual["created_at"] == expected["created_at"]


def test_dedup_oracle_ordering_sensitive_pair():
    """ORACLE detail: two rows both >= 80 match 'Rob Smith' in zip 78701;
    the function's answer is the FIRST one in table order (rl_001), not the
    best/heaviest sim. A pre-filter must preserve this ordering contract."""
    _seed_dedupe_leads(_DEDUPE_LEADS)
    if hasattr(state_store, "backfill_dedup_columns"):
        state_store.backfill_dedup_columns(_get_conn())
    result = find_fuzzy_duplicate_lead(name="Rob Smith", zip_code="78701", days=30)
    # assert against oracle rather than hardcoding (oracle = intent).
    assert result == _reference_fuzzy_dedupe("Rob Smith", "78701", days=30)
    assert result["lead_id"] == "rl_001"


def test_dedup_30day_window_excludes_old_rows():
    """INVARIANT: rl_007 is 31 days old — it must never tilt the result."""
    _seed_dedupe_leads(_DEDUPE_LEADS)
    if hasattr(state_store, "backfill_dedup_columns"):
        state_store.backfill_dedup_columns(_get_conn())
    conn = _get_conn()
    old = conn.execute("SELECT COUNT(*) FROM lead WHERE lead_id = 'rl_007'").fetchone()[0]
    assert old == 1
    result = find_fuzzy_duplicate_lead(name="Robert Smith", zip_code="78701", days=30)
    assert result["lead_id"] == "rl_001"  # 29d row, not the 31d row


# --------------------------------------------------------------------------
# 4. processed_events TTL cleanup + index (fixer lane)
# --------------------------------------------------------------------------

def test_processed_events_cleanup_removes_old_keeps_new():
    """GATE (event table fixer): cleanup removes rows older than the cutoff
    and keeps newer ones."""
    conn = _get_conn()
    now = time.time()
    with conn:
        conn.execute("DELETE FROM processed_events")
        conn.execute(
            "INSERT OR IGNORE INTO processed_events (event_id, source, processed_at) VALUES (?, ?, ?)",
            ("perf_old_evt", "bench", now - 40 * 86400),
        )
        conn.execute(
            "INSERT OR IGNORE INTO processed_events (event_id, source, processed_at) VALUES (?, ?, ?)",
            ("perf_fresh_evt", "bench", now - 60),
        )

    cleanup = _find_event_cleanup()
    if cleanup is None:
        pytest.fail(
            "No processed_events cleanup callable found on state_store/app "
            "(candidates: %s). TTL purge is NOT fixed." % _EVENT_CLEANUP_CANDIDATES
        )

    # Adapt to the fixer's signature: default (module TTL) first, then
    # explicit cutoff kwargs in seconds (and days) as fallback.
    params = inspect.signature(cleanup).parameters

    def old_gone() -> bool:
        row = conn.execute(
            "SELECT 1 FROM processed_events WHERE event_id = 'perf_old_evt'"
        ).fetchone()
        return row is None

    def fresh_still_there() -> bool:
        row = conn.execute(
            "SELECT 1 FROM processed_events WHERE event_id = 'perf_fresh_evt'"
        ).fetchone()
        return row is not None

    styles = [("default", lambda: cleanup())]
    kw = {}
    for name in params:
        if any(k in name.lower() for k in ("cutoff", "older", "before", "since",
                                           "window", "ttl", "seconds", "age")):
            kw[name] = 30 * 86400
            break
    if kw:
        styles.append(("seconds-kwarg", lambda: cleanup(**kw)))
        styles.append(("days-kwarg", lambda: cleanup(**{list(kw)[0]: 30})))
    elif params:
        # Non-default signature we didn't recognize: pass the cutoff positionally
        styles.append(("positional", lambda: cleanup(30 * 86400)))

    purged = False
    errors = []
    for label, invoke in styles:
        try:
            invoke()
        except TypeError as e:  # signature mismatch -> try next style
            errors.append(f"{label}: {e}")
            purged = False
            continue
        except Exception as e:
            errors.append(f"{label}: {e}")
            purged = False
            continue
        if old_gone() and fresh_still_there():
            purged = True
            break
        # Old row survived: try the next style against a freshly seeded row.
        with conn:
            conn.execute(
                "INSERT OR IGNORE INTO processed_events (event_id, source, processed_at) "
                "VALUES (?, ?, ?)", ("perf_old_evt", "bench", now - 40 * 86400),
            )
    if not purged:
        pytest.fail(
            f"cleanup({cleanup}) did not purge the 40-day-old row "
            f"(tried: {styles!r}; errors: {errors})"
        )

    remaining = [r[0] for r in conn.execute(
        "SELECT event_id FROM processed_events ORDER BY event_id").fetchall()]
    assert "perf_old_evt" not in remaining, f"old event survived: {remaining}"
    assert "perf_fresh_evt" in remaining, "fresh event was wrongly purged"


def test_processed_events_index_covers_processed_at():
    """GATE (event table fixer): an index on processed_at exists and is used
    by time-range scans."""
    conn = _get_conn()
    indexes = conn.execute("PRAGMA index_list(processed_events)").fetchall()
    assert indexes, "process_events has no indexes at all (PRIMARY KEY only)"
    covered = False
    for _, name, *_rest in indexes:
        cols = [r[2] for r in conn.execute(f"PRAGMA index_xinfo({name})").fetchall()]
        if "processed_at" in cols:
            covered = True
            break
    assert covered, "no index covers processed_events.processed_at"

    plan = conn.execute(
        "EXPLAIN QUERY PLAN SELECT event_id FROM processed_events WHERE processed_at < ?",
        (time.time(),),
    ).fetchall()
    plan_str = " ".join(str(p) for p in plan)
    assert "USING INDEX" in plan_str, f"range scan does not use an index: {plan_str}"


# --------------------------------------------------------------------------
# 5. WAL pragmas on connect (fixer lane: WAL autocheckpoint)
# --------------------------------------------------------------------------

def test_wal_pragmas_set_on_connect():
    """INVARIANT + gate: connections come up with WAL mode, a sane
    wal_autocheckpoint, synchronous != default-off, and busy_timeout."""
    conn = _get_conn()
    journal = str(conn.execute("PRAGMA journal_mode").fetchone()[0]).lower()
    assert journal == "wal", f"journal_mode={journal}"

    auto = int(conn.execute("PRAGMA wal_autocheckpoint").fetchone()[0])
    assert 1 <= auto <= 10000, f"wal_autocheckpoint={auto} out of sane range"
    exposed = getattr(state_store, "WAL_AUTOCHECKPOINT_PAGES", None) or \
        getattr(state_store, "WAL_AUTOCHECKPOINT", None)
    if exposed is not None:
        assert auto == int(exposed), f"on-connect wal_autocheckpoint={auto} != declared {exposed}"

    sync = str(conn.execute("PRAGMA synchronous").fetchone()[0]).upper()
    assert sync in ("1", "2", "NORMAL", "FULL"), f"synchronous={sync}"

    busy = int(conn.execute("PRAGMA busy_timeout").fetchone()[0])
    assert busy > 0, f"busy_timeout={busy}"
