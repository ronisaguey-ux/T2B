# T2B Engine — Security Audit (research agent #5)

Date: 2026-09-02 · Scope: `roofing-lead-bot` Flask 3.1 app, auth, webhooks, SQLite state, frontend portal, infra.
Method: deep code read of `app.py`, `api/*`, `security/*`, `src/channels/*`, `state_store.py`, `config.py`,
`ai_conversation.py`, `closing.py`, `lead_enrichment.py`, API portal JS/HTML, Docker/deploy files.
No repo files modified (report only). Line numbers are from the current `main` tree.

---

## Findings summary

| Severity | ID | File:Line | Issue | Fix | Effort |
|---|---|---|---|---|---|
| **Critical** | C-01 | app.py:262-272 | Stripe webhook dev-mode bypass: `whsec` placeholder + `ENVIRONMENT=development` (the shipped `.env`!) → any unsigned POST mints credits for any `contractor_id` | Always require a real signature; a placeholder/missing secret rejects in ALL environments (or only via explicit `ALLOW_MOCK_WEBHOOKS=1` dev flag) | S |
| **Critical** | C-02 | app.py:211-214, src/channels/telegram.py:20-27 | Telegram `secret-token` gate fail-open: check is `if settings.telegram_webhook_secret:` — empty secret skips it, `.env` ships `placeholder` as the "secret" — anyone can POST webhooks mid-flight when keys are empty/placeholder | Fail-closed: 403 unless a real (non-placeholder) secret is configured AND token matches; gate on environment too | S |
| **Critical** | C-03 | app.py:228-237, state_store.py:242-255 | `/start <token>` lead upgrade with unvalidated token — SQL `LIKE '%<token>%'`; a token containing `%` (any Telegram user can send `/start %`) rewrites `channel_key` to attacker chat_id for EVERY user_state row; also guessable plain-text tokens can hijack another lead's conversation | Store lead_token in a dedicated column (JSON1 `json_extract` or token table); validate token format/prefix (e.g. `tl_` + 8 hex); escape `%`/`_` in LIKE | M |
| **Critical** | C-04 | frontend/app/index.html:263-306 | Stored XSS in contractor portal: all lead fields (`company`, `contact`, `service`, `urgency`, `phone`, `email`) interpolated into `innerHTML` with NO escaping — and lead data is explicitly expected to be adversarial (lead_sourcing.py:99-112 mock cases contain `<script>` payloads); CSP allows `script-src 'unsafe-inline'` | Escape every interpolation (build DOM with `textContent`, or `escapeHtml()`); drop `'unsafe-inline'` from script-src; output-encode lead fields at the API too | S |
| **High** | H-01 | security/sessions.py:11, security/csrf.py:13 | Known-default session/CSRF secrets (`dev-session-token-fallback-local-testing-only`) used whenever `SESSION_SECRET` is unset — anyone with the source can forge any contractor session; chains with `g.contractor_id or "demo_contractor_1"` fallbacks (api/leads.py:92) | Remove fallbacks; raise on load if missing; dev-only via explicit env flag; same for CSRF secret | S |
| **High** | H-02 | api/leads.py:98,128,154,232,235,240,262 | `OR tenant_id = 'default'` on every lead query: any authenticated contractor (5 free credits, unverified register) can list/unlock/delete/dispute the entire pooled lead DB; teaser rows expose company/service/urgency/pipeline data of every other contractor; leads imported via `main.py:115` all land in `'default'` | Remove the blind `'default'` clause; scope query to real tenancy; if a public pool is intended, it must be its own gated resource (no per-tenant delete/dispute) | M |
| **High** | H-03 | api/leads.py:244-305 | Free-unlock loop: dispute refunds 1 credit but leaves `is_unlocked=1` (line 278-290) — unlock → dispute → keep full lead PII + credit back (one free lead per dispute); every registration gets 5 free credits (api/auth.py:37) with no verification | Revoke unlock on accepted dispute (`is_unlocked=0`) or refund only when payment was real; require proof (call log) for auto-refund | S |
| **High** | H-04 | api/auth.py:14,79,129 | No rate limiting on register / login / request-otp: password brute-force, mass account creation (5 credits each = free-credit loop), SMS/OTP spam cost abuse against the Twilio account; register returns 409 → account enumeration | Per-IP + per-target token-bucket (reuse TokenBucketRateLimiter or a shared in-memory/db rate store) on all three routes; add email/phone verification | S-M |
| **High** | H-05 | app.py:118 vs app.py:293-302 | Pay-then-never-credited: SMS buy flow sets metadata `{"buyer": phone}` but the webhook looks for `meta["contractor_id"]`, then falls back to the Stripe `customer` id (`cus_*`) which matches no `ct_*` contractor — money collected, credits never applied (and the log line even claims credit success) | Bind metadata as `contractor_id` at link creation; match on legit key only; log `credited=False` loudly; alert on unpaid-but-completed sessions | S |
| **Medium** | M-01 | frontend/assets/api.js:131-134 | Silent mock falls-back on ANY live-API failure: an unauth'd visitor to `/app/` gets a fully rendered fake dashboard ("unlock success", fake credits); transient 401/5xx silently swaps in fake lead data — deception and hides real errors; `/app/?mock=1` enables the fake portal at will | Remove fallback (or hard-gate behind `import.meta.env.DEV`/build flag); show real error states; keep mock only in `?mock=1` dev mode | S |
| **Medium** | M-02 | security/otp.py:10,54 | OTP store is in-memory per-process (lost on restart, no cross-process lock) and the code is logged at INFO when channel is not sms/phone (`code={code}`) ; also `/auth/verify-otp` returns "success" but never issues a session — OTP path is a dead end (frontend redirects to /app/ with no token) | Store hashes in SQLite (or at least redact logs — never log OTP); issue session token on verify success; cap request-otp per target | S |
| **Medium** | M-03 | api/auth.py:72,122 | Session cookie `secure=False` even when HSTS is advertised — cookie sent over plaintext HTTP if one request hits HTTP | Set `secure=True` when `ENVIRONMENT=production` (and redirect HTTP→HTTPS) | S |
| **Medium** | M-04 | main.py:39-91, frontend/auth/index.html:26-32 | Demo credentials `demo@t2b.test` / `demo1234` are advertised on the live auth page with an "Autofill" button; `cmd_seed` creates the real login (`INSERT OR REPLACE demo_contractor_1`); if ever seeded in production, "demo" is a working account with 15 credits + pool access | Never seed demo accounts in production; remove demo autofill banner from prod build; guard `seed` command | S |
| **Medium** | M-05 | state_store.py (whole), user_state.db, backups/ | PII at rest: plaintext SQLite (phones, emails, addresses, budgets, full conversation JSON, `handoff_collected_fields`) — file mode 644 world-readable, `-wal`/`-shm` alongside; backups `backups/user_state_backup_*.db` also 644 plaintext backups of everything (14 kept) | chmod 600 + dir 700; encrypt backups (age/gpg); treat DB+WAL as secrets in backups/DR; consider column-level encryption for PII | M |
| **Medium** | M-06 | orchestrator.py:31, supervisor_handoff.py:192, app.py:103, state_store.py:151 | PII in logs: full message text (80 chars), collected_fields payload (name/email/phone/address), phone numbers per persist/save log lines | Log channel keys/PII masked (e.g. `+1•••1234`); never log full collected fields or OTP codes | S |
| **Medium** | M-07 | config.py:38 | `environment: str = "development"` default: any deployment that doesn't set ENVIRONMENT silently gets ALL the dev paths (mock Stripe webhook, fail-open channel checks, no prod key validation) | Default to `production`, or make `environment` required (no default), or fail-fast when in production-like conditions | S |
| **Low** | L-01 | app.py:190,223 | Idempotency fallback uses Python `hash()` (randomized per process; changes across restarts) — duplicates can slip through after restart, and the log reveals compound keys | Use `hashlib.sha256` of the raw body or require provider message IDs always | S |
| **Low** | L-02 | state_store.py:184-201 | `check_and_record_event` fail-open: on DB error returns `True` (treats event as processed) → transient SQLite error can double-credit a Stripe event | Return `False` on error (or raise) and let caller 5xx; retry the idempotency insert | S |
| **Low** | L-03 | state_store.py:49-58, src/channels/adapter.py:12-26, app.py:38-52 | Unbounded in-memory dicts for rate limiters keyed by attacker-influenced ids (phone/chat/tenant) → slow memory leak via webhook traffic | LRU-cap the maps or back them with SQLite | S-M |
| **Low** | L-04 | state_store.py:79-84, 28-43 | `processed_events` and `outbound_messages` grow forever; periodic WAL checkpoint thread holds nothing but no retention job | Add retention job (delete events >30d, old outbound rows) | S |
| **Low** | L-05 | app.py:247-252 | `/webhooks/twilio-email` logs the entire payload at INFO (could contain PII) and accepts any POST unauthenticated | Remove payload logging; add signature validation or restrict to internal use | S |
| **Info** | I-01 | .gitignore, repo history | `.env` never committed (verified via `git log -S` on real secret prefixes) — OK; remote is `github.com/ronisaguey-ux/T2B` — repository visibility not verifiable from this box; keep the repo private and rotate keys shown in `roofing-lead-bot/.env` | Set repo private; keep real keys out of every artifact | S |

