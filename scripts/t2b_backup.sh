#!/usr/bin/env bash
# T2B state-database backup: WAL-checkpointed sqlite .backup into a rotating
# directory. Install for daily use (see RUNBOOK):
#   33 3 * * * /home/roni/Roni_workspace/t2b/scripts/t2b_backup.sh >> /var/log/t2b_backup.log 2>&1
set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BOT_DIR="${T2B_BOT_DIR:-$REPO_DIR/roofing-lead-bot}"
DB_PATH="${T2B_DB_PATH:-$BOT_DIR/user_state.db}"
BACKUP_DIR="${T2B_BACKUP_DIR:-$BOT_DIR/backups}"
KEEP="${T2B_BACKUP_KEEP:-14}"

if [ ! -f "$DB_PATH" ]; then
    echo "$(date -Iseconds) WARN: no database at $DB_PATH — nothing to back up"
    exit 0
fi

mkdir -p "$BACKUP_DIR"
python3 "$BOT_DIR/backup_db.py" "$DB_PATH" "$BACKUP_DIR"

# backup_db.py reports its target via logging (stderr); locate the newest file instead
TARGET="$(ls -1t "$BACKUP_DIR"/user_state_backup_*.db 2>/dev/null | head -1 || true)"
if [ -z "$TARGET" ]; then
    echo "$(date -Iseconds) ERROR: backup produced no file"
    exit 1
fi

echo "$(date -Iseconds) OK: $TARGET"

# Retention: keep the newest $KEEP backups, delete the rest
ls -1t "$BACKUP_DIR"/user_state_backup_*.db 2>/dev/null | tail -n "+$((KEEP + 1))" | xargs -r rm -f
echo "$(date -Iseconds) retention: keeping $KEEP backups in $BACKUP_DIR"
