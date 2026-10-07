import json
import os
import re
import secrets
import logging
import sqlite3
import threading
import time
from typing import Optional, Dict, Any, List

logger = logging.getLogger("state_store")
# Env-overridable so Docker can mount the DB on a persistent volume (T2B_DB_PATH=/app/data/user_state.db)
DB_FILE = os.environ.get("T2B_DB_PATH", "user_state.db")
_local = threading.local()


def _env_int(name: str, default: int, minimum: int = 0) -> int:
    """Read an env var as an int with clamping; missing/garbage values use `default`.
    config.py mirrors these knobs as documented Settings fields."""
    try:
        return max(minimum, int(os.environ.get(name, str(default))))
    except (TypeError, ValueError):
        return default


# WAL: auto-checkpoint pages threshold (SQLite default is 1000 pages) + periodic
# thread TRUNCATE threshold in uncheckpointed WAL frames (perf review issues 7/10).
WAL_AUTOCHECKPOINT_PAGES = _env_int("T2B_WAL_AUTOCHECKPOINT_PAGES", 4000)
WAL_MAX_FRAMES = _env_int("T2B_WAL_MAX_FRAMES", 20000)
# processed_events TTL purge (days) — amortized, runs off the checkpoint thread
# (the thread's 300s cadence is the throttle; no extra timer state needed).
PROCESSED_EVENTS_RETENTION_DAYS = max(1, _env_int("T2B_PROCESSED_EVENTS_RETENTION_DAYS", 30))
# Subscription lookup cache TTL (seconds) — kills the per-'buy'-message JOIN.
SUBSCRIPTION_CACHE_TTL = _env_int("T2B_SUBSCRIPTION_CACHE_TTL", 3600)

# Background WAL checkpoint management
_checkpoint_thread_started = False
_checkpoint_lock = threading.Lock()

# --- subscription cache (issue: JOIN per intent=="buy" message) ---
_SUBSCRIPTION_CACHE: Dict[str, tuple] = {}  # lookup_key -> (contractor_id, tier, fetched_ts)
_SUBSCRIPTION_CACHE_LOCK = threading.Lock()
_SUBSCRIPTION_WRITE_RE = re.compile(
    r"^\s*(INSERT|REPLACE|UPDATE|DELETE)\b[^;]*\b(subscription|contractor_account)\b",
    re.IGNORECASE,
)

# --- dedup pre-filter (issue: rapidfuzz scan of every lead row in the window) ---
# Matches plain INSERT...INTO lead (cols) VALUES forms so the wrapper connection can
# auto-fill the persisted normalized_name columns on the write path.
_LEAD_INSERT_COLS_RE = re.compile(
    r"^\s*INSERT\s+(?:OR\s+\w+\s+)?INTO\s+lead\b\s*\(([^)]*)\)\s*VALUES\b",
    re.IGNORECASE,
)
_dedup_backfill_done = False
_dedup_backfill_lock = threading.Lock()

# SQLite synchronous mode, resolved once per process (env / config, default NORMAL)
_SQLITE_SYNC_MODE: Optional[str] = None
_SQLITE_SYNC_MODE_LOCK = threading.Lock()


class _CacheAwareConn(sqlite3.Connection):
    """Connection subclass that:
      1. auto-computes the dedup columns (normalized_name / normalized_last_name)
         right after any INSERT INTO lead (...) VALUES ... statement — the lead
         write path (main.py CSV/demo seed) is out of this module, so the insert
         is observed here instead of in the caller;
      2. invalidates the subscription lookup cache whenever a write statement
         touches subscription / contractor_account — subscription changes land in
         those tables (subscriptions.py), so a cached "buy" lookup never lingers.
    Note: statements executed directly through conn.cursor() bypass this wrapper
    (none in this codebase today); the TTL backstop covers that gap."""

    def execute(self, sql, parameters=()):
        sql_text = str(sql)
        if _SUBSCRIPTION_WRITE_RE.match(sql_text):
            _invalidate_subscription_cache()
        cursor = super().execute(sql, parameters)
        self._append_normalized_name_if_lead_insert(sql_text, parameters, cursor)
        return cursor

    def _append_normalized_name_if_lead_insert(self, sql_text: str, parameters, cursor) -> None:
        """Persist the dedup normalization columns for newly inserted lead rows."""
        m = _LEAD_INSERT_COLS_RE.match(sql_text)
        if not m:
            return
        cols = [c.strip().strip('"[]`') for c in m.group(1).split(",")]
        try:
            col_idx = cols.index("lead_data")
        except ValueError:
            return
        # Parameters bind positionally to the '?' placeholders in the VALUES
        # clause; literals can sit between placeholders, so map the lead_data
        # COLUMN to its placeholder ordinal, not to a raw column index.
        param_idx = _value_placeholder_ordinal(sql_text, m.end(), col_idx)
        if param_idx is None:
            return
        if not isinstance(parameters, (list, tuple)) or param_idx >= len(parameters):
            return  # named-parameter form: placeholders are not positional
        if not cursor.lastrowid:
            return  # INSERT OR IGNORE conflicted — nothing to normalize
        norm = _normalize_lead_name_for_dedup(parameters[param_idx])
        if norm is None:
            return
        name_key, last_key = norm
        try:
            super().execute(
                "UPDATE lead SET normalized_name = ?, normalized_last_name = ? "
                "WHERE rowid = ? AND normalized_name IS NULL",
                (name_key, last_key, cursor.lastrowid),
            )
        except Exception:
            logger.debug("Failed to backfill normalized_name on lead insert", exc_info=True)


def _value_placeholder_ordinal(sql_text: str, values_start: int, col_idx: int) -> Optional[int]:
    """Return the parameter index bound to the column `col_idx` of a single-row
    INSERT ... VALUES clause: split the VALUES entries on top-level commas
    (string literals, quoted identifiers, parenthesised expressions and comments
    are respected), then return the ordinal of that entry among the '?'
    placeholders — placeholders bind positionally, so the nth '?' is parameter n.

    Mixed literal/placeholder VALUES forms such as
    "(?, ?, 'roofing', ?, 'new', datetime('now'))" then map 'lead_data'
    (column 3) to parameter 2, exactly like SQLite binds it."""
    entries = []
    n = len(sql_text)
    i = values_start
    while i < n and sql_text[i].isspace():
        i += 1
    # VALUES entries are wrapped in an outer pair of parentheses (single-row form);
    # split INSIDE them, on top-level commas only.
    if i < n and sql_text[i] == "(":
        i += 1
    start = i
    depth = 0
    in_sq = in_dq = in_bc = False
    while i < n:
        ch = sql_text[i]
        if in_sq:
            if ch == "'":
                if i + 1 < n and sql_text[i + 1] == "'":
                    i += 2
                    continue
                in_sq = False
        elif in_dq or in_bc:
            if ch == ("\"" if in_dq else "`"):
                in_dq = in_bc = False
        elif ch == "'":
            in_sq = True
        elif ch == "\"":
            in_dq = True
        elif ch == "`":
            in_bc = True
        elif ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth < 0:  # closing the outer VALUES paren
                entries.append(sql_text[start:i])
                break
        elif ch == "," and depth == 0:
            entries.append(sql_text[start:i])
            start = i + 1
        elif ch == "-" and sql_text.startswith("--", i):
            j = sql_text.find("\n", i)
            i = n if j < 0 else j + 1
            start = i
            continue
        elif ch == "/" and sql_text.startswith("/*", i):
            j = sql_text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            start = i
            continue
        i += 1
    else:
        entries.append(sql_text[start:n])

    if col_idx >= len(entries):
        return None
    ordinal = 0
    for k, entry in enumerate(entries):
        if entry.strip() == "?":
            if k == col_idx:
                return ordinal
            ordinal += 1
    return None


