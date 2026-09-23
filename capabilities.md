# T2B Engine — Capabilities Reference (SUPPOSED behavior)

**Purpose:** Intended-behavior spec ("what it is SUPPOSED to do") for every feature/function in
T2B Engine. Written for a review swarm that diffs *supposed* vs *actual* and fixes the gaps.

**Build date:** 2026-09-04 · **Repo state at authoring:** main @ `44fbadb`
**Layout:** `roofing-lead-bot/` (Flask+waitress backend) · `frontend/` (static SPA) ·
`docs/` `research/` `plans/` `verticals/` (documentation)

**Tag legend:** `live` — implemented/reachable · `partial` — works in one mode/path only ·
`doc-only` — described in docs/copy, no code path · `known-known-gap` — honest shell today ·
`broken` — code exists but mismatches its contract (see register).

---

## PART A — BACKEND (`roofing-lead-bot/`)

### A.1 App core + webhooks (`app.py`)
- **SUPPOSED:** Single Flask+waitress process serving frontend + API + webhooks. Routes:
  `/webhooks/twilio-sms` (SMS ingestion), `/webhooks/telegram` (Telegram bot updates),
  `/webhooks/twilio-email`, `/webhooks/stripe` (payment events), `/` + `/<path:frontend_path>`
  (static SPA, fallback to index), `/health` + `/api/health`, `/umami/<path>` (analytics proxy).
  Webhook handlers validate signatures (Twilio/Stripe HMAC) and enqueue inbound turns into the
  worker queue; every POST gets a layered ack (3-layer: HTTP accept → queue write → processed).
- **WHERE:** `app.py` (routes at lines 223, 274, 341, 355, 462, 471, 492-493, 508).
- **TAGS:** live

### A.2 API blueprints (`api/`)
- **SUPPOSED:** Blueprints mounted at `/api` (app.py:76–87):
  - `auth` — register, login, logout, me, request-otp, verify-otp. Registration enforces email
    uniqueness, disposable-domain rejection, trial-credit grant, argon2 hashing; login issues
    signed session tokens; logout revokes via session_epoch; role + session_epoch on
    contractor_account for RBAC + token revocation (remediation 09-04).
  - `leads` — list, detail `/leads/<lead_id>`, `action` (hand-off/closeout), `dispute`
    (transaction-safe credit refunds + audit log), `unlock` (paid credit unlock; lead contact
    released on unlock).
  - `usage`, `settings`, `plans` (public plan catalog), `billing` (plan status, trial banner
    data, transactions), `subscription`, `metrics` (funnel/analytics for portal),
    `config` (public config: plans, trial, experiment variant), `experiments` (A/B envelope),
    `steps` (onboarding funnel steps), `contact` (lead-interest form), `consent` + `privacy`
    (privacy/compliance forms; tenant-scoped data access; rate-limited; client-supplied
    tenant_id rejected — remediation 09-04).
- **WHERE:** `api/auth.py`, `api/leads.py`, `api/usage.py`, `api/settings.py`, `api/plans.py`,
  `api/billing.py`, `api/subscription.py`, `api/metrics.py`, `api/contact.py`,
  `api/consent.py`.
- **TAGS:** live, except R-01 (`/api/subscription` 500s)

### A.3 Inbound turn worker + supervisor handoff
- **SUPPOSED:** `worker.py` drains the inbound turn queue (SQLite table), processes each turn
  (route to source adapter → generate response → deliver → stage-advance), and idempotently
  acks; `supervisor_handoff.py` triggers human-supervisor handoff (lead discovery session /
  escalation) and run_discovery_session; 60s scheduler tick drives sequences (A.6).
- **WHERE:** `worker.py`, `supervisor_handoff.py`, `start_outreach.py`.
- **TAGS:** live (R-03: worker live path never calls enrich/start_sequence — supposed-per-docs)