**What is already fixed / solid (verified):**
- Stripe prod gate *exists* (app.py:264-268 rejects placeholder+production) but is bypassable in any non-`production` env — see C-01.
- Static frontend path-traversal guard is correct (app.py:339-351: `normpath` + prefix check + directory→`index.html` resolution; covered by tests/test_static_serving.py) — FIXED ✓ (commit `edf1903`).
- SQL injection: none found — all queries valid, parameterized (only `key_col` f-string built from PRAGMA table_info, not user input).
- CSRF: double-submit signed token on all mutating API routes (`csrf_protect`), tests pass — present ✓ (bearer-exempt per design).
- Passwords: Argon2id (64 MiB, t=2) — good.
- OTP brute force: 5 attempts + 15-min lockout per target — present (but request endpoint unguarded — H-04).
- Security headers: CSP/HSTS/nosniff/frame-ancestors DENY/CORS allow-list — good (CSP `unsafe-inline` weakens XSS defense — see C-04).
- Docker: non-root `appuser:10001` (Dockerfile:16-27), HEALTHCHECK, `dumb-init`, prod ENV — good.
- Inbound SMS/Telegram: per-user token-bucket rate limits (10 burst/1 per sec) — good.
- Outbound channel rate limiters per tenant+channel — good.
- Stripe webhook event-id idempotency (`processed_events`) — present (fail-open caveat L-02).
- Secret hygiene: real keys only in gitignored `.env`.