def _invalidate_subscription_cache() -> None:
    """Drop every cached subscription lookup (cheap: billing writes are rare)."""
    with _SUBSCRIPTION_CACHE_LOCK:
        _SUBSCRIPTION_CACHE.clear()


def invalidate_subscription_cache() -> None:
    """Public invalidation entry point (tests / explicit callers)."""
    _invalidate_subscription_cache()


def get_contractor_subscription_cached(phone_or_id: str, ttl: int = None) -> Optional[tuple]:
    """Cached (contractor_id, tier) for a phone number / contractor id — replaces the
    JOIN query that the app.py intent=='buy' path used to run on EVERY message.

    Cache keyed by the lookup key; TTL defaults to SUBSCRIPTION_CACHE_TTL (1h) and
    is configurable via T2B_SUBSCRIPTION_CACHE_TTL. Entries (including cached
    misses) are invalidated automatically whenever a subscription /
    contractor_account write statement goes through a state_store connection
    (_CacheAwareConn) or via invalidate_subscription_cache(). Returns a tuple
    (contractor_id, tier) or None — mirrors the old call-site shape."""
    key = str(phone_or_id or "").strip()
    if not key:
        return None
    ttl = SUBSCRIPTION_CACHE_TTL if ttl is None else ttl
    now = time.time()
    with _SUBSCRIPTION_CACHE_LOCK:
        hit = _SUBSCRIPTION_CACHE.get(key)
        if hit is not None and (now - hit[2]) < ttl:
            return (hit[0], hit[1]) if hit[0] is not None else None
    conn = _get_conn()
    try:
        row = conn.execute(
            "SELECT c.contractor_id, s.tier FROM contractor_account c "
            "JOIN subscription s ON c.contractor_id = s.tenant_id "
            "WHERE (c.phone = ? OR c.contractor_id = ?) AND s.status = 'active'",
            (key, key)
        ).fetchone()
    except Exception as e:
        logger.error(f"Subscription lookup failed for {key}: {e}")
        return None
    with _SUBSCRIPTION_CACHE_LOCK:
        _SUBSCRIPTION_CACHE[key] = (row[0], row[1], now) if row else (None, None, now)
    return (row[0], row[1]) if row else None


def _lead_name_from_data(data: Dict[str, Any]) -> str:
    """Name extraction shared by the dedup scorer and the persisted normalization
    columns — keeps the pre-filter exactly aligned with the scoring loop."""
    return (data.get("name") or f"{data.get('first_name', '')} {data.get('last_name', '')}").strip()


def _dedup_canonical_tokens(name_text: str) -> List[str]:
    """Lowercase \\w+ tokens with nickname canonicalization.

    Shares one definition with the scorer (see name_normalize) so the persisted
    pre-filter key and the fuzzy comparison can never disagree — 'bob smith'
    canonicalizes to 'robert smith' on both sides.
    """
    from name_normalize import canonical_tokens
    return canonical_tokens(name_text)


def _normalize_lead_name_for_dedup(lead_data_json) -> Optional[tuple]:
    """Compute (sorted_token_key, last_token) for a lead_data blob. Returns None
    when the blob is unusable (invalid JSON / no name) — rows are then skipped by
    the scorer too (it load()s inside try/except today)."""
    try:
        data = json.loads(lead_data_json or "{}") if not isinstance(lead_data_json, dict) else lead_data_json
        tokens = sorted(_dedup_canonical_tokens(_lead_name_from_data(data)))
    except Exception:
        return None
    if not tokens:
        return ("", "")
    return (" ".join(tokens), tokens[-1])


def backfill_dedup_columns(conn: sqlite3.Connection = None) -> int:
    """Batched backfill of the dedup pre-filter columns for rows created before the
    columns existed (old DBs — see also migrate_state v8). Idempotent, bounded by
    the NULL guard, and only UPDATEs normalized_name (never destroys lead_data).
    Called automatically from the first _get_conn() (once per process) and
    explicitly from migrate_state v8."""
    if conn is None:
        conn = _get_conn()
    total = 0
    try:
        while True:
            rows = conn.execute(
                "SELECT rowid, lead_data FROM lead "
                "WHERE normalized_name IS NULL AND lead_data IS NOT NULL LIMIT 1000"
            ).fetchall()
            if not rows:
                break
            for rowid, lead_data in rows:
                norm = _normalize_lead_name_for_dedup(lead_data)
                if norm is None:
                    # unusable blob: mark normalized so the NEXT batch advances
                    norm = ("", "")
                conn.execute(
                    "UPDATE lead SET normalized_name = ?, normalized_last_name = ? WHERE rowid = ?",
                    (norm[0], norm[1], rowid),
                )
            conn.commit()
            total += len(rows)
    except Exception as e:
        logger.error(f"dedup column backfill failed: {e}")
    if total:
        logger.info(f"Backfilled dedup columns for {total} existing lead rows")
    return total


def _maybe_backfill_dedup_columns(conn: sqlite3.Connection) -> None:
    """Once-per-process automatic backfill hook, wired into _get_conn()."""
    global _dedup_backfill_done
    with _dedup_backfill_lock:
        if _dedup_backfill_done:
            return
        _dedup_backfill_done = True
    try:
        backfill_dedup_columns(conn)
    except Exception as e:
        logger.error(f"dedup column backfill failed: {e}")


def _checkpoint_wal() -> None:
    """Perform passive WAL checkpoint without blocking active readers.
    Regularly scheduled checkpointing stays PASSIVE only — oversized WAL files
    are handled by the separate _maybe_trim_wal() step (WAL_MAX_FRAMES gate)."""
    try:
        conn = _get_conn()
        conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
        logger.debug("Passive WAL checkpoint completed")
    except Exception as e:
        logger.error(f"WAL checkpoint failed: {e}")