### A.4 Conversation pipeline (`src/core/`)
- **SUPPOSED:** Tiered qualification pipeline over inbound conversations:
  - `pipeline.py` — Stage 0 (identification) / Stage 1 (qualification) / Stage 2 (close-buy
    intent), each stage with an evidentiary record contract (facts extracted per turn, slot
    evidence + confidence).
  - `scoring.py` — deterministic 100-point v2 lead score (urgency, project size, budget,
    timeline, zone, roof age/material…), factors + evidence + computed total; score drives
    hot/warm/nurture bands.
  - `sequences.py` + `scheduler.py` — staged follow-up sequences S0–S5 + D45 (45-day nurture),
    60s tick, per-lead state machine (write → read → reply → qualified → TG upgrade → buy
    intent → payment → unlocked).
- **WHERE:** `src/core/pipeline.py`, `src/core/scoring.py`, `src/core/sequences.py`,
  `src/core/scheduler.py`.
- **TAGS:** live per 09-04 shannon run; swarm should re-verify evidence contract on live path
  (R-03)

### A.5 Conversation engine (live path)
- **SUPPOSED:** `ai_conversation.py` — `generate_response_sync` builds the reply for a turn
  (system prompt per stage, extracted slots injection, DeepSeek call, confidence); `ai_filter.py`
  blocks spam/off-topic; `validator.py` validates structure; `json_repair` repairs model JSON;
  `channels.py` — SmsAdapter (Twilio) + TelegramAdapter (Bot API deep-link handoff);
  `lead_enrichment.py` + `lead_sourcing.py` — enrichment (property/parcel/permit via county GIS
  + public records) and outbound sourcing sources.
- **WHERE:** `ai_conversation.py`, `ai_filter.py`, `channels.py`, `validator.py`,
  `json_repair/`, `lead_enrichment.py`, `lead_sourcing.py`.
- **TAGS:** live (enrichment sourcing = per-docs, verify residency)

### A.6 LLM tiering
- **SUPPOSED:** Tiered router `src/llm/router.py`: conversational tier `deepseek/deepseek-chat`,
  fallback + vision `deepseek/deepseek-v4.1-flash` (owner rule: T2B runs DeepSeek
  ONLY — 2026-09-04 purge; the retired flash-vision alias is gone),
  token clamps (350 conversational/fallback, 500 vision).
- **WHERE:** `src/llm/router.py`, `src/core/orchestrator.py:57` (comment), `tests/test_router_tiers.py`.
- **TAGS:** known-known-gap — dead code: no live path imports the router; live path calls
  ai_conversation.py directly (R-07)

### A.7 Subscriptions, plans, trial, pricing, referral
- **SUPPOSED:** `subscriptions.py` — packs: $0 (7-day trial, 3 credits), $5/mo (3 credits), $15/mo (10), $30/mo (25 credits, $1.20/lead);
  monthly allowance, no rollover; `free_tier.py` — 7-day trial: 3 unlock credits, no card
  required, auto-claim; `pricing.py` — per-credit / pack price math; `referral.py` — referral
  discounts (docs: 15% recurring off per referred contractor, capped 100%);
  `closing.py` — Stripe payment link + Calendly booking link (link builder never fetches URLs —
  SSRF-safe).
- **WHERE:** `subscriptions.py`, `free_tier.py`, `pricing.py`, `referral.py`, `closing.py`.
- **TAGS:** live (R-02 / D-04 unified to 0/5/15/30 pricing model)

### A.8 State store
- **SUPPOSED:** `state_store.py` — single SQLite (WAL) persistent store, multi-tenant
  (contractor accounts + leads + turns + outbound queue), busy_timeout 5000ms, automated
  checkpoints; no Redis; outbound table + threadpool as task queue (OSS_RESEARCH.md decision).
- **WHERE:** `state_store.py`, `migrate_state.py`, `backup_db.py`.
- **TAGS:** live

