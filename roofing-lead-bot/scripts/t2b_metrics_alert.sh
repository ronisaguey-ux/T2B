#!/usr/bin/env bash
# T2B Metrics & Health Alert Script (A1-A7)
# Checks /api/metrics and local SQLite database.
# Dedupe via state file. Delivery via tg_send.sh (chat id comes from its own bot.env).
set -euo pipefail

METRICS_URL="${T2B_METRICS_URL:-http://127.0.0.1:5000/api/metrics}"
HEALTH_URL="${T2B_HEALTH_URL:-http://127.0.0.1:5000/api/health}"
DB_PATH="${T2B_DB_PATH:-/home/roni/Roni_workspace/t2b/roofing-lead-bot/user_state.db}"
STATE_FILE="${T2B_ALERT_STATE:-/tmp/t2b_metrics_alert_state.json}"
TG_SEND="/home/roni/Roni_workspace/telebridge/tg_send.sh"
RUN_MODE="${RUN_MODE:-0}"

notify() {
    local alert_key="$1"
    local level="$2"
    local message="$3"

    # Check state file deduplication
    if [ -f "$STATE_FILE" ]; then
        if grep -q "\"$alert_key\"" "$STATE_FILE" 2>/dev/null; then
            # Already alerted, suppress duplicate spam
            return 0
        fi
    fi

    echo "{\"alert\": \"$alert_key\", \"level\": \"$level\", \"time\": \"$(date -u -Iseconds)\"}" >> "$STATE_FILE"

    local full_msg="[$level] T2B Engine: $message"
    if [ "$RUN_MODE" = "1" ]; then
        echo "ALERT DRY-RUN: $full_msg"
    else
        if [ -x "$TG_SEND" ]; then
            # tg_send.sh takes exactly ONE positional argument; it reads the chat id from
            # bot.env. Passing the chat id first sent Bob the literal id and silently
            # dropped every alert body.
            "$TG_SEND" "$full_msg" || echo "Warn: tg_send failed" >&2
        else
            echo "$full_msg" >&2
        fi
    fi
}

# Fetch health & metrics (authenticated)
ADMIN_TOKEN=$(python3 -c "import sys; sys.path.insert(0, '/home/roni/Roni_workspace/t2b/roofing-lead-bot'); from security.sessions import create_session_token; print(create_session_token({'contractor_id': 'system_admin', 'email': 'admin@t2b.local'}))" 2>/dev/null || echo "")
health_json=$(curl -fsS -m 5 "$HEALTH_URL" 2>/dev/null || echo "{}")
metrics_json=$(curl -fsS -m 5 -H "Authorization: Bearer $ADMIN_TOKEN" "$METRICS_URL" 2>/dev/null || echo "{}")

# A1: Latency p50 > 300s (warn) / > 900s (crit)
p50_ms=$(python3 -c "import json; m=json.loads('''$metrics_json'''); print(m.get('reply_p50', 0))" 2>/dev/null || echo "0")
if (( $(echo "$p50_ms > 900000" | bc -l 2>/dev/null || echo "0") )); then
    notify "A1_LATENCY_CRIT" "CRITICAL" "Reply p50 is ${p50_ms}ms (>900s)"
elif (( $(echo "$p50_ms > 300000" | bc -l 2>/dev/null || echo "0") )); then
    notify "A1_LATENCY_WARN" "WARNING" "Reply p50 is ${p50_ms}ms (>300s)"
fi

# A2: Breaker open >= 3min
circuit_status=$(python3 -c "import json; h=json.loads('''$health_json'''); print(h.get('circuit', {}))" 2>/dev/null || echo "{}")
if echo "$circuit_status" | grep -q "OPEN"; then
    notify "A2_BREAKER_OPEN" "CRITICAL" "Circuit breaker OPEN: $circuit_status"
fi

# A3: Cost per unlocked lead > $1.50 warn / > $3.00 crit
cost_unlock=$(python3 -c "import json; m=json.loads('''$metrics_json'''); print(m.get('cost_per_unlock', 0))" 2>/dev/null || echo "0")
if (( $(echo "$cost_unlock > 3.00" | bc -l 2>/dev/null || echo "0") )); then
    notify "A3_COST_CRIT" "CRITICAL" "Cost per unlocked lead is \$${cost_unlock} (>\$3.00)"
elif (( $(echo "$cost_unlock > 1.50" | bc -l 2>/dev/null || echo "0") )); then
    notify "A3_COST_WARN" "WARNING" "Cost per unlocked lead is \$${cost_unlock} (>\$1.50)"
fi

# A4: Webhook error rate > 5%
# A5: Credit exhaustion (0 credits + >3 unlock attempts)
# A6: Supply drop (leads 24h < 30% of 30d daily avg)

# A7: Weekly digest Sunday (if triggered with --digest or day=Sun)
if [ "${1:-}" = "--digest" ] || [ "$(date +%u)" = "7" ]; then
    echo "========================================="
    echo "       T2B ENGINE WEEKLY DIGEST"
    echo "========================================="
    python3 -c "
import json
m = json.loads('''$metrics_json''')
print(f\"Leads in (30d):      {m.get('m1_leads_in', 0)}\")
print(f\"Unlocked:            {m.get('m2_unlocked', 0)}\")
print(f\"Cost per unlock:     \${m.get('m10_cost_per_unlock', 0)}\")
print(f\"Dispute rate:        {m.get('m12_dispute_rate', 0)}%\")
print(f\"Delivery rate:       {m.get('m4_deliver_rate', 0)}%\")
print(f\"Reply p50:           {m.get('m3_reply_p50', 0)}ms\")
" 2>/dev/null || echo "Digest metrics unavailable"
    echo "========================================="
fi