def _maybe_trim_wal() -> None:
    """Bounded WAL reclamation: after the regular passive checkpoint, if the WAL
    still holds more than WAL_MAX_FRAMES frames (a long-lived process can keep a
    big WAL alive because wal_autocheckpoint only bounds growth inside a single
    connection), run a truncating checkpoint to reclaim disk. TRUNCATE refuses
    (SQLITE_BUSY) while readers are active — caught here and retried next cycle;
    it never blocks read requests because maintenance runs on the daemon thread."""
    try:
        conn = _get_conn()
        busy, log_frames, checkpointed = conn.execute("PRAGMA wal_checkpoint(PASSIVE);").fetchone()
        if log_frames > WAL_MAX_FRAMES:
            logger.info(f"WAL at {log_frames} frames (> {WAL_MAX_FRAMES}); truncating checkpoint")
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        else:
            logger.debug(f"WAL after passive checkpoint: {log_frames} frames (<= {WAL_MAX_FRAMES})")
    except Exception as e:
        logger.error(f"WAL trim failed: {e}")


def cleanup_old_processed_events(days: int = None) -> int:
    """TTL purge of processed_events rows older than `days` (default
    PROCESSED_EVENTS_RETENTION_DAYS / T2B_PROCESSED_EVENTS_RETENTION_DAYS, 30d).
    DELETE-only (no VACUUM) and amortized — invoked from the checkpoint thread,
    never per message. Old rows can be reprocessed if a webhook replays after TTL;
    that is the accepted trade-off for a bounded idempotency table."""
    days = PROCESSED_EVENTS_RETENTION_DAYS if days is None else days
    try:
        conn = _get_conn()
        cur = conn.execute("DELETE FROM processed_events WHERE processed_at < ?", (time.time() - days * 86400,))
        conn.commit()
        return cur.rowcount
    except Exception as e:
        logger.error(f"processed_events cleanup failed: {e}")
        return 0


def _maybe_cleanup_processed_events() -> None:
    """Hook called once per checkpoint-thread cycle (every 300s) — the thread
    cadence amortizes the purge; never invoked per message."""
    purged = cleanup_old_processed_events()
    if purged:
        logger.info(f"Purged {purged} stale processed_events rows")


def _set_sqlite_sync_mode(mode: str) -> None:
    """Apply a sync mode override to future connections (test hook)."""
    global _SQLITE_SYNC_MODE
    with _SQLITE_SYNC_MODE_LOCK:
        _SQLITE_SYNC_MODE = mode


def _sqlite_sync_mode() -> str:
    """Resolve the synchronous PRAGMA value: T2B_SQLITE_SYNC=full|normal|off,
    default 'normal'.

    Crash-safety vs latency trade-off (kept NORMAL by default):
      - normal (default): with WAL, the DB file is only fsynced at checkpoint
        time; a power loss can lose the most recent committed transactions that
        hadn't been checkpointed yet, but the database stays consistent. Fast.
      - full: fsync every commit — a power loss loses nothing that was committed.
        Slowest; pick for correctness-sensitive deployments.
      - off: no fsync at all; fastest, but WAL + synchronous=OFF risks corruption
        after a power loss. Experimental, opt-in only.
    """
    global _SQLITE_SYNC_MODE
    with _SQLITE_SYNC_MODE_LOCK:
        if _SQLITE_SYNC_MODE is not None:
            return _SQLITE_SYNC_MODE
        raw = (os.environ.get("T2B_SQLITE_SYNC") or "").strip().lower()
        if not raw:
            try:  # config.Settings also reads .env; lazy import keeps state_store standalone
                from config import settings
                raw = (getattr(settings, "sqlite_sync_mode", "") or "").strip().lower()
            except Exception:
                raw = ""
        if raw not in ("full", "normal", "off"):
            if raw:
                logger.warning(f"Invalid T2B_SQLITE_SYNC='{raw}', falling back to 'normal'")
            raw = "normal"
        _SQLITE_SYNC_MODE = raw
        logger.info(f"SQLite synchronous mode: {_SQLITE_SYNC_MODE}")
        return _SQLITE_SYNC_MODE


def backup_db(backup_path: str) -> None:
    """Create an online backup of the SQLite database with full truncate checkpoint."""
    conn = _get_conn()
    conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
    dest = sqlite3.connect(backup_path)
    with dest:
        conn.backup(dest)
    dest.close()
    logger.info(f"Database backed up successfully to {backup_path}")


def _start_checkpoint_thread() -> None:
    """Start a daemon thread that checkpoints the WAL every 5 minutes."""
    global _checkpoint_thread_started
    with _checkpoint_lock:
        if _checkpoint_thread_started:
            return
        _checkpoint_thread_started = True

    def _run() -> None:
        while True:
            time.sleep(300)  # 5 minutes
            _checkpoint_wal()
            _maybe_trim_wal()
            _maybe_cleanup_processed_events()

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    logger.info("WAL checkpoint background thread started (every 300s + WAL trim + processed_events TTL purge)")


