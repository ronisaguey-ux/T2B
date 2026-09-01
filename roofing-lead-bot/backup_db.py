"""SQLite backup utility using sqlite3 .backup API and WAL checkpoint.

Usage:
    python3 backup_db.py [source_db] [backup_dir]
"""

import os
import sys
import sqlite3
import logging
from datetime import datetime

logger = logging.getLogger('backup_db')

def backup_db(source_db: str = 'user_state.db', backup_dir: str = 'backups') -> str:
    logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')
    if not os.path.exists(source_db):
        logger.warning(f'Source database {source_db} does not exist. Nothing to backup.')
        return ''

    os.makedirs(backup_dir, exist_ok=True)
    timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
    target_path = os.path.join(backup_dir, f'user_state_backup_{timestamp}.db')

    logger.info(f'Starting backup from {source_db} to {target_path}...')
    src = sqlite3.connect(source_db)
    try:
        # Checkpoint WAL first to flush all writes to main db
        src.execute('PRAGMA wal_checkpoint(TRUNCATE);')
        dst = sqlite3.connect(target_path)
        try:
            src.backup(dst)
            logger.info(f'✅ Database successfully backed up to: {target_path}')
        finally:
            dst.close()
    finally:
        src.close()

    return target_path

if __name__ == '__main__':
    src = sys.argv[1] if len(sys.argv) > 1 else 'user_state.db'
    dst_dir = sys.argv[2] if len(sys.argv) > 2 else 'backups'
    backup_db(src, dst_dir)
