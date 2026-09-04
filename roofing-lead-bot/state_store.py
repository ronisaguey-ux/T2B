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

# Background WAL checkpoint management
_checkpoint_thread_started = False
_checkpoint_lock = threading.Lock()


def _checkpoint_wal() -> None:
    """Perform passive WAL checkpoint without blocking active readers."""
    try:
        conn = _get_conn()
        conn.execute("PRAGMA wal_checkpoint(PASSIVE);")
        logger.debug("Passive WAL checkpoint completed")
    except Exception as e:
        logger.error(f"WAL checkpoint failed: {e}")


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

    t = threading.Thread(target=_run, daemon=True)
    t.start()
    logger.info("WAL checkpoint background thread started (every 300s)")


def _get_conn() -> sqlite3.Connection:
    """Thread-local connection with Write-Ahead Logging for concurrent reads."""
    if not hasattr(_local, "conn") or _local.conn is None:
        conn = sqlite3.connect(DB_FILE, check_same_thread=False)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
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
        conn.commit()
        _ensure_outbound_table(conn)
        _ensure_tenant_tables(conn)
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
    """
    if not event_id:
        return True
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
        return True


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
    """
    from rapidfuzz import fuzz
    import json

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
                sim = fuzz.token_sort_ratio(clean_name, lead_name)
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
