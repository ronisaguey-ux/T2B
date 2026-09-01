import json
import os
import logging
import sqlite3
import threading
import time

logger = logging.getLogger("state_store")
DB_FILE = "user_state.db"
_local = threading.local()

# Background WAL checkpoint management
_checkpoint_thread_started = False
_checkpoint_lock = threading.Lock()


def _checkpoint_wal() -> None:
    """Perform WAL checkpoint to truncate the WAL file and free disk space."""
    try:
        conn = _get_conn()
        conn.execute("PRAGMA wal_checkpoint(TRUNCATE);")
        logger.debug("WAL checkpoint completed")
    except Exception as e:
        logger.error(f"WAL checkpoint failed: {e}")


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
            "CREATE TABLE IF NOT EXISTS user_state ("
            "  user_number TEXT PRIMARY KEY,"
            "  state_json TEXT NOT NULL,"
            "  updated_at TEXT DEFAULT (datetime('now'))"
            ")"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_user_state_updated_at ON user_state(updated_at)"
        )
        conn.commit()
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
        cursor = conn.execute("SELECT user_number, state_json FROM user_state")
        result = {row[0]: json.loads(row[1]) for row in cursor.fetchall()}
        logger.info(f"Loaded persistent state for {len(result)} users from SQLite.")
        return result
    except Exception as e:
        logger.error(f"Error loading state from SQLite: {e}")
        return {}


def get_user_state(user_number: str) -> dict:
    """Load a single user's state via indexed primary-key lookup."""
    try:
        conn = _get_conn()
        cursor = conn.execute(
            "SELECT state_json FROM user_state WHERE user_number = ?",
            (user_number,)
        )
        row = cursor.fetchone()
        return json.loads(row[0]) if row else {}
    except Exception as e:
        logger.error(f"Error loading state for {user_number}: {e}")
        return {}


def save_user_state(user_number: str, user_data: dict) -> None:
    """Save a single user's state without rewriting the entire table.
    
    Uses BEGIN IMMEDIATE to reserve the write lock upfront, preventing
    SQLITE_BUSY under concurrent writes from multiple threads.
    """
    conn = None
    try:
        conn = _get_conn()
        conn.execute("BEGIN IMMEDIATE")
        conn.execute(
            "INSERT OR REPLACE INTO user_state (user_number, state_json, updated_at) "
            "VALUES (?, ?, datetime('now'))",
            (user_number, json.dumps(user_data))
        )
        conn.commit()
        logger.info(f"Persisted state for user {user_number} to SQLite.")
    except Exception as e:
        logger.error(f"Error saving state for {user_number}: {e}")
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
                "INSERT OR REPLACE INTO user_state (user_number, state_json, updated_at) "
                "VALUES (?, ?, datetime('now'))",
                (user_number, json.dumps(user_data))
            )
        
        conn.commit()
        logger.info(f"Persisted state for {len(state)} users to SQLite.")
    except Exception as e:
        logger.error(f"Error saving state to SQLite: {e}")
        if conn:
            conn.rollback()


def _ensure_outbound_table() -> None:
    """Create the outbound_messages table if it doesn't exist."""
    conn = _get_conn()
    conn.execute(
        "CREATE TABLE IF NOT EXISTS outbound_messages ("
        "  id INTEGER PRIMARY KEY AUTOINCREMENT,"
        "  user_number TEXT NOT NULL,"
        "  body TEXT NOT NULL,"
        "  created_at TEXT DEFAULT (datetime('now')),"
        "  sent_at TEXT,"
        "  status TEXT DEFAULT 'pending',"
        "  retry_count INTEGER DEFAULT 0,"
        "  error_message TEXT"
        ")"
    )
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

def _ensure_tenant_tables() -> None:
    """Create multi-tenant tables: tenant, lead, subscription, referral, audit_log."""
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
    
    conn.commit()
    logger.info("Multi-tenant schema tables ensured")


# Auto-create tenant tables on first connection in production
_ensure_tenant_tables()