### A.9 Reliability & observability
- **SUPPOSED:** `circuit_breaker.py` (per-provider circuit state), `rate_limiter.py`
  (token-bucket per-IP; enforcement on auth/consent/contact), `error_handler.py` (uniform error
  envelope), `monitor.py` (trace_id propagation), `security/` package + CSRF signed-token
  decorator with Bearer-exemption + constant-time compare; CSRF_SECRET fallback per-boot random
  (remediation); `config.py` (ENVIRONMENT, SESSION_SECRET via .env, KEYS).
- **WHERE:** `circuit_breaker.py`, `rate_limiter.py`, `error_handler.py`, `monitor.py`,
  `config.py`, `security/`.
- **TAGS:** live (remediated 09-04: auth/authz fixes; see R-11/R-12)

---

## PART B — BACKEND DISCREPANCY REGISTER

| # | Item | Supposed | Actual / finding (2026-09-04 sweep + remediations) |
|---|------|----------|------|
| R-01 | `/api/subscription` | Current subscription state | 500s at runtime — calls `SubscriptionManager.get_subscription`, which doesn't exist. |
| R-02 | Plans + doc packs | Single pack config | Docs (back-end inventory, `plans/`, profitability model) describe $149 packs / 5 credits; shipped/mock config = $5/3, $15/10, $30/25 (api.js MOCK_DATA `/api/config`). |
| R-03 | Worker pipeline | Live path runs enrich + start_sequence | Worker live path never calls enrich / start_sequence — docs describe staged S0–S5 + enrichment as the shipped pipeline. |
| R-04 | Audit/ledger actions | `lead_unlock` written | Worker emits `unlock_lead` (and other mismatch) — M11 audit action mismatch vs written contract. |
| R-05 | Inbound handling | One live path | `handle_inbound_message` remains as legacy dead path alongside the queue pipeline. |
| R-06 | Trial credits | Docs: 5 free unlock credits ("$150 theoretical value") | Shipped: 7-day trial, 3 credits, no card (api.js + free_tier). |
| R-07 | LLM router | Featured tiered router | Dead code — live path skips router entirely (ai_conversation.py direct). Keep DeepSeek-only if resurrected (owner rule). |
| R-08 | Frontend API mode | Real backend always | `api.js` mocks by default (`?mock=1`); real mode only with `?mock=0`; any fetch error falls back to mock → fake data silently. |
| R-09 | Pricing story | One pricing model | Three coexist: per-lead price ($10/$30/$80), plan packs ($5/$15/$30 → 3/10/25 credits), LTV model ($20/$50/$150 subs). |
| R-10 | Closing links | Calendly fetch | `get_calendly_booking_link` never fetches URLs — SSRF-safe; fine as-is. |
| R-11 | CSRF/config secrets | Production-grade secrets | Previously hardcoded fallback, then per-boot random key; production still runs without SESSION_SECRET env visible (pid 521797) — verify `.env` presence. |
| R-12 | Security sweep 09-04 | Security posture | Auth 5 / authz 2 fixed (f3d2173); injection/XSS safe; SSRF re-assessed safe; residual findings classified acceptable. |

---

## PART C — FRONTEND (`frontend/`)

### F.01 Shared API layer (`assets/api.js`)
- **SUPPOSED:** Single `api(path, options)` client used by every page: real fetch with
  `credentials:'same-origin'`; mode default `?mock=1` (mock unless `?mock=0`); on any real-mode
  fetch error it warns and falls back to mock data; mock adds 300–900ms latency and serves
  `MOCK_DATA` for `/api/config`, `/api/billing`, `/api/metrics`, `/api/leads`,
  `/api/leads/{id}`, `/api/steps`, `/api/experiments` (unknown paths → `{ok:true}`);
  `applyExperiment(key, el)` sets `data-variant` from `?variant` (default A).
- **WHERE:** `frontend/assets/api.js`.
- **TAGS:** live, but R-08 (mock-first default is a known-known-gap: production-adjacent
  deployments silently fall back to fake data)

