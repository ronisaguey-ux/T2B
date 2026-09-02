#!/usr/bin/env bash
# T2B down-alert: checks /health; notifies via Telegram bot webhook on the *first*
# failure and again on recovery. Silent while already down (no spam). Install
# for 2-minute checks (see RUNBOOK):
#   */2 * * * * T2B_ALERT_WEBHOOK="https://api.telegram.org/bot<TOKEN>/sendMessage?chat_id=<CHAT_ID>" /home/roni/Roni_workspace/t2b/scripts/t2b_alert.sh >> /var/log/t2b_alert.log 2>&1
#
# T2B_ALERT_WEBHOOK accepts any URL; the message body is URL-encoded in `text=`
# (Telegram webhook format) — a generic endpoint (e.g. ntfy.sh/topic) still works.
set -u

HEALTH_URL="${T2B_HEALTH_URL:-http://localhost:5000/health}"
ALERT_WEBHOOK="${T2B_ALERT_WEBHOOK:-}"
STATE_FILE="${T2B_ALERT_STATE:-/tmp/t2b_alert_down}"
MESSAGE_PREFIX="${T2B_ALERT_NAME:-T2B ($HEALTH_URL)}"

send() {
    local text="$1"
    [ -z "$ALERT_WEBHOOK" ] && return 0   # no webhook configured → log-only mode
    curl -fsS -m 10 -X POST "$ALERT_WEBHOOK" \
        --data-urlencode "text=$text" >/dev/null 2>&1 || \
        echo "$(date -Iseconds) WARN: alert delivery failed" >&2
}

if curl -fsS -m 10 "$HEALTH_URL" >/dev/null 2>&1; then
    if [ -f "$STATE_FILE" ]; then
        send "✅ $MESSAGE_PREFIX is BACK UP"
        rm -f "$STATE_FILE"
    fi
    exit 0
fi

# Service is down
if [ -f "$STATE_FILE" ]; then
    exit 0   # already alerted, stay quiet until it recovers
fi
touch "$STATE_FILE"
send "🚨 $MESSAGE_PREFIX is DOWN (health check failed)"
echo "$(date -Iseconds) DOWN detected" >&2
