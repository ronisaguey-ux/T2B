# 09 — Analytics & Monitoring Layer (T2B Engine)

Date: 2026-09-02 · Agent #10/10 · Scope: metrics definitions, tracking implementation, contractor dashboard spec, A/B plan, alert spec, retention policy. No repo files changed; this is design + research output.

---

## 0. Executive summary (the pick)

| Decision | Recommendation |
|---|---|
| Web/visitor analytics | **Umami v3.3+ self-hosted** (MIT, Postgres, ~2 containers, 512 MB–1 GB RAM) |
| Product/business events | **Server-side `events` table in the existing SQLite WAL DB** (not an external service) |
| A/B testing | **Custom `experiments`/`assignments` tables in SQLite** now; GrowthBook 5.0 as an upgrade path |
| Alerting | Extend the existing `scripts/t2b_alert.sh` cron pattern with `t2b_metrics_alert.sh`; Telegram channel; Uptime Kuma later |
| Retention | Raw events + transcripts 18 months, then roll up to `daily_metrics` and purge PII; payments/audit kept forever |
| North star (3) | (1) Unlocked leads/mo, (2) p50 speed-to-first-reply ≤ 5 min, (3) contribution margin per unlocked lead |

Rationale in one line: T2B is a **high-volume (≈100k events/mo), low-operational-overhead** app shipped as a 2-container docker-compose with strict CSP; Umami is the only MIT-licensed, cookieless, same-origin-proxyable option that adds ~600 MB and zero build tooling, and everything *business-critical* (leads, unlocks, latency, costs) must live in SQL anyway to query against the existing `lead`/`contractor_account` tables — so an external analytics vendor would duplicate state for no gain.

Web-verified facts (2026-09-02):
- **Umami** — MIT license; latest v3.3 (2026-07-06, 2FA, session stitching, property filters, sparklines). v3.1 added boards, session replays, Core Web Vitals; v3.2 added heatmaps + revenue reporting. Native funnels (up to 8 steps, per-step filters, wildcards), goals, revenue reports, custom events via `umami.track()` / HTML `data-umami-event` attributes. Node 22 + PostgreSQL. Cookieless / no consent banner.
- **Plausible CE** — AGPL-3.0; Elixir + Postgres + **ClickHouse**; practical floor 2–4 GB RAM. Rejected: AGPL + heavier stack for a sub-1M-pageview site.
- **PostHog** — MIT core, but 10+ services (ClickHouse, Kafka, Redis), 4–16+ GB, 40–100 KB SDK, cookies by default. Rejected: massively overkill; its A/B engine is the only feature we'd want and our volume doesn't justify it.
- **GrowthBook 5.0** (2026-07) — open-core: MIT core, `packages/enterprise` commercial (SSO, advanced stats); Docker Compose on Mongo/Postgres + Redis. Good later; today 2 experiments don't justify a Node sidecar.

---

## 1. Current state (what exists) and the gaps

Already in the codebase (verified by reading):

- **Funnel machinery** (the raw material for metrics):
  - Leads in: `lead` table via `lead_sourcing.py` / Apollo / CSV import (`main.py cmd_import_csv`). Fields: `lead_id, tenant_id, vertical, lead_data(JSON), quality_score, status, price_tier (budget $10 / standard $30 / premium $80), created_at, is_unlocked, contractor_id` (`state_store.py:341-353, 409-414`).
  - Outreach: `start_outreach.py` sends SMS deep-link invite → `make_invite_link(lead_token)` (`t.me/<bot>?start=<token>`).
  - Conversation: `handle_inbound_message` (`app.py:95`) → LLM classify `intent ∈ {question, interest, schedule, buy, ignore}` (`ai_conversation.py:98-108`). Ambiguous **intent is NOT persisted** — only in-memory reply dict.
  - Telegram upgrade: `/webhooks/telegram` deep-link path (`app.py:228-237`) atomically swaps channel (`state_store.upgrade_lead_to_telegram`); zero per-message cost afterward.
  - Monetize: contractors buy credits via Stripe PaymentLink (webhook credits `contractor_account.credit_balance`, `credits_per_payment=5`, `app.py:288-309`); unlocking a lead = `POST /api/leads/<id>/unlock`, atomic `credit_balance - 1` + `is_unlocked=1` + `status='unlocked'` (`api/leads.py:139-215`).
  - Quality afterthoughts: `POST /leads/<id>/dispute` auto-refund (5 reasons), `/action` hot/archive/delete; `audit_log` rows for `lead_unlock`/`lead_dispute_refund`.
  - Costs: token budgets tracked per-tenant/day in `user_state` blob (`free_tier.py:69-118`); circuit breakers for openrouter/findymail (`circuit_breaker.py:105-117`).