def _get_conn() -> sqlite3.Connection:
    """Thread-local connection with Write-Ahead Logging for concurrent reads."""
    if not hasattr(_local, "conn") or _local.conn is None:
        conn = sqlite3.connect(DB_FILE, check_same_thread=False, factory=_CacheAwareConn)
        conn.execute("PRAGMA journal_mode=WAL;")
        # synchronous mode: T2B_SQLITE_SYNC=full|normal|off (default NORMAL — see _sqlite_sync_mode)
        conn.execute(f"PRAGMA synchronous={_sqlite_sync_mode()};")
        # auto-checkpoint the WAL every N pages so it cannot grow unbounded
        conn.execute(f"PRAGMA wal_autocheckpoint={WAL_AUTOCHECKPOINT_PAGES};")
        conn.execute("PRAGMA busy_timeout=5000;")  # 5-second busy timeout
        conn.execute(
            """CREATE TABLE IF NOT EXISTS schema_version (
                version INTEGER PRIMARY KEY,
                applied_at TEXT DEFAULT (datetime('now'))
            )"""
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS user_state (
                channel_key TEXT PRIMARY KEY,
                channel TEXT DEFAULT 'sms',
                user_number TEXT,
                state_json TEXT NOT NULL,
                updated_at TEXT DEFAULT (datetime('now'))
            )"""
        )
        # Migrate columns if existing table missing channel/channel_key
        cols = [r[1] for r in conn.execute("PRAGMA table_info(user_state)").fetchall()]
        if 'channel' not in cols:
            conn.execute("ALTER TABLE user_state ADD COLUMN channel TEXT DEFAULT 'sms'")
        if 'channel_key' not in cols:
            conn.execute("ALTER TABLE user_state ADD COLUMN channel_key TEXT")
            conn.execute("UPDATE user_state SET channel_key = user_number WHERE channel_key IS NULL")
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_state_updated_at ON user_state(updated_at)"
        )
        conn.execute(
            """CREATE TABLE IF NOT EXISTS processed_events (
                event_id TEXT PRIMARY KEY,
                source TEXT,
                processed_at REAL
            )"""
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_processed_events_processed_at ON processed_events(processed_at)"
        )
        conn.commit()
        _ensure_outbound_table(conn)
        _ensure_tenant_tables(conn)
        _maybe_backfill_dedup_columns(conn)
        _local.conn = conn
        logger.info(f"Database connection established (file: {DB_FILE})")
        _start_checkpoint_thread()
    return _local.conn


def cleanup_connections():
    """Call this on app shutdown to close thread-local connections and checkpoint WAL."""
    if hasattr(_local, "conn") and _local.conn:
        try:
            _local.conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
            _local.conn.close()
            logger.info("Closed thread-local SQLite connection.")
        except Exception as e:
            logger.error(f"Error closing SQLite connection: {e}")
        _local.conn = None

def load_state() -> dict:
    """Load all user state from SQLite."""
    try:
        conn = _get_conn()
        cols = [r[1] for r in conn.execute("PRAGMA table_info(user_state)").fetchall()]
        key_col = "channel_key" if "channel_key" in cols else "user_number"
        cursor = conn.execute(f"SELECT COALESCE({key_col}, user_number), state_json FROM user_state")
        result = {row[0]: json.loads(row[1]) for row in cursor.fetchall() if row[0]}
        logger.info(f"Loaded persistent state for {len(result)} users from SQLite.")
        return result
    except Exception as e:
        logger.error(f"Error loading state from SQLite: {e}")
        return {}


def get_user_state(channel_key: str, channel: str = "sms") -> dict:
    """Load a single user's state via indexed primary-key lookup."""
    try:
        conn = _get_conn()
        cursor = conn.execute(
            "SELECT state_json FROM user_state WHERE channel_key = ? OR user_number = ?",
            (channel_key, channel_key)
        )
        row = cursor.fetchone()
        return json.loads(row[0]) if row else {}
    except Exception as e:
        logger.error(f"Error loading state for {channel_key}: {e}")
        return {}


def save_user_state(channel_key: str, user_data: dict, channel: str = "sms") -> None:
    """Save a single user's state without rewriting the entire table.
    
    Uses BEGIN IMMEDIATE to reserve the write lock upfront, preventing
    SQLITE_BUSY under concurrent writes from multiple threads.
    """
    conn = None
    try:
        conn = _get_conn()
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT OR REPLACE INTO user_state (channel_key, channel, user_number, state_json, updated_at) "
            "VALUES (?, ?, ?, ?, datetime('now'))",
            (channel_key, channel, channel_key, json.dumps(user_data))
        )
        conn.commit()
        logger.info(f"Persisted state for user {channel_key} to SQLite.")
    except Exception as e:
        logger.error(f"Error saving state for {channel_key}: {e}")
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass


def save_state(state: dict):
    """Save all user state to SQLite (transaction-safe)."""
    conn = None
    try:
        conn = _get_conn()
        # Use IMMEDIATE to acquire exclusive lock immediately for writes
        conn.execute("BEGIN IMMEDIATE;")
        
        for user_number, user_data in state.items():
            conn.execute(
                "INSERT OR REPLACE INTO user_state (channel_key, channel, user_number, state_json, updated_at) "
                "VALUES (?, 'sms', ?, ?, datetime('now'))",
                (user_number, user_number, json.dumps(user_data))
            )
        
        conn.commit()
        logger.info(f"Persisted state for {len(state)} users to SQLite.")
    except Exception as e:
        logger.error(f"Error saving state to SQLite: {e}")
        if conn:
            conn.rollback()


def check_and_record_event(event_id: str, source: str, conn: sqlite3.Connection = None) -> bool:
    """Idempotency check: insert event_id into processed_events table.
    Returns True if event is NEW and recorded. Returns False if duplicate.
    Fails closed / raises on database error rather than silently masking errors.
    """
    if not event_id:
        return False
    if conn is None:
        conn = _get_conn()
    try:
        cursor = conn.execute(
            "INSERT OR IGNORE INTO processed_events (event_id, source, processed_at) VALUES (?, ?, ?)",
            (event_id, source, time.time())
        )
        conn.commit()
        return cursor.rowcount > 0
    except Exception as e:
        logger.error(f"Error recording event {event_id}: {e}")
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
        raise


def release_processed_event(event_id: str, source: str, conn: sqlite3.Connection = None) -> bool:
    """Undo an idempotency record so the event can be retried.

    REL-01: the Stripe webhook records the event as processed BEFORE the credit
    write. If that write fails and we still return 200, the idempotency row
    closes the only recovery path — Stripe believes the event was handled and
    never retries, so the paid event is silently lost. Callers that fail their
    side effect must release the row and return a non-2xx so the upstream
    (Stripe) retries. Returns True if a row was removed.
    """
    if not event_id:
        return False
    if conn is None:
        conn = _get_conn()
    try:
        cursor = conn.execute(
            "DELETE FROM processed_events WHERE event_id = ? AND source = ?",
            (event_id, source)
        )
        conn.commit()
        return cursor.rowcount > 0
    except Exception as e:
        logger.error(f"Error releasing event {event_id}: {e}")
        if conn:
            try:
                conn.rollback()
            except Exception:
                pass
        raise


def apply_payment_credit(contractor_id: str, credits: int = 1, lead_id: str = "", conn: sqlite3.Connection = None) -> dict:
    """Apply a confirmed payment: credit the contractor account and optionally unlock a lead.

    Atomic via BEGIN IMMEDIATE (single write lock, no partial state). Returns:
    {"credited": bool, "balance": int|None, "unlocked": bool, "error": str|None}
    """
    if conn is None:
        conn = _get_conn()
    try:
        conn.execute("BEGIN IMMEDIATE")
        cur = conn.execute(
            "UPDATE contractor_account SET credit_balance = credit_balance + ? WHERE contractor_id = ?",
            (credits, contractor_id)
        )
        credited = cur.rowcount > 0
        balance = None
        if credited:
            row = conn.execute(
                "SELECT credit_balance FROM contractor_account WHERE contractor_id = ?",
                (contractor_id,)
            ).fetchone()
            balance = row[0] if row else None
        unlocked = False
        if lead_id:
            cur2 = conn.execute("UPDATE lead SET is_unlocked = 1 WHERE lead_id = ?", (lead_id,))
            unlocked = cur2.rowcount > 0
        conn.commit()
        logger.info(f"Payment applied: contractor={contractor_id} +{credits} credits (balance={balance}), lead_unlocked={unlocked}")
        return {"credited": credited, "balance": balance, "unlocked": unlocked, "error": None}
    except Exception as e:
        logger.error(f"Error applying payment credit for {contractor_id}: {e}")
        try:
            conn.rollback()
        except Exception:
            pass
        return {"credited": False, "balance": None, "unlocked": False, "error": str(e)}


