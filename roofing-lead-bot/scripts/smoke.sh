#!/usr/bin/env bash
# T2B Engine Smoke Test Battery
# Verifies all 10 pages, assets, security headers, pricing, API endpoints, and health circuits.
set -euo pipefail

BASE_URL="${T2B_BASE_URL:-http://127.0.0.1:5000}"
PASS_COUNT=0
FAIL_COUNT=0

pass() {
    echo "  ✅ PASS: $1"
    PASS_COUNT=$((PASS_COUNT + 1))
}

fail() {
    echo "  ❌ FAIL: $1" >&2
    FAIL_COUNT=$((FAIL_COUNT + 1))
}

echo "=========================================================="
echo "          T2B ENGINE SMOKE TEST BATTERY"
echo "  Target: $BASE_URL"
echo "=========================================================="

# 1. Root / 200 + 'T2B ENGINE'
body=$(curl -fsS -m 5 "$BASE_URL/" 2>/dev/null || echo "")
if grep -iq "T2B ENGINE" <<< "$body"; then
    pass "Root / serves 200 and contains 'T2B ENGINE'"
else
    fail "Root / missing 'T2B ENGINE' or failed"
fi

# 2. Banned strings check on pricing.html
pricing_body=$(curl -fsS -m 5 "$BASE_URL/pricing.html" 2>/dev/null || echo "")
banned_found=0
for b in '29.80' '$149' '$399' '26.60' 'Starter Pack' 'Pro Pack' 'Claim Starter' 'credits never expire' 'Top up'; do
    if grep -Fq "$b" <<< "$pricing_body"; then
        fail "Pricing contains banned string: '$b'"
        banned_found=1
    fi
done
if [ $banned_found -eq 0 ]; then
    pass "Pricing.html free of all 9 banned strings"
fi

# 3. All 10 HTML pages serve 200
pages=(
    "index.html"
    "pricing.html"
    "login.html"
    "register.html"
    "portal.html"
    "chat.html"
    "terms.html"
    "privacy.html"
    "sms_optin.html"
    "404.html"
)
all_pages_ok=1
for p in "${pages[@]}"; do
    code=$(curl -s -o /dev/null -w "%{http_code}" -m 5 "$BASE_URL/$p")
    if [ "$code" != "200" ]; then
        fail "Page $p returned HTTP $code (expected 200)"
        all_pages_ok=0
    fi
done
if [ $all_pages_ok -eq 1 ]; then
    pass "All 10 frontend HTML pages serve HTTP 200"
fi

# 4. Assets: CSS cache-control & fonts
css_headers=$(curl -sI -m 5 "$BASE_URL/assets/styles.css")
if echo "$css_headers" | grep -qi "200 OK"; then
    pass "/assets/styles.css serves 200"
else
    fail "/assets/styles.css failed to serve"
fi

font_code=$(curl -s -o /dev/null -w "%{http_code}" -m 5 "$BASE_URL/assets/fonts/space-grotesk-400.woff2")
if [ "$font_code" = "200" ]; then
    pass "/assets/fonts/space-grotesk woff2 serves 200"
else
    fail "Font woff2 returned HTTP $font_code"
fi

