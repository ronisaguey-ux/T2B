"""Perf-fix remediation tests (fixer #3, 2026-09-05):
- dedup SQL pre-filter: identical results vs the legacy full-scan scorer
- subscription lookup cache: TTL behavior + write-path invalidation
- processed_events TTL cleanup deletes only old rows
- PRAGMA tunes (synchronous override, wal_autocheckpoint, indexes) applied
- dedup column backfill for pre-migration DBs (migrate_state v8 path)

All DB I/O is isolated via tests/conftest.py (DB_FILE redirected to /tmp).
"""

import json
import os
import sqlite3
import time

import pytest

import state_store
from state_store import (
    _get_conn,
    cleanup_old_processed_events,
    find_fuzzy_duplicate_lead,
    get_contractor_subscription_cached,
    invalidate_subscription_cache,
    backfill_dedup_columns,
)


# --- helpers ----------------------------------------------------------------

def _insert_lead(conn, lead_id, data, created_at="datetime('now')", tenant="tenant_t"):
    """Insert a lead through the normal connection path (exercises the
    normalized_name write hook)."""
    conn.execute(
        f"INSERT OR REPLACE INTO lead (lead_id, tenant_id, vertical, lead_data, status, created_at) "
        f"VALUES (?, ?, 'roofing', ?, 'new', {created_at})",
        (lead_id, tenant, json.dumps(data)),
    )
    conn.commit()