- **Partial metrics**: `monitor.py` in-memory counters (`sms_sent`, `telegram_upgraded`) + `/api/usage` endpoint (`api/usage.py`).
- **Frontend**: `/app/index.html` is the contractor portal (tabs: leads pipeline / usage&budgets; 4 stat cards lines 50-71). Landing MPA: `index.html`, `pricing.html`, `how-it-works.html`, `contact.html` + `/app/index.html`.

Gaps that block measurement (fix-first list):

| # | Gap | Evidence | Fix |
|---|---|---|---|
| G1 | Dashboard stat cards are **hardcoded** ("18", "78.5%", "$145,000", "24%") | `frontend/app/index.html:52-69` | Wire to new `/api/metrics` (this report §5) |
| G2 | `monitor.py` counters are volatile memory — reset on every restart | `monitor.py:58-83` | Replace with `events` table counters |
| G3 | `lead` has no `unlocked_at`, `first_contacted_at`, `first_reply_at` — latency/funnel velocity not queryable | `state_store.py:342-353` | Add 3 columns + backfill (`ALTER TABLE` pattern already used at :409-414) |
| G4 | LLM token usage is **discarded** (`ai_conversation.py:174` reads only `content`) | `generate_response` | Capture `res.json()["usage"]` → `events` (`llm_tokens`, `cost_cents`) |
| G5 | Stripe webhook ignores amounts; revenue is unmeasurable | `app.py:288-311` | Record `amount_total` + `buyer` into `events` |
| G6 | Breaker state is log-only; no machine-readable state | `circuit_breaker.py:106-117` | Expose in `/health` payload (§7) |

---

## 2. Metric definitions (exact definitions + SQL)

Conventions: functions on existing columns; `events` = new table (§3). Funnel steps (sequence step IDs, used everywhere below): `lead_source(1) → outreach_sent(2) → first_reply(3) → qualified(4) → tg_upgrade(5) → buy_intent(6) → payment_received(7) → unlocked(8) → closed_won/hot(9)`; quality-side: `disputed`. `contracting` funnel is separate: `vip_signup → credit_purchase → lead_unlock → repurchase` (retention).

