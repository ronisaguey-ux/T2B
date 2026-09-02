# T2B Engine — Integration & Deployment Handoff v1.0.0

**Branch:** `integration/v1` (merged to local `main` — NOT pushed to remote)  
**Date:** September 2, 2026  
**Test Status:** 120/120 pytest passing · 13/13 smoke tests green · Probe p50: Webhook 2.33ms / Portal 2.46ms

---

## 1. Executive Summary of Changes

All 11 batches (B0 through B10) of the T2B Engine Upgrade & Backend-Frontend Integration Plan have been successfully executed:

- **B0 Baseline**: Clean test harness, `user_state.db` isolation, 49 baseline tests.
- **B1 Frontend Finish**: 10 production pages, zero CDN dependencies, self-hosted WOFF2 fonts, API client CSRF injection.
- **B2 Money & Billing**: Locked 3-tier pricing ($5/3cr, $15/10cr, $50/40cr), 7-day trial, dispute flow, atomic credit transactions.
- **B3 Security**: Signed double-submit CSRF, Argon2id auth, rate limiting (auth, webhook, escalation), 10DLC OTP dedicated sender.
- **B4 TCPA Compliance**: Consent gating for outbound SMS, STOP opt-out revocation, 8am-9pm quiet hour enforcement.
- **B5 Latency**: Asynchronous reply pipeline (<250ms webhook ack), 2-door routing (DeepSeek + Gemini), passive WAL checkpoints.
- **B6 Pipeline v2**: 3-stage qualification pipeline (Preflight, Spotlighting, Deep extraction), deterministic scoring (8 signals, 0-100), golden eval gate.
- **B7 Speed-to-Lead & Sequences**: 3-layer ACK, S0-S5 cadence scheduler, returning lead slot carry-forward, enrichment gate (score >= 45).
- **B8 OSS Replacements**: PII-safe email validation (`email-validator` + `dnspython` MX probes), fuzzy dedupe at ingress (`rapidfuzz`).
- **B9 Analytics & Monitoring**: Events store with strict PII whitelist, `/api/metrics` M1-M12 + 8-stage funnel, alerts A1-A7, retention purge.
- **B10 Final Verification**: 13-point smoke battery (`scripts/smoke.sh`), documentation refresh, local merge to `main`.

---

## 2. Pre-Deployment Action Items for Owner

Before pushing `main` to production:

- [ ] **1. Populate Production Secrets in `.env`**:
  - `ENVIRONMENT=production`
  - `TWILIO_ACCOUNT_SID`, `TWILIO_AUTH_TOKEN`, `TWILIO_MESSAGING_SID`, `T2B_SMS_FROM`, `T2B_OTP_FROM`
  - `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_STARTER_PRICE_ID`, `STRIPE_GROWTH_PRICE_ID`, `STRIPE_PRO_PRICE_ID`
  - `DEEPSEEK_API_KEY`, `GEMINI_API_KEY`
  - `SESSION_SECRET`, `CSRF_SECRET` (generate using `python3 -c "import secrets; print(secrets.token_hex(32))"`)
  - `ALLOWED_ORIGINS=https://your-production-domain.com`

- [ ] **2. Database Schema Migration**:
  ```bash
  cd /home/roni/Roni_workspace/t2b/roofing-lead-bot
  python3 main.py migrate
  ```

- [ ] **3. Install Production Cron Jobs**:
  ```bash
  crontab -e
  # Add entries from docs/RUNBOOK.md §4 (backup, alerts, digest, retention purge)
  ```

- [ ] **4. Run Smoke Verification Battery**:
  ```bash
  /home/roni/Roni_workspace/t2b/roofing-lead-bot/scripts/smoke.sh
  ```

- [ ] **5. Push Main to Remote**:
  ```bash
  git checkout main
  git push origin main
  ```