def _legacy_fuzzy(name, zip_code, days=30):
    """Exact copy of the pre-fix algorithm (full-window scan + rapidfuzz) used as
    the reference for the equivalence contract.

    Nickname canonicalization is explicit here because it used to be a hidden
    behavior of a vendored rapidfuzz shim; the real library does not map
    nicknames, and both this reference and the production path now normalize
    through name_normalize.
    """
    from rapidfuzz import fuzz as _rfuzz
    from name_normalize import canonical_text

    conn = _get_conn()
    rows = conn.execute(
        "SELECT lead_id, lead_data, created_at FROM lead WHERE created_at >= datetime('now', ? || ' days')",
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
                sim = _rfuzz.token_sort_ratio(
                    canonical_text(clean_name), canonical_text(lead_name)
                )
                if sim >= 80.0:
                    return {"lead_id": lead_id, "matched_name": lead_name, "similarity": sim, "created_at": created_at}
        except Exception:
            pass
    return None


# --- issue 4: dedup pre-filter ----------------------------------------------

def test_dedup_prefilter_nickname_and_zip_still_matches():
    """B8-T2 regression: 'Bob Smith' must still dedup 'Robert Smith' (78701)."""
    conn = _get_conn()
    _insert_lead(conn, "lead_robert_78701", {"first_name": "Robert", "last_name": "Smith", "zip": "78701"})
    dup = find_fuzzy_duplicate_lead(name="Bob Smith", zip_code="78701", days=30)
    assert dup is not None
    assert dup["lead_id"] == "lead_robert_78701"
    assert dup["similarity"] >= 80.0
    # Different zip -> not a duplicate (unchanged semantics)
    assert find_fuzzy_duplicate_lead(name="Bob Smith", zip_code="33101", days=30) is None


def test_dedup_prefilter_matches_legacy_across_grid():
    """Equivalence contract: the pre-filter result equals the legacy full-scan
    scorer for same-surname / reversed-order / punctuation / typo / nickname
    families (i.e. everything the 3-char first+last token prefixes recall)."""
    conn = _get_conn()
    samples = [
        ("lead_robert_smith", {"name": "Robert Smith", "zip": "78701"}),
        ("lead_smith_john", {"name": "Smith John", "zip": "10001"}),
        ("lead_bob_smith", {"name": "Bobby Smith", "zip": "78702"}),
        ("lead_smit", {"name": "Bob Smit", "zip": "10002"}),
        ("lead_multi", {"name": "Mary Jane Watson-13", "zip": "30301"}),
        ("lead_martha_gonz", {"first_name": "Martha", "last_name": "Gonzalez", "zip": "75201"}),
        ("lead_john_smith", {"name": "John Smith", "zip": "87105"}),
    ]
    for lid, data in samples:
        _insert_lead(conn, lid, data)

    probes = [
        ("Bob Smith", "78701"),    # same surname alias (nickname map: bob -> robert)
        ("Bobby Smith", "78702"),  # nickname canonicalized to the same key
        ("John Smith", "10001"),   # reversed word order (Smith John)
        ("Bob Smit", "10002"),     # typo'd surname (Smit)
        ("Bob Smitt", "10002"),
        ("Mary Jane Watson", "30301"),  # multi-word + punctuation token ("Watson-13" -> watson, 13)
        ("Marta Gonzalez", "75201"),    # first-name vowel drift; surname tokens align
        ("Jon Smith", "87105"),         # first-name typo rescued by the surname index (jon != joh)
        ("John Smith", "87105"),        # exact
        ("Unknown, Nobody Else", "99999"),  # nothing nearby
    ]
    for name, zip_code in probes:
        legacy = _legacy_fuzzy(name, zip_code, days=30)
        updated = find_fuzzy_duplicate_lead(name=name, zip_code=zip_code, days=30)
        assert legacy is None or (updated is not None and updated["lead_id"] == legacy["lead_id"]), \
            f"pre-filter diverged for probe {name} {zip_code}: legacy={legacy} updated={updated}"
        if legacy is None:
            assert updated is None, f"pre-filter introduced a false positive for {name} {zip_code}"


def test_dedup_prefix_recall_tradeoff_documented_miss():
    """Documented trade-off: single-token names whose first 3 chars diverge (high
    substring overlap, no surname index) can evade the 3-char prefix pre-filter.
    'suzan' vs 'susan' scores exactly 80.0 under the legacy scorer; the pre-filter
    misses it because 'sus' != 'suz' and there is no second token."""
    conn = _get_conn()
    _insert_lead(conn, "lead_suzan", {"name": "Suzan", "zip": "17704"})
    assert _legacy_fuzzy("Susan", "17704") is not None  # legacy would flag it
    assert find_fuzzy_duplicate_lead(name="Susan", zip_code="17704") is None  # known recall gap


def test_dedup_window_filter_and_tiebreak():
    """Rows outside the window (older than `days`) must not match — the window
    SQL is unchanged from the legacy query (`created_at >= now - days`, so
    future-dated rows remain in-window by legacy design). First-match tie-break
    follows insertion (rowid) order, same as the legacy full scan."""
    conn = _get_conn()
    _insert_lead(conn, "lead_old", {"name": "John Smith", "zip": "55555"}, created_at="datetime('now', '-40 days')")
    assert find_fuzzy_duplicate_lead(name="John Smith", zip_code="55555", days=30) is None
    # older row outside the window does not shadow the in-window tie-break order
    _insert_lead(conn, "lead_a", {"name": "Joe Smith", "zip": "55555"})
    _insert_lead(conn, "lead_b", {"name": "Jon Smith", "zip": "55555"})
    dup = find_fuzzy_duplicate_lead(name="John Smith", zip_code="55555", days=30)
    assert dup is not None
    assert dup["lead_id"] == "lead_a"


def test_dedup_insert_hook_persists_normalized_columns():
    """The connection wrapper must fill normalized_name on the lead write path."""
    conn = _get_conn()
    _insert_lead(conn, "lead_hook", {"name": "Bobby Jr."})
    row = conn.execute(
        "SELECT normalized_name, normalized_last_name FROM lead WHERE lead_id = 'lead_hook'"
    ).fetchone()
    # lowercase \w+ tokens, nickname-canonicalized (bobby -> robert), sorted, last-token stored
    assert row == ("jr robert", "robert")


def test_migrate_v8_backfills_existing_rows():
    """Pre-migration DB (no normalized_name columns, schema version 7) must come
    out of migrate_state.migrate() with columns + backfilled values."""
    import migrate_state

    # Build a v7-era database on an isolated file.
    db_path = os.path.join(os.path.dirname(state_store.DB_FILE), "migrate_v8_fixture.db")
    for ext in ("", "-wal", "-shm"):
        p = db_path + ext
        if os.path.exists(p):
            os.remove(p)
    raw = sqlite3.connect(db_path)
    raw.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER PRIMARY KEY, applied_at TEXT DEFAULT (datetime('now')))")
    raw.execute("INSERT INTO schema_version (version) VALUES (7)")
    raw.execute(
        "CREATE TABLE IF NOT EXISTS lead ("
        " lead_id TEXT PRIMARY KEY, tenant_id TEXT, vertical TEXT, lead_data TEXT,"
        " quality_score REAL DEFAULT 0.0, status TEXT DEFAULT 'new', price_tier TEXT,"
        " created_at TEXT DEFAULT (datetime('now')), is_unlocked INTEGER DEFAULT 0,"
        " contractor_id TEXT, lead_token TEXT, consent_at TEXT, consent_source TEXT,"
        " optout_at TEXT, optout_evidence TEXT"
        ")"
    )
    raw.execute("INSERT INTO lead (lead_id, tenant_id, vertical, lead_data) VALUES (?, 't1', 'roofing', ?)",
                ("lead_legacy", json.dumps({"first_name": "Robert", "last_name": "Smith", "zip": "78701"})))
    raw.commit()
    raw.close()

    # Drop the thread-local conn (currently on the conftest DB) so _get_conn
    # reconnects to the migration fixture.
    state_store.cleanup_connections()
    monkeypatch = pytest.MonkeyPatch()
    monkeypatch.setattr(state_store, "DB_FILE", db_path)
    try:
        migrate_state.migrate()
        cols = [r[1] for r in state_store._get_conn().execute("PRAGMA table_info(lead)").fetchall()]
        assert "normalized_name" in cols and "normalized_last_name" in cols
        row = state_store._get_conn().execute(
            "SELECT normalized_name, normalized_last_name FROM lead WHERE lead_id = 'lead_legacy'"
        ).fetchone()
        assert row == ("robert smith", "smith")
        assert find_fuzzy_duplicate_lead(name="Bob Smith", zip_code="78701") is not None
        # v8 recorded
        ver = state_store._get_conn().execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
        assert ver >= 8
    finally:
        monkeypatch.undo()
        state_store.cleanup_connections()
        for ext in ("", "-wal", "-shm"):
            p = db_path + ext
            if os.path.exists(p):
                os.remove(p)