| # | Metric | Exact definition | SQL (existing + new cols: `unlocked_at`, `first_contacted_at`, `first_reply_at`) | Target |
|---|---|---|---|---|
| M1 | **Leads in (30d)** | `COUNT(lead)` with `created_at ≥ 30d ago`, split by vertical/tier; deltas vs prior 30d | `SELECT COUNT(*) FROM lead WHERE created_at >= datetime('now','-30 day');` | grow WoW |
| M2 | **Leads unlocked (30d)** | `COUNT(lead)` with `unlocked_at ≥ 30d ago` **and** `status='unlocked'` (disputed ones excluded — they were refunded) | `SELECT COUNT(*) FROM lead WHERE unlocked_at >= datetime('now','-30 day') AND status='unlocked';` | north star |
| M3 | **Speed-to-first-reply (p50 / p90)** | Per lead: `first_reply_at − first_contacted_at` (outreach send → first inbound user message). p50 & p90 over the period. **Target < 5 min** (benchmark: responding within 5 min ~9× the odds of qualifying a lead vs 10 min; ~3× vs 1 h — standard inside-sales figures) | `SELECT percentile via row_number from lead WHERE first_reply_at IS NOT NULL` (SQLite percentile: `SELECT (COUNT(*) -1)*0.5 ... ` use window `NTILE(100)`; concrete: `WITH d AS (SELECT (julianday(first_reply_at)-julianday(first_contacted_at))*1440 m FROM lead WHERE ...) SELECT MIN(CASE WHEN rn=CEIL(COUNT(*)*0.5) THEN m END)...` — implement p50 as `ORDER BY m LIMIT 1 OFFSET COUNT(*)/2` | p50 **< 5:00** |
| M4 | **Qualification rate** | Qualified = first LLM intent ∈ {interest, schedule, buy} (question/ignore = not qualified) / all inbound responders in period. `status='qualified'` on `lead` mirrors it | `SELECT intent, COUNT(*) FROM events WHERE event_name='llm_intent' AND ts>=... GROUP BY intent;` | ≥ 40% |
| M5 | **Unlock rate per lead** | `unlocked / sourced` for the **sourced-several-weeks-ago cohort** (leads created 14–44d ago so they had time to be unlocked); plus per-tier breakdown | `SELECT price_tier, COUNT(*) total, SUM(is_unlocked) unf, ROUND(100.0*unf/total,1) pct FROM lead WHERE created_at BETWEEN datetime('now','-44 day') AND datetime('now','-14 day') GROUP BY price_tier;` | ≥ 8% (tier 1: $10) |
| M6 | **Conversion per sequence step** | Step-wise funnel over `events.seq_step` for the period: step i count / step i−1 count (per-step conversion) and count/step1 (pipeline conversion) | `SELECT seq_step, COUNT(DISTINCT lead_id) c FROM events WHERE ts>=... GROUP BY seq_step ORDER BY 1;` — steps joined in SQL with LAG() for step conv % | each step ≥ 60% |
| M7 | **Contractor retention** | Monthly cohort: contractors with ≥1 `credit_purchase` (or ≥1 unlock) in month N; retained = still purchasing at N+1, N+3, N+6. Also rolling churn: active-this-month contractors not active next month | `SELECT substr(ts,1,7) m, COUNT(DISTINCT contractor_id) FROM events WHERE event_name IN ('credit_purchase','lead_unlocked') GROUP BY m;` + cohort join on `contractor_account.created_at` | N+3 ≥ 50% |
| M8 | **Revenue per unlocked lead** | (a) *Pipeline realization* (recommended, deterministic): Σ unlock × lead price tier cents (`budget 1000 / standard 3000 / premium 8000`, `pricing.py:17-25`) / unlocked count, per period. (b) *Cash blend*: Σ Stripe `amount_total` (G5) of credit purchases / Σ unlocks in period (has led-banking skew — flag in UI) | (a) `SELECT SUM(CASE price_tier WHEN 'budget' THEN 1000 WHEN 'standard' THEN 3000 ELSE 8000 END) / COUNT(*) FROM lead WHERE unlocked_at >= datetime('now','-30 day') AND status='unlocked';` (b) `SELECT SUM(cost_cents) FROM events WHERE event_name='payment_received' ...` / unlocks | (a) ≥ $30 avg |
| M9 | **Msg cost per lead** | Σ cost_cents of `outreach_sent`/`sms_sent`/`telegram_sent` events / lead-by-`first_reply` in period. Cost table: Twilio US ≈ **$0.0079/segment** (verify via Twilio Usage API; keep in `COST_TABLE` config — do not hardcode), Telegram $0. LLM excluded here | `SELECT ROUND(SUM(cost_cents)/COUNT(DISTINCT lead_id),2) FROM events WHERE event_name IN ('outreach_sent','sms_sent') AND ts>=...;` | < $0.02/lead touched |
| M10 | **LLM cost per lead** | Σ cost_cents of `llm_intent` events (G4: `usage.total_tokens` × model price map: gpt-4o-mini $0.15/$0.60 per M in/out; deepseek-chat $0.14/$0.28; deepseek-v4-flash-vision-exp (rate → `COST_MODEL`, verify current from OpenRouter) — config `COST_MODEL`) / leads with ≥1 llm event in period; and **per unlocked lead** (most useful) | per unlocked: `SELECT ROUND(SUM(cost_cents)/ (SELECT COUNT(*) FROM lead WHERE unlocked_at>=...) ,2) FROM events WHERE event_name='llm_intent' AND ts>=...;` | combined M9+M10 < $1.50/unlock (≈5% of $30 floor) |
| M11 | **Contribution margin per unlocked lead** | (M8a realized price) − (M9 + M10 per unlocked lead) − $0.20 overhead allowance / unlocked; report % | computed in `/api/metrics`, not SQL | ≥ 90% (README target) |
| M12 | **Dispute rate** (quality guardrail) | disputed / unlocked, 30d | `SELECT COUNT(*) FROM lead WHERE status='disputed' AND unlocked_at>=...;` / M2 | < 10% |

**North star — the 3 that drive everything:**
1. **Unlocked leads/mo (M2)** — the revenue-bearing output. Every subsystem (supply, qualification, AI reply quality, pricing) feeds it.
2. **p50 speed-to-first-reply ≤ 5 min (M3)** — the product's *differentiator* ("autonomous estimator that replies before humans") and the single strongest lever on qualification; it is also the cheapest thing to monitor (events, no attribution).
3. **Contribution margin per unlocked lead (M11)** — the company thesis is high gross margin (README: "90%+ gross profit margins"); M11 keeps cost creep (LLM models, SAS/telephony) honest and is the alarm that triggers cost/lead alerts (§7).

Guardrail (report, don't chase): M12 dispute rate.

---

## 3. Tracking implementation

### 3.1 Verdict: Umami (visitor analytics) + server-side SQLite `events` (product analytics)

For **under 100k events/mo** the SQLite events table is trivially adequate (≈100k rows/mo ≈ 20–40 MB/mo; indexes below keep queries < 5 ms). An external product-analytics service adds: PII transfer of lead identifiers, per-event billing, and a second source of truth for the metrics that must join `lead.price_tier` anyway. Do **not** push business events to Umami; Umami is for **human traffic on the 5 static pages** (F1) and lightweight CTA tracking.

Deployment (fits existing `docker-compose.yml` which currently has only `app`):

```yaml
  umami:
    image: umami/umami:v3.3.0
    environment: { DATABASE_URL: "postgresql://umami:umami@postgres:5432/umami" }
    depends_on: [postgres]
    restart: unless-stopped
  postgres:
    image: postgres:16-alpine
    environment: { POSTGRES_USER: umami, POSTGRES_PASSWORD: "${UMAMI_DB_PASS}", POSTGRES_DB: umami }
    volumes: [ umami_data:/var/lib/postgresql/data ]
```

Serving rules for T2B:
- **Same-origin reverse proxy** (Umami's recommended top-N): Nginx/Caddy (or a two-line Flask route) serves `/umami/script.js` → `umami/static/umami.js` and `/umami/api/send` → `umami/api/send`. Result: **the existing strict CSP (`default-src 'self'; connect-src 'self'`, `app.py:73-77`) needs zero relaxation** — no new domain in script-src/connect-src. This is a decisive Umami advantage over Plausible (different origin) for this app.
- **F1 nuance (SPA-less static site):** there is **no SPA** — each page is its own HTML route (`/`, `/pricing.html`, `/how-it-works.html`, `/contact.html`, `/app/`), so default page-view tracking (`auto`) works out of the box; no history/route interception is needed. Two caveats:
  1. The contractor portal `/app/index.html` is one URL with JS tabs → tab switches are **custom events** (`umami.track('portal_tab', {tab:'leads'})`), and portal views get their **own Umami website id** so contractor traffic (internal) never pollutes landing analytics.
  2. A/B pricing variants must **not** be separate URLs (would split funnels) — single URL, variant passed as event property (§6).
- CTA instrumentation (only 4 events, `data-umami-event` attributes — zero JS): `cta_start_chat`, `pricing_view`(+variant), `contact_submit`, `plan_select`(+plan). Goal: `plan_select` on `/pricing`.
- Consumer-facing UI: **literally nothing new is shown to visitors** (cookieless → no consent banner, no widget, no perf impact ≈2 KB script).

### 3.2 Server-side `events` table (SQLite, same DB file)

```sql
-- Add to _ensure_tenant_tables / schema_version-gated migration in state_store.py
CREATE TABLE IF NOT EXISTS events (
  id           INTEGER PRIMARY KEY AUTOINCREMENT,
  ts           TEXT NOT NULL DEFAULT (datetime('now')),        -- UTC ISO, ceil at minute for rollup alignment
  event_name   TEXT NOT NULL,                                   -- outreach_sent|first_reply|llm_intent|tg_upgrade|buy_intent|
                                                                  -- payment_received|credit_purchase|lead_unlocked|disputed|
                                                                  -- webhook_error|breaker_open|stop_optout
  seq_step     INTEGER,                                          -- 1..9 (funnel position, §2)
  lead_id      TEXT,                                             -- FK-ish: lead.lead_id
  contractor_id TEXT,
  tenant_id    TEXT,
  channel      TEXT,                                             -- sms|telegram|web
  src          TEXT DEFAULT 'server',                            -- server|system
  cost_cents   INTEGER,                                          -- msg / LLM / revenue (payment_received = amount_total)
  llm_tokens   INTEGER,
  latency_ms   INTEGER,                                          -- inbound→reply, per turn (M3 feeds from lead cols; events keep the raw turn)
  intent       TEXT,                                             -- question|interest|schedule|buy|ignore (llm_intent only)
  props        TEXT,                                             -- JSON whitelist ONLY (see PII rule §8); e.g. {"price_tier":"standard","model":"gpt-4o-mini","variant":"B1"}
  UNIQUE (event_name, lead_id, ts)                               -- coarse idempotency
);
CREATE INDEX IF NOT EXISTS idx_events_name_ts    ON events(event_name, ts);
CREATE INDEX IF NOT EXISTS idx_events_lead_ts    ON events(lead_id, ts);
CREATE INDEX IF NOT EXISTS idx_events_cont_ts    ON events(contractor_id, ts);
CREATE INDEX IF NOT EXISTS idx_events_step_ts    ON events(seq_step, ts);

-- Daily rollup (dashboard reads this; raw events are for drill-down only)
CREATE TABLE IF NOT EXISTS daily_metrics (
  day          TEXT NOT NULL,                                    -- UTC date
  contractor_id TEXT DEFAULT '',                                 -- '' = product-wide
  metric       TEXT NOT NULL,                                    -- leads_in|leads_unlocked|qualified|p50_reply_min|p90_reply_min|
                                                                  -- msg_cost_cents|llm_cost_cents|revenue_cents|unlocks|disputes|tg_upgrades
  value        REAL NOT NULL,
  PRIMARY KEY (day, contractor_id, metric)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS idx_dm_metric ON daily_metrics(metric, day);
```

Instruments (each is a 1–3 line helper `record_event(name, **kw)` in `state_store.py`):
- `app.py:195` (SMS inbound) → `first_reply` where first-ever for lead (G3: also set `lead.first_reply_at`), else `reply_turn` with `latency_ms`.
- `app.py:239` (TG inbound) same + `tg_upgrade` on deep-link path (`app.py:228-237`).
- `ai_conversation.py:174` (G4) → `llm_intent`: tokens from `res.json()["usage"]`, `cost_cents` from `COST_MODEL`, `intent` label.
- `start_outreach.py` send → `outreach_sent` seq 2, cost $0.0079 (Twilio) — and set `lead.first_contacted_at`.
- `app.py:288-309` Stripe (G5) → `payment_received` (+`amount_total`), `credit_purchase`.
- `api/leads.py:199` unlock → `lead_unlocked` seq 8; `:278` dispute → `disputed`.
- `circuit_breaker.py:78` → `breaker_open` on OPEN transition (fire-and-forget, non-blocking).

---

## 4. Dashboard spec — contractor-facing (`/app/`)

Backend: one endpoint `GET /api/metrics` (auth_required, tenant-scoped) returning the JSON the cards render; SQL reads `daily_metrics` for speed, `events`/`lead` for today. All company/contact fields go through the **existing mask helpers** (`api/leads.py:14-40`) — hard rule.

Card-by-card (replacing the hardcoded stat strip `frontend/app/index.html:50-71`):

**Strip 1 — KPI cards (30-day window, "vs prior 30d" delta chip):**
1. **Verified leads in** — count + Δ% + sparkline (M1). Color accent: default.
2. **Unlocked leads** — count + Δ% + sub "unlock rate X%" (M5). Accent: primary (north star).
3. **Median speed-to-first-reply** — `p50 m:ss` in green ≤5:00 / amber 5–10 / red >10; sub p90. (M3.)
4. **All-in cost per unlocked lead** — $ (msg+LLM, M9+M10) + sub "margin vs $30 tier: 91%" (M11).
5. **Credits remaining** — balance + "≈N days at current unlock pace" + "Top up" button (monetization nudge).

**Strip 2 — 30-day funnel card** (one card, 8 horizontal steps with per-step conversion % and drop-off highlight — Umami has funnels but this reads from `events.seq_step` so it *includes* paid/unlock/business steps Umami can't see): `Sourcing → Outreach → First reply → Qualified → TG upgrade → Buy intent → Payment → Unlocked` + asterisk line showing `n leads in` and `unlock rate`.

**Strip 3 — Sequence performance** (drives Experiment 1): table, one row per `(seq_step, variant/config)`; columns: leads in step, step conv %, p50 latency, cost/lead, delta band (best=green). Plus per-tier breakdown (budget/standard/premium) and per-vertical row (roofing/solar/hvac) if multi-vertical enabled.

**Strip 4 — Spend vs leads** (balance): grouped weekly bars (msg spend $, LLM spend $) + unlocked-lead line; below, a "cost per unlocked lead" line with the $1.50 threshold dashed; margin % as an annotation. Pure canvas/SVG — no chart library (keeps the no-build vanilla frontend; CSP blocks CDNs anyway).

**Strip 5 — Retention** (contractor only, small card): "Purchasing again next month" cohort % (M7), 3/6-month cohorts, churn rate. Given tiny contractor counts (likely <20), a simple % + count table beats a chart.

**Consumer-facing (landing pages): nothing visible.** Only the four analytics events + pageviews (§3.1). No analytics widget, no banner, no consent (cookieless), no dead links.

---

## 5. A/B testing plan

### 5.1 Tool choice: custom `experiments` tables (recommended) vs GrowthBook

**Recommended: custom.** Schema (SQLite, lives in the same DB, 50 lines of Python):

```sql
CREATE TABLE IF NOT EXISTS experiments (
  exp_id  TEXT PRIMARY KEY,           -- e.g. 'first_msg_tpl'
  name    TEXT, status TEXT DEFAULT 'draft',   -- draft|running|stopped
  started_at TEXT, ended_at TEXT,
  entity  TEXT DEFAULT 'lead_token'   -- lead_token|session(cookie)|site_visit
);
CREATE TABLE IF NOT EXISTS assignments (
  exp_id TEXT, entity_id TEXT,        -- lead_token / hashed session id
  variant TEXT,                       -- A|B
  assigned_at TEXT DEFAULT (datetime('now')),
  PRIMARY KEY (exp_id, entity_id)
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS variant_config (   -- variant payload JSON in SQLite
  exp_id TEXT, variant TEXT, config_json TEXT,
  PRIMARY KEY (exp_id, variant)
);
```

Assignment: deterministic `hashlib.sha256(f"{exp_id}:{entity_id}").hexdigest()[0] % 2` → 50/50 (plus optional 5% holdout). Server-side in Flask (`before_request` cookie for pricing; `lead_token` for templates). Results are computed *in `/api/metrics`/an `experiments` view*, using the events already flowing — no external stats service. The math for the first cut: simple two-proportion z-test (chi-square equivalent on counts); the `experiments` table makes "stop when p<0.05 or n≥x" honest. Ship a tiny `[learn more]` link? No — vendor-neutral.

**When to move to GrowthBook 5.0** (MIT core; Docker Compose on Mongo/Postgres \+ Redis; enterprise dirs commercial only for SSO/advanced stats): if experiments grow past 3 concurrent, or you want the hosted experiment-UI + sequential testing. Not today: it adds a JS bundle to the vanilla site and a Node service for 2 tests.

### 5.2 Experiment 1 (run first) — first-message template (SMS invite + Telegram greeting)

- **Who:** every outreach lead (largest sample pool in the product; each `start_outreach` send is one sample unit). Randomize per **lead_token** (stable across the convo).
- **Variants:** A (control, current): "I noticed {company} might need roofing help…" (personalized X provides value). B ("question-breaking"): 2-sentence question hook + one credibility line: "Hi {first}, quick Q: is the {company} roof on its way out this year? We run a free AI estimator for {city} — replies in seconds: {invite}".
- **Hypothesis (H1):** B lifts **first_reply rate ≥ +10 pp relative** (from e.g. 12% → 13.2%+), because the question hook interrupts the scan pattern of cold SMS. **Secondary metric:** TG-upgrade rate (zero-fee channel) and qualified rate; guardrail: `stop_optout` rate must not rise > +1 pp.
- **Measure:** Experiment 1 funnel from `events` (seq 2→3→5 logic), 14-day runs, **sequential check**: read at day 7 and day 14; stop for the winner at p<0.05, sample n≥300/arm (at ~100 sends/mo ≈ 60 d — if traffic is that low, accept a 90-day run; do not ship a 1-week verdict).
- **Why first:** it is a string change inside `start_outreach.py` + `app.py:232-236`, needs zero infra, and directly attacks the *cost* side (higher TG-upgrade → fewer paid SMS), i.e. margin.

### 5.3 Experiment 2 (second) — pricing page variant

- **Who:** `/pricing.html` visitors; assignment via cookie (`session` entity), **same URL for both variants** — variant arrives as an HTML class + `umami.track('pricing_view', {variant})` so the Umami funnel stays unbroken (F1 rule §3.1).
- **Variants:** A (control, current `pricing.html` 3-tier + free). B: simplified "one plan, pay per lead" card with a savings slider ($10/$30/$80 toggle showing "50% vs pay-per-use" moves) + hard proof points.
- **Hypothesis (H2):** B lifts **plan_select event (goal) ≥ +10% relative** (e.g. 3% → 3.3% CR) and pricing bounce −10 pp.
- **Gate (honest sample sizing):** only *start* reading results when 30-day unique pricing views ≥ 800 (at current traffic this may be 2–6 months; state that plainly — above that, MDE ≈ 8–10% at 80% power). Until the gate, run the variant but treat numbers as directional.

---

## 6. Alerting spec

Extend the existing pattern (`scripts/t2b_alert.sh`: cron `*/2`, `T2B_ALERT_WEBHOOK`, state-file dedupe, recovery notice — README/RUNBOOK:84-91) with **`scripts/t2b_metrics_alert.sh`** (same shell idiom). It runs 4 tasks; each has a state file; fires **once per incident**, again on resolution (exactly like the current down-alert). Checks read SQLite read-only + `/health`.

| Alert | Threshold (default, configurable) | Check frequency | Source | Severity |
|---|---|---|---|---|
| A1 Reply-latency spike | p50(last 60 min) > **300 s** → warn; > 900 s → crit; or last-60m p50 > 3× the 7-day p50 | every 10 min | `events.latency_ms` | warn/crit |
| A2 LLM breaker open | `openrouter` breaker state OPEN ≥ **3 min** (its `recovery_timeout` is 30 s → 3 min = repeated re-open) | 2 min | G6: add `"circuit": {"openrouter": state, "findymail": state}` to `/health`; script polls it | crit |
| A3 Cost per unlocked lead | trailing 24 h (M9+M10)/unlocks (guard 7-day floor: use 7d if daily unlocks < 3) > **$1.50** → warn; > **$3.00** → crit | hourly | `daily_metrics` | warn/crit |
| A4 Webhook error rate | ≥ 5 `webhook_error` events / 10 min (Twilio sig fail, TG token fail, 5xx from adapters) | 10 min | `events.event_name='webhook_error'` | warn |
| A5 Credit exhaustion spike (informational) | ≥ 10 `402 PAYWALL_CREDITS_EXHAUSTED` per day | daily | log/api errors | info |
| A6 Lead supply drop | 7-day `leads_in` < 50% of prior 7-day | daily | `lead.created_at` | warn |
| A7 Weekly digest (report, not alert) | Sunday 18:00 UTC: unlocked leads, revenue, cost/unlock, p50 latency, dispute rate, experiment status | weekly | `daily_metrics` | info |

**Channels:** Telegram first — the existing `T2B_ALERT_WEBHOOK` (any URL works, so ntfy would too); the owner is already wired (`Bob`, chat 8932953349). **Uptime Kuma** (MIT): worth adding *later* only for a status page + nicer latency graphs; today the 2-min cron covers it and Kuma's value here is small. Never alert on per-message noise; dedupe by state file (already proven) — a 10-min window must produce **one** Telegram message.

Wiring steps: (1) G6 breaker state into `/health` (additive, can't break the existing down-detector), (2) `webhook_error` recording at `app.py:181, 211, 407` (503 cases already log), (3) add cron line `*/10 * * * * … t2b_metrics_alert.sh`, (4) config via `.env`: `ALERT_LATENCY_P50_S=300, ALERT_COST_PER_UNLOCK=$1.50`, in existing `Settings` (fail-safe default).

---

## 7. Data retention & PII policy

Compliance anchor: **18 months**, phone masked/never stored in analytics tables.

| Data | Where | Retention | Action at expiry |
|---|---|---|---|
| Raw `events` | SQLite | 18 months | delete rows → keep in `daily_metrics` rollup (already written daily) |
| `daily_metrics` rollup | SQLite | forever (no PII) | keep |
| Lead rows + `lead_data` JSON (contact PII) | SQLite | 18 months | delete; monthly `t2b_purge.sh` cron (pattern of `t2b_backup.sh`, run 03:35 daily after backup) |
| Conversation transcripts (rolling 2k-char `context` in `user_state.state_json`) | SQLite | **90 days inactive → context nulled; 18 months → row deleted** | null out context for rows with `updated_at < now-90d` (record remains for channel continuity); hard delete at 18 mo |
| `user_state` rows (phone-as-key, needed for SMS reply) | SQLite | 18 months after last message | hard delete phone-keyed rows |
| `processed_events` (idempotency) | SQLite | 90 days | prune |
| `contractor_account`, `subscription`, `audit_log`, payments | SQLite + Stripe (canonical) | **forever** (tax/books) | keep |
| Umami events (visitor traffic) | Postgres | 12 months (Umami site setting; no PII — cookieless) | Umami auto-rollup |

**PII minimization rules (hard):**
1. `events.props` is a **whitelist**: `price_tier, model, variant, intent, seq_step, channel, vertical` only. Never message bodies, never raw phone/email. Generic log lines (G4/G5 captures) are the single write path — no ad-hoc `props` by callers.
2. `lead_id` is the only lead identifier in `events`/`daily_metrics`; raw phone never enters the analytics layer. Lookup of PII stays in `lead` table behind the auth wall.
3. Analytics **API responses** reuse `mask_phone`/`mask_email`/`mask_name` (`api/leads.py:14-40`) for any rendered value; the metrics endpoint must default to masked unless the caller owns the lead.
4. Backups (`t2b_backup.sh` keeps 14) inherit all of the above since they're full DB copies — same 18-month regime; note: a raw production DB dump contains PII, encrypt the `backups/` dir (age or `openssl enc`, or at minimum `chmod 700` + off-machine copy).
5. Umami already cookieless/no-PII → no consent banner needed (GDPR posture aligned with the README's "90% margins, server self-host, zero SaaS footprint" ethos).

Implementation order (phases): **P0 (1–2 d):** §3.2 `events` table + `record_event` + G3 columns + G4/G5 capture + `/api/metrics` skeleton. **P1 (2–3 d):** wire the 4 hardcoded cards (G1) + funnel card + `/health` breaker state (G6) + `t2b_metrics_alert.sh` cron. **P2 (2 wk):** full dashboard strips 3–5, `daily_metrics` rollup + `t2b_purge.sh`, Umami compose + 4 CTA events. **P3 (after traffic gates):** experiments 1 then 2, GrowthBook re-eval.

---

## Sources

- [Best open source analytics tools in 2026 (license + stack comparison)](https://ossalt.com/guides/best-open-source-analytics-tools-2026)
- [Self-hosted web analytics platforms for developers 2026 — Umami/Plausible/PostHog resource needs](https://www.databuddy.cc/blog/best-self-hosted-web-analytics-developers-2026)
- [Self-hosted analytics 2026: ditch GA4 for Umami, Plausible, or PostHog (DEV Community)](https://dev.to/enfernandes/self-hosted-analytics-in-2026-ditch-ga4-for-umami-plausible-or-posthog-28n9)
- [Best privacy-first analytics tools 2026: PostHog vs Plausible vs Umami vs Mixpanel](https://aidev.fit/en/tools/best-website-analytics-tools.html)
- [Umami is — version/feature releases page (v3.3, 2026-07-06; v3.2 heatmaps/revenue; v3.1 boards/replays/CWV)](https://umami.is/blog?_rsc=5fzs1)
- [Umami DeepWiki — funnels (up to 8 steps), custom events, goals, revenue](https://deepwiki.com/umami-software/umami/6.6-real-time-analytics)
- [Umami 3.1 — cookieless tracking, replays, boards (heise)](https://www.heise.de/news/Webanalyse-ohne-Google-Umami-3-1-bringt-Replays-und-eigene-Dashboards-11270258.html)
- [Plausible vs Umami 2026](https://ossalt.com/guides/plausible-vs-umami-2026)
- [GrowthBook — open-core MIT + enterprise commercial license, 5.0.0 (2026-07), Docker Compose](https://github.com/sp0n-7/growthbook) · [GrowthBook 5.0 features (DEV Community)](https://dev.to/jasondevlab/growthbook-50-gives-ai-agents-push-access-to-your-feature-flags-it-just-wont-let-them-publish-34p6) · [artifacts Helm chart v5.0.0](https://artifacthub.io/packages/helm/growthbook/growthbook)
- [Feature flags & experimentation 2026: GrowthBook vs Unleash vs statsig](https://www.stackfyi.com/guides/feature-flag-tools-launchdarkly-statsig-growthbook-unleash-2026)

*(T2B code references: `roofing-lead-bot/app.py`, `state_store.py`, `config.py`, `pricing.py`, `free_tier.py`, `monitor.py`, `circuit_breaker.py`, `ai_conversation.py`, `start_outreach.py`, `api/leads.py`, `api/usage.py`, `frontend/app/index.html`, `scripts/t2b_alert.sh`, `docker-compose.yml`.)*