---

## Detailed findings

### Critical

#### C-01 — Stripe webhook can be spoofed to mint credits whenever `ENVIRONMENT != production` (current `.env` is `development`)
`app.py:262-272`. The gate only rejects a placeholder/empty secret *if* `settings.environment.lower() == "production"`. Otherwise it reads the body as JSON and accepts it with `event = {...}` built from **the attacker's own JSON**. In dev mode ANY POST to `/webhooks/stripe` with:
```json
{"id":"evt_x","type":"checkout.session.completed","data":{"object":{"metadata":{"contractor_id":"<any ct_ id>","credits":"999999"}}}}
```
unconditionally calls `apply_payment_credit()` (app.py:302). The shipped `/home/roni/Roni_workspace/t2b/.env` sets `ENVIRONMENT=development` and `STRIPE_WEBHOOK_SECRET=whsec_placeholder` — exactly the attack shape. The README run mode (`python3 roofing-lead-bot/main.py serve`) inherits this. Idempotency only blocks re-sent ids, the attacker varies `evt_x`.
Fix: treat a placeholder/missing secret as **fatal in all environments except an explicit `ENVIRONMENT=test` + `ALLOW_MOCK_WEBHOOKS=1` pair**, and never accept unsigned events otherwise. Also verify `metadata.contractor_id` exists in `contractor_account` before crediting.