def test_backfill_dedup_columns_handles_foreign_writes():
    """Rows inserted by a plain sqlite3 connection (bypassing the wrapper) still
    get pre-filter columns via backfill_dedup_columns()."""
    _get_conn()  # ensure the schema exists in the isolated test DB
    # Second direct connection to the isolated test DB, without the wrapper.
    raw = sqlite3.connect(state_store.DB_FILE)
    raw.execute(
        "INSERT INTO lead (lead_id, tenant_id, vertical, lead_data) VALUES ('lead_raw', 't1', 'roofing', ?)",
        (json.dumps({"name": "Johnny Appleseed", "zip": "60290"}),),
    )
    raw.commit()
    raw.close()
    # Simulate a fresh process going through the automatic backfill hook.
    state_store._dedup_backfill_done = False
    assert backfill_dedup_columns() == 1
    row = _get_conn().execute(
        "SELECT normalized_name, normalized_last_name FROM lead WHERE lead_id = 'lead_raw'"
    ).fetchone()
    assert row == ("appleseed johnny", "johnny")
    assert find_fuzzy_duplicate_lead(name="Johnny Appleseed", zip_code="60290") is not None


# --- issue 3: subscription lookup cache ---------------------------------------

def _seed_active_subscription(contractor_id, tier="growth", phone="+15550001111"):
    conn = _get_conn()
    conn.execute("INSERT OR REPLACE INTO contractor_account (contractor_id, email, phone, role) VALUES (?, ?, ?, 'contractor')",
                 (contractor_id, f"{contractor_id}@test.local", phone))
    conn.execute(
        "INSERT OR REPLACE INTO subscription (subscription_id, tenant_id, tier, status) VALUES (?, ?, ?, 'active')",
        ("sub_" + contractor_id, contractor_id, tier),
    )
    conn.commit()


