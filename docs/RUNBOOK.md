# T2B Engine — Operations Runbook v1.0.0

This is the single source of truth for keeping the deployed service alive, backed up,
monitored, and recoverable.

---

## 1. System Architecture

- **Single unified process**: Waitress WSGI HTTP server runs the entire platform:
  - Inbound SMS/Telegram webhooks (fast ack <250ms)
  - Async worker queue draining in background threads
  - APScheduler interval scheduler for sequence cadence (S0-S5 + d45) and quiet-hour compliance
  - REST API (`/api/auth`, `/api/leads`, `/api/billing`, `/api/metrics`, `/api/steps`, `/api/experiments`)
  - Static frontend delivery (10 HTML pages, CSS variables, self-hosted WOFF2 fonts)
- **Single state store**: `user_state.db` (SQLite, WAL mode, passive background checkpointing every 300s).
- **Default thread allocation**: `threads=24` (Waitress default in `cmd_serve`).

---

## 2. Quick Deploy & Run

### Production Start (Single Process)
```bash
cd /home/roni/Roni_workspace/t2b/roofing-lead-bot

# 1. Run migrations (idempotent, safe to re-run anytime)
python3 main.py migrate

# 2. Start server with 24 worker threads
python3 main.py serve --host 0.0.0.0 --port 5000 --threads 24
```

### Smoke Test Verification
```bash
/home/roni/Roni_workspace/t2b/roofing-lead-bot/scripts/smoke.sh
```

---

## 3. Environment Variables Reference

### Core & Security
| Variable | Default / Example | Description |
|---|---|---|
| `ENVIRONMENT` | `production` | Set to `production` in live deployments, `development` locally. |
| `SESSION_SECRET` | 32-char hex | Secret key for signing contractor session tokens. |
| `CSRF_SECRET` | 32-char hex | Secret key for signing double-submit CSRF tokens. |
| `ALLOWED_ORIGINS` | `http://127.0.0.1:5000` | Comma-separated CORS allowed origins. |

### AI & Model Routing (Two-Door Routing)
| Variable | Default / Example | Description |
|---|---|---|
| `DEEPSEEK_API_KEY` | `sk-...` | Primary LLM key for text & photo classification and extraction. |
| `GEMINI_API_KEY` | `AIza...` | Key for audio/video media analysis and fallback routing. |
| `T2B_MODEL` | `deepseek-v4-flash-vision` | Model ID for text/vision turns. |
| `T2B_GEMINI_MODEL` | `gemini-3.1-flash-lite` | Model ID for audio/video media turns. |
| `T2B_ROUTER_KEYS` | JSON map (optional) | Router configuration for multi-provider failover. |
| `T2B_DAILY_LLM_BUDGET`| `25.00` | Daily spend ceiling in USD before circuit throttling. |
| `COST_MODEL` | `{"input": 0.00014, ...}` | Token pricing override mapping. |

### Channels & Compliance (TCPA & SMS)
| Variable | Default / Example | Description |
|---|---|---|
| `TWILIO_ACCOUNT_SID` | `AC...` | Twilio Account SID. |
| `TWILIO_AUTH_TOKEN` | `...` | Twilio Auth Token (used for HMAC webhook signature verification). |
| `TWILIO_MESSAGING_SID`| `MG...` | Twilio Messaging Service SID. |
| `T2B_SMS_FROM` | `+1...` | Primary outbound SMS E.164 phone number. |
| `T2B_OTP_FROM` | `+1...` | Dedicated 10DLC OTP phone number for auth codes. |
| `TELEGRAM_BOT_TOKEN` | `...` | Telegram Bot API token. |
| `TELEGRAM_WEBHOOK_SECRET`| `...` | Secret token verified on incoming Telegram webhooks. |
| `ALLOW_MOCK_WEBHOOKS` | `0` | Set `1` only during test suites to allow test webhook posts without signature. |
| `T2B_ESCALATION_RATE_LIMIT`| `10` | Max escalation transfers allowed per 60 minutes. |

### Billing (Stripe)
| Variable | Default / Example | Description |
|---|---|---|
| `STRIPE_SECRET_KEY` | `sk_live_...` | Stripe secret API key. |
| `STRIPE_WEBHOOK_SECRET`| `whsec_...` | Stripe webhook signing secret. |
| `STRIPE_STARTER_PRICE_ID`| `price_...` | Price ID for Starter ($5 / 3 credits). |
| `STRIPE_GROWTH_PRICE_ID` | `price_...` | Price ID for Growth ($15 / 10 credits). |
| `STRIPE_PRO_PRICE_ID` | `price_...` | Price ID for Pro ($50 / 40 credits). |

---

## 4. Production Cron Configuration

Install user-level crontab entries (`crontab -e`):

```cron
# 1. Daily WAL Backup at 03:33 UTC
33 3 * * * /home/roni/Roni_workspace/t2b/scripts/t2b_backup.sh >> /var/log/t2b_backup.log 2>&1

# 2. Down-alert probe every 2 minutes
*/2 * * * * /home/roni/Roni_workspace/t2b/scripts/t2b_alert.sh >> /var/log/t2b_alert.log 2>&1

# 3. Analytics & Metrics Alerts (A1-A6) every 5 minutes
*/5 * * * * RUN_MODE=0 /home/roni/Roni_workspace/t2b/roofing-lead-bot/scripts/t2b_metrics_alert.sh >> /var/log/t2b_metrics_alert.log 2>&1

# 4. Weekly Metrics Digest Sunday 18:00 UTC
0 18 * * 7 /home/roni/Roni_workspace/t2b/roofing-lead-bot/scripts/t2b_metrics_alert.sh --digest >> /var/log/t2b_digest.log 2>&1

# 5. Monthly Data Retention Purge (1st of month at 02:00 UTC)
0 2 1 * * /home/roni/Roni_workspace/t2b/roofing-lead-bot/scripts/t2b_purge.sh >> /var/log/t2b_purge.log 2>&1
```

---

## 5. Operations & Troubleshooting

| Alert / Symptom | Root Cause | Remediation |
|---|---|---|
| `A1_LATENCY_WARN` / `CRIT` | P50 latency > 300s or 900s | Check DeepSeek/Gemini API status, check background worker queue backlog in `outbound_messages`. |
| `A2_BREAKER_OPEN` | Circuit breaker tripped after 3 consecutive LLM failures | Check provider rate limits, API billing balance; wait 60s for automatic half-open probe. |
| `A3_COST_WARN` / `CRIT` | Cost per unlocked lead > $1.50 or $3.00 | Review token usage in `turn_metrics` and qualification score threshold. |
| `403 FORBIDDEN` on Twilio webhook | Invalid Twilio signature header | Confirm `TWILIO_AUTH_TOKEN` matches account and URL in Twilio console matches exact host. |
| Sequence steps not firing | Lead missing explicit consent | Ensure `lead.consent_at` timestamp is set; sequences are strictly consent-gated. |
| Database lock errors | Long-running write transaction | Confirm WAL mode is active (`PRAGMA journal_mode;` -> `wal`). Only passive checkpoints run during requests. |

---

## 6. Testing & Quality Gates

Run the complete 120-test suite across S0-S9:
```bash
cd /home/roni/Roni_workspace/t2b/roofing-lead-bot
python3 -m pytest tests -q
```
All 120 tests must pass.