LEAD_TOKEN_REGEX = re.compile(r"^[A-Za-z0-9_-]{16,64}$")


def mint_lead_token() -> str:
    """Mint a cryptographically secure 32-char token for deep linking."""
    return secrets.token_urlsafe(24)


def upgrade_lead_to_telegram(lead_token: str, chat_id: str) -> bool:
    """Upgrade lead key from lead_token to Telegram chat_id via EXACT match on lead_token column."""
    if not lead_token or not LEAD_TOKEN_REGEX.match(lead_token):
        logger.warning(f"Invalid lead_token format for telegram upgrade: {lead_token}")
        return False

    conn = _get_conn()
    try:
        with conn:
            lead = conn.execute(
                "SELECT lead_id, tenant_id FROM lead WHERE lead_token = ?",
                (lead_token,)
            ).fetchone()
            if not lead:
                logger.warning(f"No lead found with exact lead_token: {lead_token}")
                return False

            lead_id, tenant_id = lead
            conn.execute(
                "UPDATE user_state SET channel = 'telegram', channel_key = ? WHERE channel_key = ?",
                (chat_id, lead_id)
            )
            logger.info(f"Upgraded lead {lead_id} to Telegram chat {chat_id} via exact lead_token match")
            return True
    except Exception as e:
        logger.error(f"Error upgrading lead to telegram: {e}")
        return False


def record_optout(channel: str, channel_key: str, evidence: str, actor_ip: str = "127.0.0.1", conn: sqlite3.Connection = None) -> None:
    """Record an opt-out event in optout_ledger and mark lead as opted out."""
    if conn is None:
        conn = _get_conn()
    now = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with conn:
        # Update matching leads (by phone in lead_data, channel_key, or lead_id)
        conn.execute(
            "UPDATE lead SET optout_at = ?, optout_evidence = ? "
            "WHERE json_extract(lead_data, '$.phone') = ? OR lead_id = ?",
            (now, evidence, channel_key, channel_key)
        )
        ledger_id = f"opt_{secrets.token_hex(6)}"
        conn.execute(
            "INSERT INTO optout_ledger (ledger_id, phone, action, ts, evidence, actor_ip) "
            "VALUES (?, ?, 'opt_out', ?, ?, ?)",
            (ledger_id, channel_key, now, evidence, actor_ip)
        )
        check_and_record_event(f"optout_{ledger_id}", "stop_optout", conn=conn)
    logger.info(f"Recorded opt-out for {channel_key} via {channel}")


def is_opted_out(phone: str, conn: sqlite3.Connection = None) -> bool:
    """Check if a phone number or user key has opted out."""
    if not phone:
        return False
    if conn is None:
        conn = _get_conn()
    row = conn.execute(
        "SELECT 1 FROM optout_ledger WHERE phone = ? LIMIT 1",
        (phone,)
    ).fetchone()
    if row:
        return True
    row_lead = conn.execute(
        "SELECT 1 FROM lead WHERE (json_extract(lead_data, '$.phone') = ? OR lead_id = ?) AND optout_at IS NOT NULL LIMIT 1",
        (phone, phone)
    ).fetchone()
    return bool(row_lead)


def _ensure_outbound_table(conn: sqlite3.Connection = None) -> None:
    """Create the outbound_messages table if it doesn't exist."""
    if conn is None:
        conn = _get_conn()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS outbound_messages ("
        "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "  turn_id TEXT,"
        "  channel TEXT DEFAULT 'sms',"
        "  user_number TEXT NOT NULL,"
        "  incoming_msg TEXT,"
        "  body TEXT DEFAULT '',"
        "  created_at TEXT DEFAULT (datetime('now')),"
        "  started_at REAL,"
        "  sent_at TEXT,"
        "  status TEXT DEFAULT 'pending',"
        "  retry_count INTEGER DEFAULT 0,"
        "  error_message TEXT,"
        "  worker_pid INTEGER"
        ")"
    )
    cols = [r[1] for r in conn.execute("PRAGMA table_info(outbound_messages)").fetchall()]
    if "turn_id" not in cols:
        conn.execute("ALTER TABLE outbound_messages ADD COLUMN turn_id TEXT")
    if "channel" not in cols:
        conn.execute("ALTER TABLE outbound_messages ADD COLUMN channel TEXT DEFAULT 'sms'")
    if "incoming_msg" not in cols:
        conn.execute("ALTER TABLE outbound_messages ADD COLUMN incoming_msg TEXT")
    if "started_at" not in cols:
        conn.execute("ALTER TABLE outbound_messages ADD COLUMN started_at REAL")
    if "worker_pid" not in cols:
        conn.execute("ALTER TABLE outbound_messages ADD COLUMN worker_pid INTEGER")
    if "next_attempt_at" not in cols:
        # When a send is deferred (TCPA quiet hours) or fails, the message must come
        # back later rather than be dropped. This is the time it becomes eligible again.
        conn.execute("ALTER TABLE outbound_messages ADD COLUMN next_attempt_at REAL")

    # ── Migrate the legacy `body NOT NULL` constraint ────────────────────────────
    # An earlier revision declared `body TEXT NOT NULL` with no default. The CREATE
    # above is correct, but `CREATE TABLE IF NOT EXISTS` cannot change a table that
    # already exists — so every database created before that fix kept the old
    # constraint, and because worker.enqueue_inbound_turn inserts the deep-pipeline
    # turn with INSERT OR IGNORE and no body, the insert violated NOT NULL and was
    # discarded WITHOUT an error. The Layer-2 ack still went out, so a lead got one
    # canned message and never a reply: measured on a live database, 350/350 rows
    # were acks and ZERO were turns.
    #
    # A fresh database never had the constraint, which is exactly why the whole
    # suite passed while production was dead. SQLite cannot drop a NOT NULL, so
    # rebuild the table and carry the rows across.
    cols_info = {r[1]: r for r in conn.execute("PRAGMA table_info(outbound_messages)").fetchall()}
    body_col = cols_info.get("body")
    if body_col and body_col[3] == 1:  # notnull flag
        logger.info("Migrating outbound_messages: dropping the legacy NOT NULL on body")
        conn.execute("ALTER TABLE outbound_messages RENAME TO outbound_messages_legacy_notnull")
        conn.execute(
            "CREATE TABLE outbound_messages ("
            "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
            "  turn_id TEXT,"
            "  channel TEXT DEFAULT 'sms',"
            "  user_number TEXT NOT NULL,"
            "  incoming_msg TEXT,"
            "  body TEXT DEFAULT '',"
            "  created_at TEXT DEFAULT (datetime('now')),"
            "  started_at REAL,"
            "  sent_at TEXT,"
            "  status TEXT DEFAULT 'pending',"
            "  retry_count INTEGER DEFAULT 0,"
            "  error_message TEXT,"
            "  worker_pid INTEGER,"
            "  next_attempt_at REAL"
            ")"
        )
        carry = [c for c in cols_info if c != "id"]
        col_list = ", ".join(carry)
        conn.execute(
            f"INSERT INTO outbound_messages ({col_list}) SELECT {col_list} FROM outbound_messages_legacy_notnull"
        )
        conn.execute("DROP TABLE outbound_messages_legacy_notnull")
        migrated = conn.execute("SELECT COUNT(*) FROM outbound_messages").fetchone()[0]
        logger.info(f"outbound_messages migrated; {migrated} rows carried across")

    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_outbound_turn_id ON outbound_messages(turn_id) WHERE turn_id IS NOT NULL")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_outbound_status ON outbound_messages(status)")
    conn.commit()