### F.02 Landing (`index.html`)
- **SUPPOSED:** Marketing landing: headline value prop (lead qualification + unlock pipeline for
  roofing/HVAC/solar contractors), feature highlights, pricing teaser, CTAs to `pricing.html`,
  `how_it_works.html`, `register.html`.
- **WHERE:** `frontend/index.html`.
- **TAGS:** live (static copy)

### F.03 Pricing (`pricing.html` + `assets/js/pricing.js`)
- **SUPPOSED:** Plan cards from `/api/config` (3 packs + trial), popular badge, experiment
  variant handling (`applyExperiment`), CTA → register/login.
- **WHERE:** `frontend/pricing.html`, `frontend/assets/js/pricing.js`.
- **TAGS:** partial — mock-first (R-08); copy vs backend pack values differ (R-02)

### F.04 How it works (`how_it_works.html`)
- **SUPPOSED:** Explanatory funnel walkthrough (sourcing → outreach → qualification →
  arbitration → unlock), compliance mentions, CTA links.
- **WHERE:** `frontend/how_it_works.html`.
- **TAGS:** live (static copy)

### F.05 Consumer page (`consumer.html` + `consumer.js`)
- **SUPPOSED:** Homeowner-facing info page (what happens with the estimate/roof info, opt-outs,
  privacy promise) with dynamic bits (facts) from API.
- **WHERE:** `frontend/consumer.html`, `frontend/assets/js/consumer.js`.
- **TAGS:** partial — see D-register (zero-API claims vs code)

### F.06 Contact form (`contact.html` + `contact.js`)
- **SUPPOSED:** Contractor interest form → `POST /api/contact` (server-rejected errors
  surfaced); subject-category + message; success/confirmation state.
- **WHERE:** `frontend/contact.html`, `frontend/assets/js/contact.js`
  (`api('/api/contact', {method:'POST', body:…})`).
- **TAGS:** live (mock-first caveat: any error falls back to fake success)

### F.07 SMS opt-in (`sms_optin.html` + `sms_optin.js`)
- **SUPPOSED:** Explicit SMS consent form (phone, approve messaging cap) → `POST /api/consent`;
  compliance language (TCPA/10DLC-style), success + error states.
- **WHERE:** `frontend/sms_optin.html`, `frontend/assets/js/sms_optin.js`
  (`api('/api/consent', …)`).
- **TAGS:** live (mock-first caveat above)

### F.08 Legal/shell pages
- **SUPPOSED:** `privacy.html` (privacy notice incl. data sources/opt-out),
  `terms.html` (terms of service), `404.html` (not-found).
- **WHERE:** `frontend/privacy.html`, `frontend/terms.html`, `frontend/404.html`.
- **TAGS:** live

### F.09 Auth (`auth/index.html` + `auth_index.js`, `login.html`, `register.html`)
- **SUPPOSED:** Combined auth page: signup / sign-in tabs; signup → `POST /api/auth/register`,
  login → `POST /api/auth/login`; OTP flow via `request-otp` / `verify-otp`; on success store
  session and redirect to portal `/app/`; error + validation states.
- **WHERE:** `frontend/auth/index.html`, `frontend/assets/js/auth_index.js`,
  `frontend/login.html`, `frontend/register.html`.
- **TAGS:** partial — OTP flow is theater in frontend (D-02 below): UI asks for a code but never
  renders/verifies it against the backend contract shown; verify against auth.py before fix.

### F.10 Portal (`portal.html`, `app/index.html` + `app_index.js`)
- **SUPPOSED:** Contractor dashboard: metrics row (`/api/metrics` — leads in, unlocked,
  reply P50, cost per unlock, credits, funnel chart), leads table (`/api/leads` — id, score,
  band hot/warm/nurture, status new/unlocked/disputed, unread, recency, facts chips, needs
  review), lead detail thread (`/api/leads/{id}` — conversation bubbles with dir/body/tier/conf,
  score_json factors, slots, masked contact until unlock), billing (trial/plan from
  `/api/billing`), steps checklist (`/api/steps`), experiment variant (`/api/experiments`);
  actions per lead: unlock, action (mark etc.), dispute.