#### C-02 — Telegram webhook authentication is optional (and the current "secret" is the literal string `placeholder`)
`app.py:211-214`: `if settings.telegram_webhook_secret:` — verification is *skipped entirely* when the secret is unset; with the shipped `.env` the secret is `placeholder`, which is public knowledge from the source and `.env.example`. `TelegramAdapter.verify_signature` (src/channels/telegram.py:20-27) correctly uses `hmac.compare_digest`, so the mechanic is right — the *gating* is wrong. An attacker POSTing `X-Telegram-Bot-Api-Secret-Token: placeholder` gets full webhook processing: LLM calls (cost), `/start` deep-link upgrades (C-03), and replies to arbitrary chat ids. Same fail-open pattern for Twilio (app.py:181: `if settings.twilio_auth_token and not ...`).
Fix: fail-closed — if no secret configured, 403 in every environment; reject placeholder strings (`placeholder`, `whsec_placeholder`, `.env.example` values); same pattern for the Twilio secret.

#### C-03 — Lead "/start" deep-link mass channel-key takeover via SQL `LIKE` wildcard
`app.py:228-237` → `TelegramAdapter.handle_start_payload` (src/channels/telegram.py:66-76) → `state_store.upgrade_lead_to_telegram` (state_store.py:242-255):
```python
"UPDATE user_state SET channel = 'telegram', channel_key = ? WHERE channel_key = ? OR state_json LIKE ?",
(chat_id, lead_token, f"%{lead_token}%")
```
Two problems: (1) the token is **unvalidated** — a real Telegram user can send `/start %` to the bot; the `LIKE '%%%'` pattern matches **every row** and rewrites all `channel_key`s to the attacker's chat_id (global state takeover / denial for every remaining SMS lead); `_` similarly over-matches single characters; (2) tokens are exposed in invite links (`make_invite_link`, src/channels/telegram.py:9-11) and nothing verifies they were issued for this bot/lead — guessing or reusing a token claims the lead's state and conversation history.
Fix: store `lead_token` in a dedicated indexed column (`ALTER TABLE` + JSON1 `json_extract(state_json,'$.lead_token')` or a `lead_tokens` table) and update by exact match; reject tokens that don't match an allowed charset/length; record who claimed it and don't allow re-bindings to a different chat once bound.

#### C-04 — Stored XSS in the contractor portal
`frontend/app/index.html:263-306` — `renderLeads()` builds `tbody.innerHTML` with raw template interpolation of `l.company`, `l.contact`, `l.service`, `l.urgency`, `l.phone`, `l.email`. None are escaped. These strings come from the `lead` table's `lead_data` JSON, which is populated by CSV import (`main.py:114-116`) from files that may be data-purchased/scraped sources — the project's own adversarial fixture in `lead_sourcing.py:106-112` includes `<script>alert(1)</script>` and `<img src=x onerror=alert(1)>` values. CSP is `script-src 'self' 'unsafe-inline'` (app.py:73-77), so inline event handlers injected via `<img onerror>` execute. Impact: full portal account takeover for any contractor who views a malicious lead (session/CSRF cookies are same-origin, so XSS = authenticated API calls — lead PII, credits, settings).
Fix: escape every value when rendering (build elements with `textContent`), encode at the API boundary too, and remove `'unsafe-inline'` from `script-src` (convert inline scripts in the frontend to external files).

### High

#### H-01 — Built-in default session-secret (forgable sessions)
`security/sessions.py:11` — `settings.session_secret or "dev-session-token-fallback-local-testing-only"` and `security/csrf.py:13` — `"dev-insecure-session-secret-csrf"`. Whenever `SESSION_SECRET` is absent (any deployment where `ENVIRONMENT=production` validation is not hit), the secret is known from source → attacker signs any payload, e.g. `{"contractor_id":"ct_<victim>"}`, and becomes that contractor; or `{"email":"x"}` with no ids → `g.contractor_id or "demo_contractor_1"` (api/leads.py:92, api/subscription.py:12) degrades to the demo account. Note the current `.env` does set a real 64-char `SESSION_SECRET`, so the live case is mitigated — the fallback is the hazard.
Fix: `Settings` validation must raise when `session_secret` is empty in *any* environment (or a dev secret from env is explicit and checked-in code never contains a usable default).

#### H-02 — "default" tenant clause exposes (and lets you modify) every pooled lead
`api/leads.py:98` (`... OR tenant_id = 'default'`), same in `get_lead` (128), `unlock_lead` (154), `lead_action` (232/235/240), `lead_dispute` (262), and `main.py:115` seeds **all** imported CSV leads into `'default'`. Any authenticated contractor (register is open + 5 free credits) reaches every lead in the pool: masked teasers still disclose company, service scope, urgency, quality score, price tier (competition intel), and paying 1 credit exposes full PII of the underlying homeowner/business; `delete`/`archive` work cross-tenant too.
Fix: tie pool access to explicit entitlement (e.g. `lead.pool_id` + per-contractor pool leases); restrict mutations to owned rows; drop the bare `'default'` catch-all.