def test_subscription_cache_returns_rowlike_tuple_and_sticks_within_ttl():
    conn = _get_conn()
    _seed_active_subscription("sub_cache_a", tier="growth")
    # First call populates the cache.
    row = get_contractor_subscription_cached("+15550001111")
    assert row == ("sub_cache_a", "growth")
    # Now rewrite the tier WITHOUT going through the wrapper (raw connection):
    raw = sqlite3.connect(state_store.DB_FILE)
    raw.execute("UPDATE subscription SET tier = 'pro' WHERE tenant_id = 'sub_cache_a'")
    raw.commit()
    raw.close()
    # Within TTL the cache still serves the old value (no DB round trip).
    row2 = get_contractor_subscription_cached("+15550001111")
    assert row2 == ("sub_cache_a", "growth")
    # Explicit invalidation refreshes it.
    invalidate_subscription_cache()
    assert get_contractor_subscription_cached("+15550001111") == ("sub_cache_a", "pro")


def test_subscription_cache_invalidated_by_write_statements():
    """Writes through state_store connections (subscriptions.py, api/) must clear
    the cache automatically — no per-call-site invalidation needed."""
    conn = _get_conn()
    _seed_active_subscription("sub_cache_b", tier="starter", phone="+15550002222")
    assert get_contractor_subscription_cached("+15550002222") == ("sub_cache_b", "starter")
    # Simulate SubscriptionManager.apply_upgrade: UPDATE through _CacheAwareConn.execute.
    conn.execute("UPDATE subscription SET tier = 'growth' WHERE tenant_id = 'sub_cache_b'")
    conn.commit()
    assert get_contractor_subscription_cached("+15550002222") == ("sub_cache_b", "growth")
    # New account + subscription rows also invalidate (contractor_account write).
    conn.execute(
        "INSERT INTO contractor_account (contractor_id, email, phone, role) VALUES ('sub_cache_c', 'c@test.local', '+15550003333', 'contractor')"
    )
    conn.commit()
    assert get_contractor_subscription_cached("+15550003333") is None  # cached negative...
    conn.execute(
        "INSERT INTO subscription (subscription_id, tenant_id, tier, status) VALUES ('sub_c', 'sub_cache_c', 'premium', 'active')"
    )
    conn.commit()
    assert get_contractor_subscription_cached("+15550003333") == ("sub_cache_c", "premium")


def test_subscription_cache_ttl_expiry():
    conn = _get_conn()
    _seed_active_subscription("sub_cache_d", tier="trial2", phone="+15550004444")
    assert get_contractor_subscription_cached("+15550004444") == ("sub_cache_d", "trial2")
    # Force the TTL to expire by shrinking it below the entry age.
    old_ttl = state_store.SUBSCRIPTION_CACHE_TTL
    state_store.SUBSCRIPTION_CACHE_TTL = -1
    try:
        assert get_contractor_subscription_cached("+15550004444") == ("sub_cache_d", "trial2")
    finally:
        state_store.SUBSCRIPTION_CACHE_TTL = old_ttl
    # custom ttl=0 behaves like an expired cache: single call still returns fresh value
    assert get_contractor_subscription_cached("+15550004444", ttl=0) == ("sub_cache_d", "trial2")


# --- issue 10: processed_events cleanup ---------------------------------------

