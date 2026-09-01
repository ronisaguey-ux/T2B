"""
Migration script: Move user state from user_state.json → SQLite.
Run once before deploying the updated state_store.py.
"""

import json
import sqlite3
import os
import shutil
from datetime import datetime

logger = None

def setup_logging():
    import logging
    global logger
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger("migrate_state")

def migrate():
    setup_logging()
    
    json_file = "user_state.json"
    db_file = "user_state.db"
    backup_file = f"user_state.json.backup.{datetime.now().strftime('%Y%m%d_%H%M%S')}"
    
    logger.info("=" * 60)
    logger.info("STATE MIGRATION: JSON → SQLite")
    logger.info("=" * 60)
    
    # Pre-migration Validation: Check if SQLite DB already exists
    if os.path.exists(db_file):
        logger.error(f"ERROR: {db_file} already exists. Remove it first or rollback previous migration.")
        return
        
    # Pre-migration Validation: Check if JSON file exists
    if not os.path.exists(json_file):
        logger.warning(f"No {json_file} found. Creating empty SQLite DB.")
        json_data = {}
    else:
        # Step 1: Back up JSON file
        logger.info(f"Step 1: Backing up {json_file} to {backup_file}...")
        try:
            shutil.copy(json_file, backup_file)
            logger.info(f"   ✅ Backup created: {os.path.abspath(backup_file)}")
        except Exception as e:
            logger.error(f"   ❌ Failed to create backup: {e}")
            return

        # Step 2: Load JSON data
        logger.info(f"Step 2: Loading data from {json_file}...")
        try:
            with open(json_file, 'r') as f:
                json_data = json.load(f)
            logger.info(f"   ✅ Loaded {len(json_data)} user records")
        except Exception as e:
            logger.error(f"   ❌ Failed to load JSON: {e}")
            return
    
    # Step 3: Create/connect to SQLite
    logger.info(f"Step 3: Initializing SQLite database ({db_file})...")
    try:
        conn = sqlite3.connect(db_file)
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA synchronous=NORMAL;")
        conn.execute(
            "CREATE TABLE IF NOT EXISTS user_state ("
            "  user_number TEXT PRIMARY KEY,"
            "  state_json TEXT NOT NULL,"
            "  updated_at TEXT DEFAULT (datetime('now'))"
            ")"
        )
        conn.commit()
        logger.info(f"   ✅ Database initialized")
    except Exception as e:
        logger.error(f"   ❌ Failed to create database: {e}")
        return
    
    if json_data:
        # Step 4: Insert data
        logger.info(f"Step 4: Inserting {len(json_data)} user records into SQLite...")
        try:
            for user_number, user_data in json_data.items():
                conn.execute(
                    "INSERT OR REPLACE INTO user_state (user_number, state_json, updated_at) "
                    "VALUES (?, ?, datetime('now'))",
                    (user_number, json.dumps(user_data))
                )
            conn.commit()
            logger.info(f"   ✅ Inserted {len(json_data)} records")
        except Exception as e:
            logger.error(f"   ❌ Failed to insert data: {e}")
            conn.rollback()
            conn.close()
            return
        
        # Step 5: Verify
        logger.info(f"Step 5: Verifying migration...")
        try:
            cursor = conn.execute("SELECT COUNT(*) FROM user_state")
            db_count = cursor.fetchone()[0]
            
            if db_count == len(json_data):
                logger.info(f"   ✅ Verification passed: {db_count} rows in SQLite")
            else:
                logger.error(f"   ❌ Mismatch: {len(json_data)} in JSON, {db_count} in SQLite")
                conn.close()
                return
        except Exception as e:
            logger.error(f"   ❌ Verification failed: {e}")
            conn.close()
            return
        
        # Step 6: Sample check
        logger.info(f"Step 6: Spot-checking random user records...")
        try:
            cursor = conn.execute("SELECT user_number, state_json FROM user_state LIMIT 3")
            for user_number, state_json in cursor.fetchall():
                state = json.loads(state_json)
                keys_info = list(state.keys()) if isinstance(state, dict) else state
                logger.info(f"   ✅ User {user_number}: {keys_info}")
        except Exception as e:
            logger.error(f"   ❌ Spot-check failed: {e}")
            conn.close()
            return
    else:
        logger.info("Step 4-6: Skipped (empty JSON data)")

    conn.close()
    
    logger.info("=" * 60)
    logger.info("✅ MIGRATION COMPLETE")
    if json_data:
        logger.info(f"   - Backup: {os.path.abspath(backup_file)}")
    logger.info(f"   - Database: {os.path.abspath(db_file)}")
    logger.info(f"   - Records: {len(json_data)}")
    logger.info("=" * 60)

if __name__ == "__main__":
    migrate()