#### H-03 — Dispute path refunds the credit but never un-locks the lead
`api/leads.py:244-305`: `lead_dispute` sets `status='disputed'` and, when `is_unlocked`, adds +1 credit (278-290). The `UPDATE lead SET is_unlocked=1` from the original unlock is never reverted. Result: unlock (buy PII) → dispute → credit back, and you keep the unlocked full contact data. Each lead can be disputed once, but with H-04's mass registration this is a free-lead rotation. 
Fix: on an approved dispute set `is_unlocked=0` (and re-mask) or issue the refund only as a coupon limited to future unlocks; require an audit trail of the refund.

#### H-04 — No rate limiting on auth endpoints: brute force, mass signup, SMS-bomb cost abuse
`api/auth.py:14` (register), `:79` (login), `:129` (request-otp). Nothing bounds:
- password brute-force on `/auth/login` (Argon2 means ~3-5 guesses/s per connection, but with zero limits + no lockout it's only a matter of time; account enumeration via the 409 on register);
- mass account creation: each account = 5 free credits, unverified email/phone, that feed real paywalled leads (H-02/H-03) — a free-credit infinite loop;
- `/auth/request-otp` with arbitrary `target` — attacker controls the phone numbers, so they burn Twilio SMS cost directly, and OTP is dispatched (security/otp.py:46-52) without per-target or per-IP caps.
Fix: IP + per-account/per-target token buckets for all three; stronger verification for credit-granting actions (e.g. verified phone before credits; cap credits pending verification).

#### H-05 — Paid SMS purchases never credit the buyer
`app.py:118` creates the PaymentLink with `metadata={"buyer": user_number}`; the webhook (app.py:293-302) reads `meta.get("contractor_id")` (missing!) and falls back to `data_obj.get("customer")` — the Stripe `cus_*` id, which doesn't exist in `contractor_account` (`ct_*`). `apply_payment_credit` then returns `credited=False` with no error, and the info log at 306-309 prints "Payment credited ... +5 credits" — a false success. Real customers pay and get nothing; operators get no alert.
Fix: create the link with `metadata={"contractor_id": <resolved contractor or phone-key>}` (map phone→contractor at `buy` time), log `credited=False` as an error, and spike an alert on `checkout.session.completed` with no matching contractor (Stripe "customer created without metadata" check).

### Medium — notes (details above in the table)
- M-01 mock fallback / `?mock=1` fake dashboard (`assets/api.js:131-134`).
- M-02 OTP storage in-memory + OTP codes logged (`security/otp.py:10,54`); verify-otp issues no session.
- M-03 session cookie `secure=False` (`api/auth.py:72,122`).
- M-04 live demo-account advertising + seed (`frontend/auth/index.html:26-32`, `main.py:39-91`).
- M-05 plaintext PII at rest, 644 perms on `user_state.db` / WAL / backups.
- M-06 PII in logs (message text, collected fields, phone keys).
- M-07 `environment` defaults to `development` (config.py:38) — the root cause of C-01/C-02's easy exit from the prod gate.

### Low — details above in the table (L-01..L-05: hash()-fallback idempotency, event-store fail-open, unbounded limiter dicts, no retention, unbounded log of email webhook payload).

---

## Recommended priority order for remediation (1-2 days of focused work)
1. C-01 strips the free-credit money printer; make `environment` required (M-07) and placeholder secrets always fatal.
2. C-02/C-03 close the webhook spoofing + `/start` mass-takeover paths (fail-closed checks + token column with exact-match).
3. C-04 escape portal render + CSP hardening.
4. H-04 + H-01: gate auth endpoints, remove default secrets; then H-02/H-03 access-control and dispute-refund fix.
5. H-05 aliasing fix (wire metadata key properly) and M-05 encryption/perms of PII at rest.

*Audit completed 2026-09-02. No repo files were modified.*