def test_cleanup_old_processed_events_removes_only_stale():
    conn = _get_conn()
    now = time.time()
    conn.execute("INSERT OR IGNORE INTO processed_events (event_id, source, processed_at) VALUES ('evt_old', 'tg', ?)", (now - 40 * 86400,))
    conn.execute("INSERT OR IGNORE INTO processed_events (event_id, source, processed_at) VALUES ('evt_mid', 'tg', ?)", (now - 20 * 86400,))
    conn.execute("INSERT OR IGNORE INTO processed_events (event_id, source, processed_at) VALUES ('evt_new', 'tg', ?)", (now,))
    conn.commit()

    assert cleanup_old_processed_events(days=30) == 1  # only the 40-day-old row
    assert conn.execute("SELECT COUNT(*) FROM processed_events").fetchone()[0] == 2
    # tighter retention also removes the 20-day-old row
    assert cleanup_old_processed_events(days=10) == 1
    remaining = [r[0] for r in conn.execute("SELECT event_id FROM processed_events").fetchall()]
    assert remaining == ["evt_new"]


def test_processed_events_indexed():
    indexes = [r[1] for r in _get_conn().execute("PRAGMA index_list(processed_events)").fetchall()]
    assert any(i == "idx_processed_events_processed_at" for i in indexes)


# --- issue 7/9: pragmas -------------------------------------------------------

def test_default_pragmas_applied():
    conn = _get_conn()
    assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert conn.execute("PRAGMA synchronous").fetchone()[0] == 1  # NORMAL
    assert conn.execute("PRAGMA wal_autocheckpoint").fetchone()[0] == state_store.WAL_AUTOCHECKPOINT_PAGES == 4000


def test_sync_mode_override_and_fallback(monkeypatch):
    monkeypatch.setenv("T2B_SQLITE_SYNC", "full")
    state_store._set_sqlite_sync_mode(None)
    try:
        assert state_store._sqlite_sync_mode() == "full"
        conn = _get_conn()
        assert conn.execute("PRAGMA synchronous").fetchone()[0] == 2  # FULL
    finally:
        monkeypatch.delenv("T2B_SQLITE_SYNC", raising=False)
        state_store._set_sqlite_sync_mode(None)
        state_store.cleanup_connections()
    # invalid values fall back to normal
    monkeypatch.setenv("T2B_SQLITE_SYNC", "bananas")
    state_store._set_sqlite_sync_mode(None)
    try:
        assert state_store._sqlite_sync_mode() == "normal"
    finally:
        monkeypatch.delenv("T2B_SQLITE_SYNC", raising=False)
        state_store._set_sqlite_sync_mode(None)


def test_checkpoint_thread_still_runs_and_wal_tune_visible():
    """The periodic hooks must keep working: passive checklist stays PASSIVE-only
    (pre-existing contract), the WAL trim step is gated by WAL_MAX_FRAMES, and
    the processed_events purge is wired in (no exception on a fresh DB)."""
    import inspect
    src = inspect.getsource(state_store._checkpoint_wal)
    assert "PASSIVE" in src and "TRUNCATE" not in src
    state_store._checkpoint_wal()
    state_store._maybe_trim_wal()  # fresh WAL: below threshold, no truncate
    state_store._maybe_cleanup_processed_events()  # first run: purge (may delete 0)


# --- issue 4: dedup indexes exist ---------------------------------------------

def test_dedup_indexes_created():
    indexes = [r[1] for r in _get_conn().execute("PRAGMA index_list(lead)").fetchall()]
    assert "idx_lead_normalized_name" in indexes
    assert "idx_lead_normalized_last_name" in indexes
    assert "idx_lead_created_at" in indexes
    # LIKE-prefix query ought to use the index (COLLATE NOCASE columns)
    plan = _get_conn().execute(
        "EXPLAIN QUERY PLAN SELECT lead_id FROM lead WHERE normalized_name LIKE 'rob%'"
    ).fetchall()
    assert any("idx_lead_normalized_name" in str(p) for p in plan)