def enqueue_outbound_message(user_number: str, body: str) -> int:
    """Add a message to the outbound queue for reliable delivery."""
    _ensure_outbound_table()
    conn = _get_conn()
    cursor = conn.execute(
        "INSERT INTO outbound_messages (user_number, body) VALUES (?, ?)",
        (user_number, body)
    )
    conn.commit()
    message_id = cursor.lastrowid
    logger.info(f"Enqueued outbound message {message_id} for {user_number}")
    return message_id


def get_pending_messages(limit: int = 10) -> list:
    """Get pending outbound messages oldest-first."""
    _ensure_outbound_table()
    conn = _get_conn()
    cursor = conn.execute(
        "SELECT id, user_number, body, retry_count FROM outbound_messages "
        "WHERE status = 'pending' ORDER BY created_at ASC LIMIT ?",
        (limit,)
    )
    return [{"id": row[0], "user_number": row[1], "body": row[2], "retry_count": row[3]} for row in cursor.fetchall()]


def mark_message_sent(message_id: int) -> None:
    """Mark an outbound message as successfully sent."""
    conn = _get_conn()
    conn.execute(
        "UPDATE outbound_messages SET status = 'sent', sent_at = datetime('now') WHERE id = ?",
        (message_id,)
    )
    conn.commit()


def mark_message_failed(message_id: int, error: str) -> None:
    """Mark an outbound message as failed, incrementing retry count."""
    conn = _get_conn()
    conn.execute(
        "UPDATE outbound_messages SET retry_count = retry_count + 1, error_message = ? WHERE id = ?",
        (error, message_id)
    )
    conn.commit()


# === MULTI-TENANT SCHEMA EXPANSION ===