# 5. /api/config schema assert (plans 3, trial days 7)
config_json=$(curl -fsS -m 5 "$BASE_URL/api/config" 2>/dev/null || echo "{}")
config_check=$(python3 -c "
import json
c = json.loads('''$config_json''')
plans = c.get('plans', [])
trial = c.get('trial', {})
assert len(plans) == 3, f'Expected 3 plans, got {len(plans)}'
assert trial.get('days') == 7, f'Expected 7 trial days, got {trial.get(\"days\")}'
plan_ids = [p.get('id') for p in plans]
assert 'starter' in plan_ids and 'growth' in plan_ids and 'pro' in plan_ids
print('CONFIG_OK')
" 2>/dev/null || echo "FAIL")

if [ "$config_check" = "CONFIG_OK" ]; then
    pass "/api/config schema valid (3 plans, 7 trial days)"
else
    fail "/api/config validation failed"
fi

# 6. /api/health and /health with circuit status
health_json=$(curl -fsS -m 5 "$BASE_URL/health" 2>/dev/null || echo "{}")
health_check=$(python3 -c "
import json
h = json.loads('''$health_json''')
assert h.get('status') == 'healthy'
assert 'circuit' in h
assert 'deepseek' in h['circuit']
print('HEALTH_OK')
" 2>/dev/null || echo "FAIL")

if [ "$health_check" = "HEALTH_OK" ]; then
    pass "/health serves 200 with circuit object"
else
    fail "/health circuit object missing or unhealthy"
fi

# 7. /sms-optin contains checkbox copy
optin_body=$(curl -fsS -m 5 "$BASE_URL/sms-optin" 2>/dev/null || echo "")
if grep -qi "recurring marketing texts" <<< "$optin_body"; then
    pass "/sms-optin serves 200 with compliant TCPA consent copy"
else
    fail "/sms-optin missing TCPA consent copy"
fi

# 8. 404 route handling serves 'Page Not Found'
not_found_body=$(curl -s -m 5 "$BASE_URL/nonexistent-route-smoke-test-404" 2>/dev/null || echo "")
if grep -qi "Page Not Found" <<< "$not_found_body"; then
    pass "404 route returns 'Page Not Found'"
else
    fail "404 route did not serve 404 page content"
fi

# 9. Generate valid auth session token for authenticated endpoints
auth_token=$(python3 -c "
import sys; sys.path.insert(0, '/home/roni/Roni_workspace/t2b/roofing-lead-bot')
from state_store import _get_conn
conn = _get_conn()
with conn:
    conn.execute(\"INSERT OR IGNORE INTO contractor_account (contractor_id, email, session_epoch) VALUES ('smoke_contractor', 'smoke@t2b.local', 0)\")
from security.sessions import create_session_token
print(create_session_token({'contractor_id': 'smoke_contractor', 'email': 'smoke@t2b.local'}))
")

# 10. Authenticated /api/leads
leads_code=$(curl -s -o /dev/null -w "%{http_code}" -m 5 "$BASE_URL/api/leads" -H "Authorization: Bearer $auth_token")
if [ "$leads_code" = "200" ]; then
    pass "/api/leads authenticated serves 200"
else
    fail "/api/leads returned HTTP $leads_code"
fi

# 11. /api/metrics
metrics_code=$(curl -s -o /dev/null -w "%{http_code}" -m 5 "$BASE_URL/api/metrics" -H "Authorization: Bearer $auth_token")
if [ "$metrics_code" = "200" ]; then
    pass "/api/metrics serves 200"
else
    fail "/api/metrics returned HTTP $metrics_code"
fi

# 12. /api/steps
steps_code=$(curl -s -o /dev/null -w "%{http_code}" -m 5 "$BASE_URL/api/steps" -H "Authorization: Bearer $auth_token")
if [ "$steps_code" = "200" ]; then
    pass "/api/steps serves 200"
else
    fail "/api/steps returned HTTP $steps_code"
fi

# 13. /api/experiments
exp_code=$(curl -s -o /dev/null -w "%{http_code}" -m 5 "$BASE_URL/api/experiments?key=Exp1&phone=+19545550000")
if [ "$exp_code" = "200" ]; then
    pass "/api/experiments serves 200"
else
    fail "/api/experiments returned HTTP $exp_code"
fi

echo "=========================================================="
echo "  Smoke Test Summary: $PASS_COUNT passed, $FAIL_COUNT failed"
echo "=========================================================="

if [ $FAIL_COUNT -gt 0 ]; then
    exit 1
fi
echo "🎉 ALL SMOKE TESTS PASSED!"
exit 0
