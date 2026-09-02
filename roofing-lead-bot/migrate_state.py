"""Database Schema Migration Runner.

Tracks applied migrations in the schema_version table.
Handles v1 (legacy JSON/SQLite) -> v2 (channel + channel_key).
"""

import logging
import sqlite3
import os
import time

logger = logging.getLogger('migrate_state')

def get_current_version(conn: sqlite3.Connection) -> int:
    conn.execute(
        """CREATE TABLE IF NOT EXISTS schema_version (
            version INTEGER PRIMARY KEY,
            applied_at TEXT DEFAULT (datetime('now'))
        )"""
    )
    conn.commit()
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    return row[0] if (row and row[0] is not None) else 0

def migrate(db_path: str = None) -> None:
    logging.basicConfig(level=logging.INFO)
    logger.info('Running database migrations...')

    from state_store import DB_FILE, _get_conn
    conn = _get_conn()

    current_v = get_current_version(conn)
    logger.info(f'Current schema version: {current_v}')

    # Migration v1: Ensure base tables
    if current_v < 1:
        logger.info('Applying migration v1: Base schema...')
        conn.execute(
            """CREATE TABLE IF NOT EXISTS user_state (
                channel_key TEXT PRIMARY KEY,
                channel TEXT DEFAULT 'sms',
                state_json TEXT NOT NULL,
                updated_at TEXT DEFAULT (datetime('now'))
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_user_state_updated_at ON user_state(updated_at)")
        conn.execute("INSERT OR IGNORE INTO schema_version (version) VALUES (1)")
        conn.commit()
        current_v = 1

    # Migration v2: channel + channel_key support
    if current_v < 2:
        logger.info('Applying migration v2: channel + channel_key migration...')
        cols = [r[1] for r in conn.execute("PRAGMA table_info(user_state)").fetchall()]

        if 'user_number' in cols and ('channel_key' not in cols or 'channel' not in cols):
            # Migrate legacy user_number table to channel_key + channel
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                """CREATE TABLE IF NOT EXISTS user_state_v2 (
                    channel_key TEXT PRIMARY KEY,
                    channel TEXT DEFAULT 'sms',
                    state_json TEXT NOT NULL,
                    updated_at TEXT DEFAULT (datetime('now'))
                )"""
            )
            conn.execute(
                """INSERT OR REPLACE INTO user_state_v2 (channel_key, channel, state_json, updated_at)
                   SELECT user_number, 'sms', state_json, updated_at FROM user_state"""
            )
            conn.execute("DROP TABLE user_state")
            conn.execute("ALTER TABLE user_state_v2 RENAME TO user_state")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_user_state_updated_at ON user_state(updated_at)")
            conn.execute("CREATE INDEX IF NOT EXISTS idx_user_state_channel ON user_state(channel)")
            conn.commit()
        else:
            # Ensure columns exist if created dynamically
            if 'channel' not in cols:
                conn.execute("ALTER TABLE user_state ADD COLUMN channel TEXT DEFAULT 'sms'")
            if 'channel_key' not in cols:
                conn.execute("ALTER TABLE user_state ADD COLUMN channel_key TEXT")
                conn.execute("UPDATE user_state SET channel_key = user_number WHERE channel_key IS NULL")
            conn.commit()

        # Idempotency table
        conn.execute(
            """CREATE TABLE IF NOT EXISTS processed_events (
                event_id TEXT PRIMARY KEY,
                source TEXT,
                processed_at REAL
            )"""
        )
        # Hot column indexes for leads
        conn.execute("CREATE INDEX IF NOT EXISTS idx_lead_contractor_status ON lead(tenant_id, status, created_at)")

        conn.execute("INSERT OR IGNORE INTO schema_version (version) VALUES (2)")
        conn.commit()
        logger.info('Migration v2 applied successfully.')

    # Migration v3: lead_token column and unique partial index
    if current_v < 3:
        logger.info('Applying migration v3: lead_token column and index...')
        cols = [r[1] for r in conn.execute("PRAGMA table_info(lead)").fetchall()]
        if 'lead_token' not in cols:
            conn.execute("ALTER TABLE lead ADD COLUMN lead_token TEXT")
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_lead_token ON lead(lead_token) WHERE lead_token IS NOT NULL")
        conn.execute("INSERT OR IGNORE INTO schema_version (version) VALUES (3)")
        conn.commit()
        logger.info('Migration v3 applied successfully.')

    # Migration v4: TCPA consent and optout ledger
    if current_v < 4:
        logger.info('Applying migration v4: TCPA consent and optout...')
        cols = [r[1] for r in conn.execute("PRAGMA table_info(lead)").fetchall()]
        for c in ('consent_at', 'consent_source', 'optout_at', 'optout_evidence'):
            if c not in cols:
                conn.execute(f"ALTER TABLE lead ADD COLUMN {c} TEXT")

        conn.execute(
            """CREATE TABLE IF NOT EXISTS optout_ledger (
                ledger_id TEXT PRIMARY KEY,
                phone TEXT NOT NULL,
                action TEXT NOT NULL,
                ts TEXT NOT NULL,
                evidence TEXT,
                actor_ip TEXT
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_optout_phone ON optout_ledger(phone)")

        conn.execute(
            """CREATE TABLE IF NOT EXISTS consent_record (
                consent_id TEXT PRIMARY KEY,
                phone TEXT NOT NULL,
                checkbox_copy_hash TEXT NOT NULL,
                consent_at TEXT NOT NULL,
                ip TEXT,
                user_agent TEXT
            )"""
        )
        conn.execute("CREATE INDEX IF NOT EXISTS idx_consent_phone ON consent_record(phone)")

        conn.execute("INSERT OR IGNORE INTO schema_version (version) VALUES (4)")
        conn.commit()
        logger.info('Migration v4 applied successfully.')

    # Migration v5: idx_user_state_user_number & outbound_messages columns
    if current_v < 5:
        logger.info('Applying migration v5: latency indexes and outbound_messages columns...')
        conn.execute("CREATE INDEX IF NOT EXISTS idx_user_state_user_number ON user_state(user_number)")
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
        conn.execute("INSERT OR IGNORE INTO schema_version (version) VALUES (5)")
        conn.commit()
        logger.info('Migration v5 applied successfully.')

    logger.info('All migrations up to date.')

if __name__ == '__main__':
    migrate()
