#!/usr/bin/env bash
# T2B Monthly Retention Purge Script
# Retention Policy:
# - raw events > 18mo -> rollup into daily_metrics, delete raw events
# - lead raw PII > 90d -> strip PII (phone, name, email redacted), keep score+status
# - conversation transcripts > 18mo -> delete
# - payments and audit_log -> kept FOREVER
set -euo pipefail

DB_PATH="${T2B_DB_PATH:-/home/roni/Roni_workspace/t2b/roofing-lead-bot/user_state.db}"
echo "Running T2B retention purge on $DB_PATH..."

python3 - <<PY
import sqlite3
import json
from datetime import datetime, timezone

conn = sqlite3.connect("$DB_PATH")

with conn:
    # 1. Rollup raw events > 18 months old into daily_metrics, then delete
    old_events = conn.execute(
        "SELECT event_name, DATE(ts), COUNT(*) FROM events WHERE ts < datetime('now', '-548 days') GROUP BY event_name, DATE(ts)"
    ).fetchall()
    for ev_name, dt, cnt in old_events:
        conn.execute(
            "INSERT OR REPLACE INTO daily_metrics (date, tenant_id, metrics_json, updated_at) "
            "VALUES (?, 'system', ?, datetime('now'))",
            (dt, json.dumps({ev_name: cnt}))
        )
    cur = conn.execute("DELETE FROM events WHERE ts < datetime('now', '-548 days')")
    purged_events = cur.rowcount

    # 2. Strip PII from leads older than 90 days (keep score, status, vertical)
    old_leads = conn.execute(
        "SELECT lead_id, lead_data FROM lead WHERE created_at < datetime('now', '-90 days')"
    ).fetchall()
    purged_leads = 0
    for lid, ldata in old_leads:
        try:
            d = json.loads(ldata or "{}")
            if d.get("phone") != "[REDACTED]" or d.get("name") != "[REDACTED]":
                d["phone"] = "[REDACTED]"
                d["name"] = "[REDACTED]"
                d["email"] = "[REDACTED]"
                d["first_name"] = "[REDACTED]"
                d["last_name"] = "[REDACTED]"
                conn.execute(
                    "UPDATE lead SET lead_data = ?, phone_e164 = NULL WHERE lead_id = ?",
                    (json.dumps(d), lid)
                )
                purged_leads += 1
        except Exception:
            pass

    # 3. Purge conversation turns older than 18 months
    cur = conn.execute("DELETE FROM conversation_turn WHERE created_at < datetime('now', '-548 days')")
    purged_turns = cur.rowcount

conn.close()
print("=========================================")
print(f"Purged raw events:        {purged_events}")
print(f"PII redacted leads (>90d):{purged_leads}")
print(f"Purged turns (>18mo):     {purged_turns}")
print("Payments & audit logs:    KEPT FOREVER")
print("=========================================")
PY