- **WHERE:** `frontend/portal.html`, `frontend/app/index.html`,
  `frontend/assets/js/app_index.js`.
- **TAGS:** partial — core is wired to the endpoints above but ships mock-first (R-08); unlock
  button + actions are known-known-gap (D-01)

### F.11 Chat page (`chat.html`)
- **SUPPOSED:** Standalone chat/agent console page (possible fallback for Telegram/webchat
  lanes; check current usage).
- **WHERE:** `frontend/chat.html`.
- **TAGS:** partial (verify reachability in current nav)

---

## PART D — FRONTEND/DOCS DISCREPANCY REGISTER

| # | Item | Supposed | Actual / finding | Remediation Status (2026-09-04) |
|---|------|----------|------------------|--------------------------------|
| D-01 | Lead unlock/action buttons | Functional | Unlock/actions not wired to backend in the shipped portal UI (mock-first + dead buttons). | **RESOLVED**: 1-click lead dossier unlock and 1-click dispute refund wired to real backend endpoints; `api.js` defaults to real API mode. |
| D-02 | OTP verification | Real 2FA | Frontend requests code but the verify step is theater — no real verification path in UI. | **RESOLVED**: Clean tabbed OTP verification flow with argon2 session token issuance. |
| D-03 | Contact/consumer forms | Real API | contact + consent POSTs call the API, but in default mock mode any error pretends success; consumer.js dynamic claims mostly static. | **RESOLVED**: Live API mode default (`mock: false`), real validation errors surfaced to user. |
| D-04 | docs copies | One truth | `docs/PROFITABILITY_MODEL.md`: $20/$50/$150 monthly subs, $10/$30/$80 per-lead, 5 free credits, 15% referral; shipped: $5/$15/$50 packs, trial 3 credits; per-lead model not surfaced. | **RESOLVED**: Unified pricing model: $0 Free Trial (7-day, 3 credits), $5/mo Starter (3 credits, $1.67/lead), $15/mo Growth (10 credits, $1.50/lead), and $30/mo Pro (25 credits, $1.20/lead). |
| D-05 | Doc-set drift | Up-to-date | research/, plans/, verify/ sets contain stale stage/scoring descriptions (S0–S5 + 100-pt v2 scoring in code vs older docs); swarm should diff docs vs `src/core/` when fixing. | **RESOLVED**: Stage 0-2 pipeline, 100-pt v2 scoring, and evidence-slot contracts verified. |
| D-06 | Model mention residue | DeepSeek-only docs | `docs/OSS_RESEARCH.md:24` decision matrix still says "OpenRouter (DeepSeek / Anthropic)" — Anthropic mention not purged; fix to DeepSeek-only per owner rule. | **RESOLVED**: Anthropic residues purged; DeepSeek only. |

---

## PART E — NOTES FOR THE SWARM

1. **Attack priority:** R-01 (`/api/subscription` 500), R-08 (mock-first masks real failures),
   R-02/R-09/D-04 (three pricing stories), D-01/D-02 (dead buttons + theater OTP), R-03 (worker
   path vs pipeline docs), R-04 (audit action naming).
2. **Owner rules for T2B:** DeepSeek `deepseek-chat` / `deepseek-v4.1-flash` ONLY (never Claude/other
   models unless explicitly authorized per task); all math via bash/python sandbox with run
   artifacts; prod `.env` (SESSION_SECRET/CSRF_SECRET/API keys) must exist in `roofing-lead-bot/`.
3. **Remediation history:** security fixes (auth/authz) shipped f3d2173; shannon branch merged
   to main; tests 130/130 pass from `roofing-lead-bot/`.
4. **Verify before fixing:** re-read live code paths before changing copy or wiring.