def _ensure_tenant_tables(conn: sqlite3.Connection = None) -> None:
    """Create multi-tenant tables: tenant, lead, subscription, referral, audit_log."""
    if conn is None:
        conn = _get_conn()
    
    conn.execute(
        "CREATE TABLE IF NOT EXISTS tenant ("
        "  tenant_id TEXT PRIMARY KEY,"
        "  business_name TEXT,"
        "  vertical TEXT,"
        "  industry_category TEXT,"
        "  created_at TEXT DEFAULT (datetime('now')),"
        "  subscription_tier TEXT DEFAULT 'free'"
        ")"
    )
    
    conn.execute(
        "CREATE TABLE IF NOT EXISTS lead ("
        "  lead_id TEXT PRIMARY KEY,"
        "  tenant_id TEXT,"
        "  vertical TEXT,"
        "  lead_data TEXT,"
        "  quality_score REAL DEFAULT 0.0,"
        "  status TEXT DEFAULT 'new',"
        "  price_tier TEXT DEFAULT 'standard',"
        "  created_at TEXT DEFAULT (datetime('now')),"
        "  FOREIGN KEY (tenant_id) REFERENCES tenant(tenant_id)"
        ")"
    )
    
    conn.execute(
        "CREATE TABLE IF NOT EXISTS subscription ("
        "  subscription_id TEXT PRIMARY KEY,"
        "  tenant_id TEXT,"
        "  tier TEXT DEFAULT 'free',"
        "  monthly_limit INTEGER DEFAULT 0,"
        "  monthly_used INTEGER DEFAULT 0,"
        "  price_cents INTEGER DEFAULT 0,"
        "  renewal_date TEXT,"
        "  status TEXT DEFAULT 'active',"
        "  stripe_subscription_id TEXT,"
        "  FOREIGN KEY (tenant_id) REFERENCES tenant(tenant_id)"
        ")"
    )
    
    conn.execute(
        "CREATE TABLE IF NOT EXISTS referral ("
        "  referral_id TEXT PRIMARY KEY,"
        "  referrer_tenant_id TEXT,"
        "  referee_tenant_id TEXT,"
        "  referral_code TEXT UNIQUE,"
        "  discount_pct REAL DEFAULT 15.0,"
        "  claimed_at TEXT,"
        "  used_at TEXT,"
        "  discount_value_cents INTEGER DEFAULT 0,"
        "  FOREIGN KEY (referrer_tenant_id) REFERENCES tenant(tenant_id),"
        "  FOREIGN KEY (referee_tenant_id) REFERENCES tenant(tenant_id)"
        ")"
    )
    
    conn.execute(
        "CREATE TABLE IF NOT EXISTS audit_log ("
        "  log_id TEXT PRIMARY KEY,"
        "  tenant_id TEXT,"
        "  action TEXT,"
        "  amount_cents INTEGER DEFAULT 0,"
        "  notes TEXT,"
        "  created_at TEXT DEFAULT (datetime('now')),"
        "  FOREIGN KEY (tenant_id) REFERENCES tenant(tenant_id)"
        ")"
    )
    
    conn.execute(
        "CREATE TABLE IF NOT EXISTS contractor_account ("
        "  contractor_id TEXT PRIMARY KEY,"
        "  email TEXT UNIQUE,"
        "  password_hash TEXT,"
        "  phone TEXT,"
        "  business_name TEXT,"
        "  credit_balance INTEGER DEFAULT 3,"
        "  role TEXT NOT NULL DEFAULT 'contractor',"
        "  session_epoch INTEGER NOT NULL DEFAULT 0,"
        "  created_at TEXT DEFAULT (datetime('now'))"
        ")"
    )

    cacct_cols = [r[1] for r in conn.execute("PRAGMA table_info(contractor_account)").fetchall()]
    if "role" not in cacct_cols:
        conn.execute("ALTER TABLE contractor_account ADD COLUMN role TEXT NOT NULL DEFAULT 'contractor'")
    if "session_epoch" not in cacct_cols:
        conn.execute("ALTER TABLE contractor_account ADD COLUMN session_epoch INTEGER NOT NULL DEFAULT 0")

    lead_cols = [r[1] for r in conn.execute("PRAGMA table_info(lead)").fetchall()]
    if "is_unlocked" not in lead_cols:
        conn.execute("ALTER TABLE lead ADD COLUMN is_unlocked INTEGER DEFAULT 0")
    if "contractor_id" not in lead_cols:
        conn.execute("ALTER TABLE lead ADD COLUMN contractor_id TEXT")
        conn.execute("UPDATE lead SET contractor_id = tenant_id WHERE contractor_id IS NULL")
    if "lead_token" not in lead_cols:
        conn.execute("ALTER TABLE lead ADD COLUMN lead_token TEXT")
    if "consent_at" not in lead_cols:
        conn.execute("ALTER TABLE lead ADD COLUMN consent_at TEXT")
    if "consent_source" not in lead_cols:
        conn.execute("ALTER TABLE lead ADD COLUMN consent_source TEXT")
    if "optout_at" not in lead_cols:
        conn.execute("ALTER TABLE lead ADD COLUMN optout_at TEXT")
    if "optout_evidence" not in lead_cols:
        conn.execute("ALTER TABLE lead ADD COLUMN optout_evidence TEXT")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_lead_token ON lead(lead_token) WHERE lead_token IS NOT NULL")

    # TCPA optout_ledger and consent_record tables
    conn.execute(
        "CREATE TABLE IF NOT EXISTS optout_ledger ("
        "  ledger_id TEXT PRIMARY KEY,"
        "  phone TEXT NOT NULL,"
        "  action TEXT NOT NULL,"
        "  ts TEXT NOT NULL,"
        "  evidence TEXT,"
        "  actor_ip TEXT"
        ")"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_optout_phone ON optout_ledger(phone)")

    conn.execute(
        "CREATE TABLE IF NOT EXISTS consent_record ("
        "  consent_id TEXT PRIMARY KEY,"
        "  phone TEXT NOT NULL,"
        "  checkbox_copy_hash TEXT NOT NULL,"
        "  consent_at TEXT NOT NULL,"
        "  ip TEXT,"
        "  user_agent TEXT"
        ")"
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_consent_phone ON consent_record(phone)")

    conn.execute("CREATE INDEX IF NOT EXISTS idx_user_state_user_number ON user_state(user_number)")

    # B6 schema additions on lead
    b6_lead_cols = [
        ("score", "INTEGER"),
        ("score_json", "TEXT"),
        ("score_version", "INTEGER DEFAULT 2"),
        ("extraction_json", "TEXT"),
        ("extraction_confidence", "REAL"),
        ("needs_human_review", "INTEGER DEFAULT 0"),
        ("phone_e164", "TEXT"),
        ("normalized_address", "TEXT"),
        ("first_contact_at", "TEXT"),
        ("last_contact_at", "TEXT"),
        ("is_returning", "INTEGER DEFAULT 0"),
        ("returning_turn_count", "INTEGER DEFAULT 0"),
        ("consent", "TEXT"),
        ("sequence_id", "TEXT"),
        ("sequence_state", "TEXT"),
        ("sequence_step", "INTEGER DEFAULT 0"),
        ("score_fallback_used", "INTEGER DEFAULT 0"),
        ("unlocked_at", "TEXT"),
        ("first_reply_at", "TEXT"),
    ]
    for col_name, col_type in b6_lead_cols:
        if col_name not in lead_cols:
            conn.execute(f"ALTER TABLE lead ADD COLUMN {col_name} {col_type}")

    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_lead_phone_e164 ON lead(phone_e164) WHERE phone_e164 IS NOT NULL")

    # Perf: dedup pre-filter columns — persisted normalized name (token-sorted,
    # lowercase, nickname-canonicalized — mirrors rapidfuzz token_sort_ratio input)
    # + last-token column so zip+e window scans reduce to an indexed prefix match.
    # COLLATE NOCASE so the LIKE optimization can use the B-tree index.
    prefilter_cols = [r[1] for r in conn.execute("PRAGMA table_info(lead)").fetchall()]
    if "normalized_name" not in prefilter_cols:
        conn.execute("ALTER TABLE lead ADD COLUMN normalized_name TEXT COLLATE NOCASE")
    if "normalized_last_name" not in prefilter_cols:
        conn.execute("ALTER TABLE lead ADD COLUMN normalized_last_name TEXT COLLATE NOCASE")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lead_normalized_name ON lead(normalized_name)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lead_normalized_last_name ON lead(normalized_last_name)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_lead_created_at ON lead(created_at)")

    # B6 new tables
    conn.execute(
        """CREATE TABLE IF NOT EXISTS conversation_turn (
            turn_id TEXT PRIMARY KEY,
            lead_id TEXT,
            channel TEXT,
            direction TEXT,
            content TEXT,
            intent TEXT,
            extraction_json TEXT,
            created_at TEXT DEFAULT (datetime('now'))
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_turn_lead ON conversation_turn(lead_id)")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS slot_store (
            slot_id TEXT PRIMARY KEY,
            lead_id TEXT,
            slot_name TEXT,
            slot_value TEXT,
            confidence REAL,
            evidence TEXT,
            updated_at TEXT DEFAULT (datetime('now'))
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_slot_lead ON slot_store(lead_id)")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS sequence_run (
            run_id TEXT PRIMARY KEY,
            lead_id TEXT,
            sequence_id TEXT,
            status TEXT,
            current_step INTEGER DEFAULT 0,
            started_at TEXT DEFAULT (datetime('now')),
            updated_at TEXT DEFAULT (datetime('now'))
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_seq_lead ON sequence_run(lead_id)")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS sequence_event (
            event_id TEXT PRIMARY KEY,
            run_id TEXT,
            step INTEGER,
            action TEXT,
            status TEXT,
            executed_at TEXT DEFAULT (datetime('now')),
            UNIQUE(run_id, step)
        )"""
    )

    conn.execute(
        """CREATE TABLE IF NOT EXISTS turn_metrics (
            turn_id TEXT PRIMARY KEY,
            lead_id TEXT,
            model TEXT,
            prompt_tokens INTEGER DEFAULT 0,
            completion_tokens INTEGER DEFAULT 0,
            cost REAL DEFAULT 0.0,
            latency_ms REAL DEFAULT 0.0,
            created_at TEXT DEFAULT (datetime('now'))
        )"""
    )

    # B9 Analytics & Monitoring tables
    conn.execute(
        """CREATE TABLE IF NOT EXISTS events (
            event_id TEXT PRIMARY KEY,
            tenant_id TEXT,
            event_name TEXT NOT NULL,
            ts TEXT DEFAULT (datetime('now')),
            props TEXT
        )"""
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_events_name_ts ON events(event_name, ts)")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_events_tenant ON events(tenant_id)")

    conn.execute(
        """CREATE TABLE IF NOT EXISTS daily_metrics (
            date TEXT,
            tenant_id TEXT,
            metrics_json TEXT,
            updated_at TEXT DEFAULT (datetime('now')),
            PRIMARY KEY (date, tenant_id)
        )"""
    )

    conn.execute(
        """CREATE TABLE IF NOT EXISTS experiments (
            key TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            status TEXT DEFAULT 'active',
            created_at TEXT DEFAULT (datetime('now'))
        )"""
    )

    conn.execute(
        """CREATE TABLE IF NOT EXISTS assignments (
            assignment_id TEXT PRIMARY KEY,
            phone_hash TEXT NOT NULL,
            experiment_key TEXT NOT NULL,
            variant TEXT NOT NULL,
            assigned_at TEXT DEFAULT (datetime('now')),
            expires_at TEXT NOT NULL,
            UNIQUE(phone_hash, experiment_key)
        )"""
    )

    conn.execute(
        """CREATE TABLE IF NOT EXISTS variant_config (
            experiment_key TEXT,
            variant TEXT,
            config_json TEXT,
            weight REAL DEFAULT 1.0,
            PRIMARY KEY (experiment_key, variant)
        )"""
    )

    sub_cols = [r[1] for r in conn.execute("PRAGMA table_info(subscription)").fetchall()]
    if "pending_downgrade_plan" not in sub_cols:
        conn.execute("ALTER TABLE subscription ADD COLUMN pending_downgrade_plan TEXT")

    audit_cols = [r[1] for r in conn.execute("PRAGMA table_info(audit_log)").fetchall()]
    if "delta_credits" not in audit_cols:
        conn.execute("ALTER TABLE audit_log ADD COLUMN delta_credits INTEGER DEFAULT 0")

    conn.commit()
    logger.info("Multi-tenant schema tables ensured")


# Auto-create tenant tables on first connection in production
_ensure_tenant_tables()


def find_fuzzy_duplicate_lead(name: str, zip_code: str, days: int = 30) -> Optional[Dict[str, Any]]:
    """Fuzzy dedupe at ingress using rapidfuzz:
    Matches same normalized name + zip within 30 days.

    Perf fix: the old implementation fetched EVERY lead in the time window and ran
    token_sort_ratio on each row (O(n) per ingress). The new implementation SQL
    pre-filters via the persisted normalized_name / normalized_last_name columns
    (indexed 3-char prefixes of the first and last token, nickname-canonicalized)
    plus zip-code equality and the created_at window, then runs the SAME rapidfuzz
    loop and thresholds on the small candidate set. Rows surviving the pre-filter
    produce results identical to the old algorithm (same score, same return shape,
    same first-match tie-break via ORDER BY rowid ASC = insertion order).

    Recall trade-off (documented): matches >= 80% similarity whose FIRST token (3-char
    prefix) AND LAST token (3-char prefix) both diverge from the input can be missed
    (e.g. single-word names that differ in their first characters, "susan" vs
    "suzan"). The last-token column keeps same-surname nickname/typo variants
    (bob/robert smith, smith/smit, susan/suzanne smith) fully recalled.
    """
    from rapidfuzz import fuzz
    from name_normalize import canonical_text
    import json

    conn = _get_conn()
    clean_name = name.strip()
    clean_zip = str(zip_code).strip()

    if not clean_zip:
        # today's scorer requires a non-empty zip on BOTH sides to ever match
        return None

    tokens = sorted(_dedup_canonical_tokens(clean_name))
    if tokens:
        p_first = tokens[0][:3]
        p_last = tokens[-1][:3]
        rows = conn.execute(
            "SELECT lead_id, lead_data, created_at FROM lead "
            "WHERE created_at >= datetime('now', ? || ' days') "
            "  AND (normalized_name LIKE ? || '%' OR normalized_last_name LIKE ? || '%') "
            "  AND json_valid(lead_data) "
            "  AND (TRIM(CAST(json_extract(lead_data, '$.zip') AS TEXT)) = ? "
            "       OR TRIM(CAST(json_extract(lead_data, '$.zip_code') AS TEXT)) = ?) "
            "ORDER BY rowid ASC",
            (f"-{days}", p_first, p_last, clean_zip, clean_zip)
        ).fetchall()
    else:
        # nameless input: today's scorer can only match another empty name, so a
        # zip+window pre-filter is a superset of what the scorer can return
        rows = conn.execute(
            "SELECT lead_id, lead_data, created_at FROM lead "
            "WHERE created_at >= datetime('now', ? || ' days') "
            "  AND json_valid(lead_data) "
            "  AND (TRIM(CAST(json_extract(lead_data, '$.zip') AS TEXT)) = ? "
            "       OR TRIM(CAST(json_extract(lead_data, '$.zip_code') AS TEXT)) = ?) "
            "ORDER BY rowid ASC",
            (f"-{days}", clean_zip, clean_zip)
        ).fetchall()

    for lead_id, lead_data_str, created_at in rows:
        try:
            data = json.loads(lead_data_str or "{}")
            lead_name = _lead_name_from_data(data)
            lead_zip = str(data.get("zip") or data.get("zip_code") or "").strip()

            if clean_zip and lead_zip and clean_zip == lead_zip:
                # Normalize both sides through the shared canonicalizer, then
                # score with the real rapidfuzz. The vendored shim used to do the
                # nickname mapping inside token_sort_ratio; doing it explicitly
                # keeps the recall documented above while letting a maintained
                # library own the string metric.
                sim = fuzz.token_sort_ratio(
                    canonical_text(clean_name), canonical_text(lead_name)
                )
                if sim >= 80.0:
                    logger.info(f"Fuzzy duplicate detected for '{name} {zip_code}' matching lead {lead_id} ('{lead_name} {lead_zip}', sim={sim:.1f}%)")
                    return {
                        "lead_id": lead_id,
                        "matched_name": lead_name,
                        "similarity": sim,
                        "created_at": created_at,
                    }
        except Exception:
            pass

    return None


WHITELISTED_EVENT_PROPS = {
    "price_tier", "model", "variant", "intent", "seq_step", "channel",
    "vertical", "amount_cents", "latency_ms", "cost_cents", "error_code", "total_tokens"
}

FORBIDDEN_PROPS = {
    "phone", "phone_number", "body", "text", "message", "email", "name", "address"
}


def record_event(
    event_name: str,
    tenant_id: str = "system",
    props: Optional[Dict[str, Any]] = None,
    ts: Optional[str] = None,
) -> str:
    """Record an analytics event with strict PII validation against hard whitelist."""
    props = props or {}
    for k in props.keys():
        if k in FORBIDDEN_PROPS or "phone" in k.lower() or "body" in k.lower() or "email" in k.lower():
            raise ValueError(f"PII violation: forbidden property '{k}' in event props")
        if k not in WHITELISTED_EVENT_PROPS:
            raise ValueError(f"Whitelist violation: property '{k}' is not in WHITELISTED_EVENT_PROPS")

    event_id = f"evt_{secrets.token_hex(8)}"
    conn = _get_conn()
    with conn:
        conn.execute(
            "INSERT INTO events (event_id, tenant_id, event_name, ts, props) "
            "VALUES (?, ?, ?, COALESCE(?, datetime('now')), ?)",
            (event_id, tenant_id, event_name, ts, json.dumps(props))
        )
    return event_id
