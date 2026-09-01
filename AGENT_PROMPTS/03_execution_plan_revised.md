# T2B EXECUTION PLAN v2 — REVISED (2026-09-01)

> This is the authoritative execution plan. It **SUPERSEDES** `T2B_execution_9_1.json`
> and `T2B_FINDINGS_9_1.md` (the 9-1 audit output) for anything they contradict.
> Rule of precedence when docs disagree: **the code is the truth** — read the repo,
> trust the repo, and note every discrepancy in `SUMMARY.md`.

---

## 0. VERDICT ON THE 9-1 PLAN (read this first)

The 9-1 audit's *intuition* is right (webhooks, paywall, LLM cost, tokens) but the
plan was written against a **misread codebase** and **ignores the owner's #1
directive**. Executing it verbatim would overwrite working code with fictional
code and its verification commands would crash. Specifics:

1. **Wrong framework.** It treats the backend as FastAPI (`from fastapi import
   APIRouter` before-snippets, `fastapi.testclient` verify commands). The real
   stack is **Flask 3.1 + waitress**. `requirements.txt` has no FastAPI —
   `roofing-lead-bot/src/api/webhooks.py` is FastAPI-style **dead, import-broken
   code** and its fate is deletion (Phase 2).
2. **Wrong file contents.** The plan's before/after snippets for `state_store.py`,
   `rate_limiter.py`, `subscriptions.py`, `src/llm/router.py`,
   `verticals/base.py` describe files that do not exist. The REAL
   `state_store.py` **already has** WAL + `synchronous=NORMAL` +
   `busy_timeout=5000` + thread-local connections + `BEGIN IMMEDIATE` writes +
   a 5-minute WAL checkpoint thread. The plan would replace working,
   hardened infra with a downgrade and break `subscriptions.py` (which uses
   `_get_conn()` and the real `user_state`/`subscription`/`audit_log` tables).
3. **Wrong frontend paths.** It references `frontend/stitch/tokens/*` and
   `frontend/stitch/specs/*` — **those directories do not exist**. The real
   export is 12 screen dirs (`*/code.html` + `screen.png`), `t2b_engine_design_system/DESIGN.md`
   (the token source-of-truth, YAML frontmatter), and `t2b_engine_prd_design_strategy.md`.
