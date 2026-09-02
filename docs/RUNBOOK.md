# T2B Engine — Operations Runbook

This is the single source of truth for keeping the deployed service alive, backed up,
and recoverable. Written for a non-expert operator (it should be readable by the
contractor who owns the box). If a numbered step doesn't match what you see, stop and
call the person who wrote this.

---

## 1. What it is

- **One process** serves everything: inbound SMS/Telegram webhooks, the API
  (auth/leads/usage/billing), and the static frontend (landing page + contractor portal).
- **One file of state**: `user_state.db` (SQLite, WAL mode). All leads, contractors,
  conversations, credits, and payments live here. This file IS the business.
- Default config is **fail-fast in production**: if any required key is missing,
  the app refuses to start with a loud error rather than half-working.

## 2. Deploy (Docker — recommended)

```bash
cd /home/roni/Roni_workspace/t2b

# 1. Create .env from the example and fill in real keys (see §6)
cp .env.example .env && nano .env

# 2. Build and start
docker compose up -d --build

# 3. Verify
curl -s http://localhost:5000/health      # → {"status":"healthy",...}
curl -s -o /dev/null -w "%{http_code}\n" http://localhost:5000/   # → 200 (landing page)
```

**Why the DB survives restarts:** `docker-compose.yml` sets `T2B_DB_PATH=/app/data/user_state.db`
and mounts the named volume `app_data` there. Do NOT remove the volume line — removing it
wipes every lead, credit and conversation on the next `docker compose down` (this was
the #1 data-loss foot-gun found in the ops pass).

**TLS:** port 5000 is plain HTTP by design. Put it behind a TLS reverse proxy
(Caddy is easiest: `your-domain.com -> 127.0.0.1:5000`, automatic certs) and set
`ALLOWED_ORIGINS=https://your-domain.com` in `.env`.

## 3. Run without Docker (dev)

```bash
cd /home/roni/Roni_workspace/t2b/roofing-lead-bot
python3 main.py migrate        # ensure schema (idempotent, safe to re-run)
python3 main.py seed           # demo contractor (demo@t2b.test / demo1234, 15 credits) + sample leads
python3 main.py serve --port 5000 --threads 8
```

## 4. Backup & restore

**Backup runs automatically** every day at 03:33 (cron:
`scripts/t2b_backup.sh`) and keeps the newest **14** files in
`roofing-lead-bot/backups/`. Manual run:

```bash
./scripts/t2b_backup.sh
```

The backup is a WAL-checkpointed `sqlite3 .backup` — safe even while the app is running.
Verify a backup with:

```bash
sqlite3 roofing-lead-bot/backups/user_state_backup_YYYYMMDD_HHMMSS.db "SELECT COUNT(*) FROM contractor_account;"
```

**Restore drill** (proven 2026-09-02: source==restored, 23/23 rows):

```bash
# 1. Stop the app  (docker compose down  |  or Ctrl-C on main.py serve)
# 2. Keep the current DB out of the way, place the backup
cp user_state.db user_state.db.broken
cp backups/user_state_backup_YYYYMMDD_HHMMSS.db user_state.db
# 3. Start the app and verify
curl -s http://localhost:5000/health
# 4. Only delete user_state.db.broken once you've confirmed the app works
```

Cron lines installed (2026-09-02):
```
33 3 * * *  /home/roni/Roni_workspace/t2b/scripts/t2b_backup.sh
*/2 * * * * /home/roni/Roni_workspace/t2b/scripts/t2b_alert.sh
```

## 5. Down-alert

`scripts/t2b_alert.sh` checks `/health` every 2 minutes; it fires **once** on the first
failure and again on recovery. Without a webhook it runs log-only (harmless). To get
Telegram alerts:

```bash
# 1. In Telegram, message @BotFather -> /newbot -> copy the token and your chat_id.
# 2. Edit .env (or export in the cron command):
export T2B_HEALTH_URL=http://localhost:5000/health
export T2B_ALERT_WEBHOOK="https://api.telegram.org/bot<TOKEN>/sendMessage?chat_id=<CHAT_ID>"
# 3. Test it: stop the app, wait up to 2 minutes, expect one 🚨 message.
```

Any webhook URL works (ntfy, Slack-compatible endpoints get the message as `text=`).

## 6. Keys & secrets

Required in production (see `roofing-lead-bot/config.py`): `OPENROUTER_API_KEY`,
`STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`,
`TWILIO_MESSAGING_SID`, `TELEGRAM_BOT_TOKEN`, `TELEGRAM_WEBHOOK_SECRET`,
`SESSION_SECRET`, `ALLOWED_ORIGINS`.

Optional: `FINDYMAIL_API_KEY`, `APOLLO_API_KEY`, `CALENDLY_BASE_URL`,
`CREDITS_PER_PAYMENT` (default 5 — credits granted per completed payment),
`T2B_DB_PATH` (default `user_state.db`), `T2B_FRONTEND_DIR`.

- Never commit `.env` or real keys. Everything in `.env.example` is a `*-placeholder`.
- `SESSION_SECRET` uses `secrets.token_hex(32)` if unset; set it explicitly in prod.
- **Key rotation:** change the key in `.env` → `docker compose up -d` → verify the
  affected integration with its test (SMS: send a real message; Stripe: a test-mode
  checkout via the portal).

## 7. Billing: test mode → live

**Development** (ENVIRONMENT=development): the Stripe webhook accepts "simulated"
events (any JSON body). Use this to test the credit flow without real money.

**Production** (ENVIRONMENT=production): simulated events are **rejected with 503** —
only signature-verified events are processed. This was deliberate: previously the
webhook treated any anonymous POST as a payment.

Live cut-over steps:
1. Stripe Dashboard → Developers → Webhooks → add endpoint
   `https://<your-domain>/webhooks/stripe`; subscribe to
   `checkout.session.completed` and `invoice.payment_succeeded`.
2. Copy the signing secret into `STRIPE_WEBHOOK_SECRET`.
3. `docker compose up -d`, post a real test event from the Stripe dashboard and watch
   the log for `Payment credited: contractor=... +N credits`.

**What a payment does:** the payment link created by the bot/portal carries metadata
(`contractor_id`, `credits` default = `CREDITS_PER_PAYMENT`, `lead_id` if a lead is
being unlocked). On `checkout.session.completed` the webhook applies all of it in one
atomic transaction: contractor gets +N credits, the named lead is unlocked. Dedup is by
Stripe event id, so Stripe's retried deliveries can never double-credit.

## 8. Day-2 troubleshooting

| Symptom | Check |
|---|---|
| App won't start in prod | `docker compose logs app` — it lists the missing keys; add to `.env` |
| LLM stops answering but bot still replies | `openrouter_breaker` opened after 5 failures — it recovers after 30s cooldown; meanwhile the bot sends the "Would you like: 1. Buy now / 2. Schedule a call" fallback. Check OpenRouter dashboard/credit balance. |
| SMS comes in, no reply | `docker compose logs app` — look for signature warnings, `Rate limit exceeded`, or webhook URL misconfiguration in Twilio console (the Twilio webhook URL must be `https://<domain>/webhooks/twilio-sms`) |
| Contractors credited but lead not unlocked | lead_id must exist in the `lead` table; check `docker compose logs app` for `lead_unlocked=False` |
| Payments never arrive | Stripe webhook endpoint secret mismatch, or the endpoint isn't subscribed to the events in §7 |

## 9. What the tests know

`cd roofing-lead-bot && python3 -m pytest tests` — 44 tests covering: auth, CSRF,
rate limiting, OTP abuse, transactional lead unlock (atomic credits), referral caps,
subscription tiering, Twilio/Telegram channel adapters, state persistence, circuit
breakers (sync + async + LLM path), Stripe webhook (idempotency, production gate,
crediting, unlocking). `cd verify && python3 verify_*.py` — the six deployment gates.