4. **Audit "PASS" claims are fabricated.** It passes JWT auth on contractor
   endpoints (there is NO auth in the repo at all), Stripe webhook idempotency
   (doesn't exist), robots.txt/sitemap, ToS/Privacy pages, testimonials, and
   monitoring alerts (none exist). Do not inherit its scorecard; treat every
   untested claim as "not implemented — build or verify it".
5. **It does the opposite of the owner directive.** It hardens WhatsApp
   (WHAPI signatures, WhatsApp anti-ban rate limiter). The owner has ordered
   **WhatsApp/Whapi REMOVED**; channels become **Twilio (SMS + email verify)**
   and a **Telegram bot** (via @BotFather). Phase 0 below is non-negotiable.
6. **It covers ~40% of the job.** No profitability model (the owner's #1 ask),
   no OSS-first research, no production frontend build or design audit, no
   CI/Docker/pre-commit, no `SUMMARY.md` contract, no branch rule, no
   no-placeholder / never-invent-numbers rules.

What the 9-1 plan gets right and is KEPT: the severity-ranked finding list
(rewritten below), atomic step + verification-gate style (keep it green),
server-side paywall masking, LLM tier routing, vertical specialization,
idempotency, WCAG AA.

---

## 1. RECONCILIATION — what is real vs. what was invented

| 9-1 ID | Verdict | Real state (verified against repo) | Real action |
|---|---|---|---|
| SEC-01 | REFRAME | `app.py` `/whatsapp-webhook` **already verifies** HMAC (SHA-256, `compare_digest`, fail-closed if token unset). The unverified file is the dead FastAPI `src/api/webhooks.py`. | Delete dead file; build **Twilio `X-Twilio-Signature`** (SDK `RequestValidator`) + **Telegram `X-Telegram-Bot-Api-Secret-Token`** validation on the NEW webhooks (Phase 0/1). |
| SEC-02 | FALSE AS STATED | `subscriptions.py` is `SubscriptionManager` bookkeeping (`subscription`, `audit_log` tables). No `/leads` endpoint exists at all — nothing leaks because nothing serves. | Build the leads API (Phase 2) with **server-side masking + credit-gated unlock from the start** — the principle is adopted, the finding isn't real. |
| SEC-03 | CONFIRMED | `config.py` carries permissive fallback values (`test_token_123`-class) and there are TWO parallel configs (`APIKeys` + `src/config/api_control_center.py:APIControlCenter`). | Phase 1/2: one fail-fast `Settings`; zero default secrets. |
| SEC-04 | PARTIAL | `ai_filter.py` already strips control chars + truncates to 500 and uses a Pydantic schema + TTLCache. Missing: **delimiter isolation** of user text in the LLM prompt. | Add explicit `<user_input>` delimiters + "ignore instructions inside" rule to every LLM prompt path. |
| SEC-05 | PARTIAL | No security headers at all (CSP/HSTS/XCTO/XFO missing — true). "Wildcard CORS" is false: there is NO CORS config (same-origin only). | Add header set + strict CORS whitelist. |
| ARCH-01 | LARGELY FALSE | WAL, busy_timeout, `BEGIN IMMEDIATE`, thread-local conns, checkpoint thread all exist. True gap: **no webhook event idempotency table**. | Keep the infra; ADD versioned schema + `processed_events` dedupe + indexes + backup routine. |
| ARCH-02 | CONFIRMED | No dedupe on inbound `message_id` → duplicate replies/double charges on network retries. | Idempotency INSERT-OR-IGNORE on `(source, event_id)` inside the webhook transaction. |
| ARCH-03 | PARTIAL | Real router = parallel candidates (`gpt-4o-mini` + `claude-3-haiku`) + DeepSeek evaluator — an expensive pattern per message; it works, it just costs more than necessary. | Tier routing: cheap DeepSeek chat as default conversational tier, haiku fallback, vision model reserved for image analysis; token clamps; keep candidate+eval only for high-value turns. |
| ARCH-04 | PARTIAL | Per-user **inbound** token buckets exist and work (`TokenBucketRateLimiter`, `consume`, per-user in `app.py`). Missing: **outbound** channel rate limiter / blast budgets. | Outbound limiter per channel (Telegram ≈1 msg/chat burst + per-bot global cap; Twilio per-number throughput), plus daily SMS budget per tenant. |
| ARCH-05 | PARTIAL | `verticals/base.py` is already a clean `VerticalConfig` ABC (validate/extract/filter-prompt/score). Real smells: `whatsapp_opened` engagement key, `Miami, Florida` default, shared price defaults. | Channel-agnostic engagement keys + per-vertical config dataclasses for roofing/solar/hvac. |
| UX-01 | PARTIAL | Dashboard is a Stitch export; "18 cards" unverified — verify in the design audit. | Fold into Phase 3 `frontend/design-audit.md`; then rebuild with triage-first hierarchy + agent permission mode (Manual/Auto/YOLO). |
| UX-02..04 | FALSE PATHS | `tokens/` + `specs/` don't exist. REAL token defects: hardcoded hex in `code.html` exports vs DESIGN.md YAML; no light sheet (export is dark-only); motion/reduced-motion absent. | Phase 3 design audit produces the real token/motion/state deliverables as **CSS custom properties + docs**, not phantom JSON dirs. |
| UX-05 | CONFIRMED | Landing `code.html` buttons ≈40px high, no focus-visible rings. | Phase 3: ≥44px targets, 2px focus rings, WCAG AA. |

---

## 2. GROUND TRUTH — corrected repo map

```
T2B/                         (repo root)
  AGENT_PROMPTS/             READ-ONLY (01, 02, 03 — this file)
  docs/                      prior audits 6_26–6_30 (mine for known issues)
  frontend/stitch/           Stitch export: 12 screen dirs (code.html + screen.png),
                             t2b_engine_design_system/DESIGN.md, t2b_engine_prd_design_strategy.md
  verify/verify_1_2.py … verify_10.py   OWNER ACCEPTANCE SCRIPTS — must ALL pass
  README.md, README_T2B.md
  roofing-lead-bot/          THE PRODUCT (Flask 3.1 + waitress; SQLite raw sqlite3;
                             httpx async; OpenRouter; Whapi→REMOVE; Stripe; Calendly;
                             FindYMail; Apollo; pydantic 2.13)
    requirements.txt         (root-level requirements.txt does NOT exist — script here)
    .env.example             the ONLY env template
    app.py                   Flask: /whatsapp-webhook (HMAC-validated, rate-limited)
                             + /health. CONTAINS A COMMENT-STUB placeholder:
                             "# ... discovery continuation logic ..." — must be
                             implemented or removed (no placeholders).
    config.py                APIKeys dataclass — HAS insecure fallbacks → replaced
    src/config/api_control_center.py    — parallel config → ONE must die
    src/api/webhooks.py      FastAPI-style DEAD/import-broken → delete
    src/core/…, src/llm/router.py, src/modules/whapi.py (→delete), …
    state_store.py           WAL + thread-local + checkpoint thread (KEEP);
                             keyed by phone `user_number` → needs channel migration
    migrate_state.py         audit; extend into versioned migration runner
    pricing.py               SubscriptionTier / LeadQuality / PRICING_TIERS —
                             real source for GET /api/plans
    subscriptions.py, free_tier.py, referral.py, ai_conversation.py, ai_filter.py,
    closing.py (Stripe/Calendly), lead_sourcing.py, lead_enrichment.py,
    monitor.py, supervisor_handoff.py, validator.py, circuit_breaker.py,
    error_handler.py, start_outreach.py, whatsapp_messaging.py (→DELETE),
    rate_limiter.py (KEEP), verticals/ (base.py + drivers), tests/ (pytest — extend)
```

---

## 3. OWNER DIRECTIVES — CHANNEL STACK CHANGE (FIRST, NON-NEGOTIABLE)

1. **Remove WhatsApp/Whapi completely.** No `whatsapp_messaging.py`, no JID
   parsing, no `whapi_*` env vars, no `#25D366`, no "on WhatsApp" copy anywhere
   (docs + code.html exports included). Sweep with `grep -ri whatsapp` — must
   return zero non-history hits at the end (a `grep` gate in CI).
2. **Twilio (official SDK authorized):** SMS + email verification (Twilio Verify
   or Twilio email APIs — pick and justify). Inbound SMS webhook validated with
   `X-Twilio-Signature` via `twilio.request_validator.RequestValidator` (SHA-1
   HMAC with auth token), replay-tolerant, plus Twilio's own retry dedupe keys.
3. **Telegram Bot (via @BotFather, official `python-telegram-bot` or raw Bot API
   over httpx — pick and justify):** the mobile TEXTING channel where the AI
   sales agent holds the conversation. Webhook mode with `secret_token`
   (validate `X-Telegram-Bot-Api-Secret-Token`) since public HTTPS infra
   exists; long-polling as the documented dev mode.
4. **ChannelAdapter interface:** one adapter per channel (`telegram` | `sms`),
   shared intent classifier + state machine + Stripe/Calendly payloads. All
   channel-specific send/parse/verify logic behind the interface.
5. **SMS → Telegram deep-link funnel (the acquisition spike):** outbound SMS
   invite carries `https://t.me/<bot>?start=<lead_token>`; deep-link payload
   upserts the lead's channel_key to Telegram chat_id; measure conversion
   SMS→Telegram→qualified. Implement + instrument.
6. **State store migration (a migration, not a rewrite):** schema v2 —
   `channel TEXT NOT NULL (telegram|sms)`, `channel_key TEXT PRIMARY KEY`
   (E.164 phone for sms, chat_id for telegram), keep `state_json` + WAL infra.
   Migration runner versioned; old phone-keyed rows migrated as `sms`.

---

## 4. PHASES (in execution order; each ends with green gates)

### PHASE A — CHANNEL MIGRATION + ADAPTERS (do FIRST)
Replace the WhatsApp path end-to-end: delete whapi modules + messaging;
implement `ChannelAdapter`; new webhook routes `/webhooks/twilio-sms`,
`/webhooks/telegram` (secret token), `/webhooks/twilio-email` (Verify events);
wire rate limiters + idempotency into the ingest path; run the state migration;
update `.env.example` (no whapi vars), `README_T2B.md`, PRD copy.
**Gate:** `grep -ri "whatsapp\|whapi" --include-relevant` returns nothing in
code/UI (history files excluded); a mocked webhook for each channel runs the
full qualify→reply→state-save cycle in pytest.

### PHASE B — SECURITY HARD AUDIT (fix, don't just list)
One fix per item, each with reproduction → fix → regression test:
webhook auth (above) + replay windows; secrets (single fail-fast `Settings` via
pydantic-settings — add the dep; zero fallback values; `.env` gitignored +
verified; redaction in logs/errors); input (Pydantic schemas on every route,
parameterized SQL everywhere, size + content-type limits, prompt-injection
delimiter isolation, no `eval`); auth/tenancy (Argon2 vs bcrypt — verdict with
reason; session (itsdangerous) vs JWT — verdict with reason; CSRF for cookies;
login/OTP rate limits + lockout; OTP TTL + attempt caps via Twilio); abuse
economics (SMS/Telegram budgets per tenant, per-day LLM token caps on free tier,
Stripe webhook idempotency + signature verification); infra (headers, strict
CORS, no debug in prod, waitress tuning, SQLite WAL **kept** + backup routine +
litestream recommendation, `/health` minimal); pip-audit + pin ranges + drop
unused deps; PII/GDPR (inventory, retention, deletion request handler, consent
checkbox in new frontend forms, data export).
**Gate:** pip-audit clean of HIGH/CRITICAL; auth+OTP+rate-limit pytest suite
passes; secret-scan (grep for real-key patterns + any `sk-`/`key=` in committed
files) passes.

### PHASE C — BACKEND DE-RISK + REAL API
Single `Settings` (delete the losing config); delete dead FastAPI code +
whapi modules; `main.py` → real CLI (serve/migrate/seed/import-csv/dry-run);
one shared `httpx.AsyncClient` + documented sync bridge, no per-request loops;
versioned schema + migration runner (audit `migrate_state.py`), indexes,
`processed_events` idempotency, backup script; implement the missing API
surface (all real, auth-gated except health/plans/auth):
`POST /api/auth/register|login|request-otp|verify-otp`, `GET /api/leads`
(+detail, masked until unlock), `POST /api/leads/{id}/action`
(hot/export/delete), `GET /api/usage`, `GET /api/subscription`,
`GET/POST /api/settings` (telegram bot connect + twilio number),
`GET /api/plans` (from `pricing.py`), `GET /api/health` (exists). Implement or
delete every comment-stub (incl. the discovery-continuation stub in `app.py`).
**Gate:** every new endpoint has a passing test; OpenAPI/schema self-doc served;
full boot smoke-test via `main.py serve` with `.env.example` values and
`mock`-friendly settings.

### PHASE D — FRONTEND: DESIGN AUDIT, THEN PRODUCTION BUILD
1. `frontend/design-audit.md` (deliverable): per-export audit of all 12 Stitch
   screens vs DESIGN.md — token drift, hardcoded hexes, Tailwind CDN + Google
   Fonts runtime (must be self-hosted/self-contained), Material Symbols vs
   inline SVG (PRD says inline SVG), dark-only decision (recommend dark-only
   product per sheet, justify), mobile sizes, a11y (labels/focus/contrast/aria),
   animated variants vs `prefers-reduced-motion`, WhatsApp-green + "on WhatsApp"
   copy sweep → Telegram/Twilio cues, the PRD "Hero with WhatsApp focus" line.
2. Build the production site per DESIGN.md's own toolchain (vanilla HTML/CSS
   custom properties + JS, NO build step, `mock=1` labeled demo mode; deviate
   only with written reason): `frontend/` → `index.html`, `pricing.html`,
   `how-it-works.html`, `contact.html`, `app/` (leads table w/ search/filter/
   sort + detail panel + AI transcript + actions), `auth/` (login/signup),
   `assets/`, `README.md` (serve instructions, page map, tokens, mock-vs-wired
   table). `api.js` = `window.T2B_API_BASE || "/api"`, wired to Phase C
   endpoints; login → session/auth header handling; pricing rendered ONLY from
   `GET /api/plans` with an honest "pricing unavailable" state (never stale
   numbers); a11y WCAG AA; no console.log in prod paths; no invented
   testimonials/prices.
**Gate:** every page click-through at 390×844 + 1440×900 (Playwright) — 0
horizontal overflow, 0 console errors; keyboard-only pass; axe-core scan ≤ 0
critical/serious.

### PHASE E — PROFITABILITY MODEL (`docs/PROFITABILITY_MODEL.md`, deliverable)
The owner is unknown/bootstrapped: dirt-cheap acquisition, then raise prices.
Real numbers only, all derived: per-artifact unit economics (sourced lead cost
via the OSS sourcing stack from Phase F, per-SMS Twilio rate, per-LLM-turn cost
at the tiered router, Telegram free, Stripe %, hosting); COGS per delivered
lead + breakeven CAC per tier; current pricing sanity check ($10/$30/$80 leads;
Starter 5×$10=$20/mo, 5×$30=$40/mo, 5×$80=$100/mo; free = 1 lead + 75% off
premium — what each tier costs to serve, where the funnel leaks, what free tier
really costs); dirt-cheap acquisition channels with per-channel cost per
outcome (cold SMS/Telegram outreach per 1k sends vs conversion; free
communities: Facebook groups, Reddit r/Roofing, trade associations; referral
mechanics wired into the existing `referral.py` with abuse caps; SEO for
"roofing leads" queries; "$1 first lead then $30" loss-leader ONLY if the math
proves it — tune so a $10 lead costs < $9 delivered); explicit price ladder
(Phase A penetration prices + margins → Phase B rung with concrete triggers:
cohort CAC, LTV/CAC ≥ 3, churn < X% — and the new price set per rung with
margin tables; never free leads at scale; grandfathering policy; unknown-brand
trust plays: money-back guarantee, sample lead, review-able history); volume
math + runway month 1–12 best/worst, revenue to cover infra + owner time, kill
criteria with dates.
**Gate:** every number traces to a formula or a source (no invented "95%
accuracy"); model reproducible from a script (`scripts/margins.py` or similar);
Excel-free, code-verifiable.

### PHASE F — OSS-FIRST DEEP RESEARCH (`docs/OSS_RESEARCH.md`, deliverable)
GitHub API research (stars, last commit, license, Python version) per category,
decision matrix ADOPT / ADAPT / SKIP + one-line justification, integration cost
(days), runtime cost: sourcing/enrichment (Apollo/FindYMail are per-call paid —
find OSS alternatives: search/scrape stacks, registries, email-pattern + SMTP
verification libs, n8n-style automation, free B2B datasets — goal: per-lead
sourcing cost → near zero; recommend the exact stack); LLM (OpenRouter cheap
route vs self-hosted vLLM/Ollama — show the math, verify hardware budget);
messaging/auth/data/payments (argon2-cffi vs bcrypt; itsdangerous vs PyJWT;
SQLAlchemy vs raw sqlite3 — honest verdict, current is raw sqlite3 + working;
Alembic vs hand-rolled migration runner; stripe-python kept; OSS billing libs
considered); observability/ops (structlog, glitchtip/self-hosted sentry
alternative, litestream, Caddy auto-TLS, Docker compose, systemd); dev quality
(ruff/mypy/pytest pre-commit; which roll-your-own utilities are replaced by
battle-tested libs — circuit breaker → tenacity? — and which stay in-house:
the rate limiter likely stays); frontend (tokens tooling, static helpers, chart
libs only if the dashboard needs them).
**Final list:** every remaining third-party dependency (libs + paid APIs), each
with monthly cost + why it can't be OSS. **Target: paid external APIs ≤ 4**
(OpenRouter LLM, Twilio, Stripe, + email via Twilio), everything else OSS.
**Gate:** matrix complete for every category; cost table sums ≤ budget;
ADOPT list actually integrated (not just recommended).

### PHASE G — TESTS, CI, VERIFICATION (hard gates)
Extend pytest (unit per fixed bug + per new endpoint; adapter tests with mocked
transports; rate limiter; circuit breaker; LLM router mocked; pricing; referral
caps; OTP/abuse). **All `verify/verify_*.py` must still pass** — run, report
per-script. `.github/workflows/ci.yml` (lint → type → test → CVE scan → build),
`Dockerfile` + `docker-compose.yml`, pre-commit config. Paste real outputs
(test summary, lint exit, verify exit codes) in `SUMMARY.md`.
**Gate:** `pytest` green; every `verify_*` exits 0; CI YAML is valid; `docker
compose up` builds and serves `/health`.

---

## 5. OUTPUT CONTRACT

- `SUMMARY.md` at repo root: audit-findings table (severity/status/evidence),
  changelog per phase with file lists, channel migration report (what WhatsApp
  paths were removed/renamed and what replaced them), final dependency + cost
  table, profitability model summary, test/CI evidence, "Run it" (5 commands).
  State `fix/audit-2026-09` branch + head SHA.
- `frontend/design-audit.md`, `docs/PROFITABILITY_MODEL.md`,
  `docs/OSS_RESEARCH.md` per phases D/E/F.
- Update `README_T2B.md` / `README.md` only where they contradict shipped
  reality. `AGENT_PROMPTS/` is READ-ONLY — never edit it.
- Work on branch **`fix/audit-2026-09`** — NEVER push to `main`/`master`
  directly. Per-phase commits with clear messages.

## 6. HARD RULES

- NO placeholders/TODO/fake-completion anywhere — the discovery-stub,
  `main.py` stub, and every other one must become real code or be deleted.
  Every endpoint responds, every UI control does something, verifications
  prove the FEATURE works, never that a marker string exists.
- NEVER print, log, or commit a real secret; `.env` stays untracked.
- Never invent prices, testimonials, metrics, or accuracy claims — every
  number is derived (code/formula) or sourced, and `SUMMARY.md` says so.
- Do not rewrite what already works (the SQLite WAL infra, the inbound rate
  limiter, the abstraction in `verticals/base.py`, the candidate router) —
  improve it. Code is truth when docs disagree; note the discrepancy.
- Simpler code that works outranks cleverness. Efficiency > novelty.

## 7. FINAL REPORT (≤ 600 words)

Findings count by severity | channel migration summary | dependency cut list
(old paid → OSS, monthly delta) | profitability headline (CAC per tier, Phase A
margins, month-6 projection) | test/verify evidence | the one thing you'd fix
next with another session.

— END OF PLAN v2 —
