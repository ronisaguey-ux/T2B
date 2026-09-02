# T2B Improvement Roadmap

**Date:** 2026-09-02 · **Source:** 10 research reports in `research/` (00–09) · **Status:** plan, no code changed

This is the backend-side synthesis of the 10-agent research pass. The companion document is
`docs/design.md` — the full frontend design spec the new UI should be generated against.

---

## North star (3 metrics that drive everything)

1. **Unlocked leads / month** — the revenue-bearing output.
2. **p50 speed-to-first-reply ≤ 5 min** — the product's differentiator ("replies before humans").
3. **Contribution margin per unlocked lead ≥ 90%** — the company thesis.

Guardrail: dispute rate < 10% (report, don't chase).

**The single most important business fact from research:** monetization is currently UNWIRED.
The only live PaymentLink credits nobody (metadata key mismatch: `buyer` vs `contractor_id`),
and contractors run on the 5-credit DB default, then hit 402. Fixing this is Phase 0, not
"later" — it is the difference between $0/mo and ~$150–400/mo per shop.

---

## Phase 0 — Stop the bleeding (Week 1, ~3–4 days)

### 0.1 Fix the money (highest ROI in the whole plan)
| Item | Location | Fix |
|---|---|---|
| PaymentLink metadata `buyer` → `contractor_id` | `app.py:262` (webhook handler), `closing.py` (link creation) | Metadata key must match what `apply_payment_credit` reads. Add a failing test that creates a payment, posts the webhook, asserts credits landed. |
| Webhook secret fail-open (dev-mode spoof mints credits) | `app.py:262-272` | Placeholder/missing secret = **fatal in ALL environments** except explicit test with `ALLOW_MOCK_WEBHOOKS=1`. Never mint on `ENVIRONMENT=development`. |
| Record `amount_total` + `buyer` | `app.py:288-311` | Event `payment_received` (cost_cents = amount_total) so revenue is measurable (G5). |
| Pricing tiers | `pricing.py:17-25` | Replace $20/$40/$100 sub-tiers with **Starter Pack: 5 credits — $149**, **Pro Pack: 15 credits — $399**. Matches the existing "$150 value" anchor on `pricing.html`. Drop the contradictory sub-tier rows. |
| ROI calculator | `pricing.html` (leads×30 line) | Fix the wrong math; use verified 5-pack economics ($29.80/credit ≈ 93.6% margin). |

### 0.2 Security (report 04 — fixes in priority order)
| ID | Severity | Location | Fix |
|---|---|---|---|
| C-01 | Critical | `app.py:262-272` | See 0.1 — fail-closed webhook secret. |
| C-02 | Critical | `app.py:211-214`, `telegram.py:20-27` | Webhook auth fail-open on empty/"placeholder" secrets → fail-closed 403. |
| C-03 | Critical | `app.py:228-237`, `state_store.py:242-255` | `/start %` LIKE-wildcard mass channel_key takeover + guessable tokens → dedicated `lead_token` column, exact-match lookup, charset validation (`[A-Za-z0-9_-]{16,64}`). |
| C-04 | Critical | `frontend/app/index.html:263-306` | Stored XSS: lead fields interpolated into `innerHTML` unescaped; CSP allows `unsafe-inline` → build DOM via `textContent`, drop `unsafe-inline` from CSP (`app.py:73-77`). |
| H-01 | High | `config.py` | Default session/CSRF fallback secrets → raise on missing. |
| H-02 | High | `state_store.py` | `OR tenant_id='default'` catch-all exposes the pooled lead DB → remove; tenant must be explicit. |
| H-03 | High | `api/leads.py:278` (dispute) | Dispute refunds credit but never un-locks (`is_unlocked` stays 1) → free-lead rotation. Set `is_unlocked=0`, `status='disputed'`. |
| H-04 | High | register / login / request-otp | No rate limiting → brute force + free-credit mass signup + SMS cost abuse. Add sliding-window limiter per IP+phone. |
| H-05 | High | see 0.1 | Pay-then-never-credited. |
| M-01..M-07 | Med | various | M-01 no silent mock fallback on live-API failure; M-02 OTP in-memory+logged, verify-otp issues no session → real session cookie; M-03 `Set-Cookie; Secure`; M-04 stop advertising demo creds; M-05 PII files 644→600; M-06 stop logging PII; M-07 `ENVIRONMENT` defaults to production, dev is explicit. |

### 0.3 Latency (report 07 — measured on the live box)
| Item | Location | Fix | Win |
|---|---|---|---|
| **Async reply pattern** | `app.py:112` (LLM **inline** in webhook) | Webhook acks 200 in <250 ms after idempotency/rate-limit; processing goes to a background worker that drains `outbound_messages` (the table already exists — it just has no consumer). | 10–25×; 8 threads → 20+ msg/s |
| Model tiering | `ai_conversation.py:154` (hardcoded gpt-4o-mini) | Hot path → **`deepseek-v4-flash-vision` for every LLM surface** (classify, extract, reply, escalate — one model, one key path). 350-token clamp on top. This is a **latency** play first (p50 4–6s → 1–2s), cost second (economics says LLM is ~0.7% of COGS). No local models — we're on a laptop; all inference is API. | p50 1–2s, ~90% cheaper |
| Shared HTTP clients | `telegram.py:42`, `sms.py:43`, `router.py` | Per-call `httpx.Client()` → one client per adapter + one shared pool in the LLM layer (retire per-call clients). | −150–300 ms/send |
| Checkpoint fix | `state_store.py:22` | `wal_checkpoint(TRUNCATE)` every 300 s stalls writers up to 5 s and fails silently → PASSIVE checkpoint (or TRUNCATE only at backup time). | kills 5 s stalls |
| Index | `state_store.py:125` | `get_user_state` `channel_key=? OR user_number=?` defeats PK → `idx_user_state_user_number`. | fast lookups |
| Threads + static | `app.py:336/351` | waitress `--threads 8` → 24; `Cache-Control` on static; fix CSP vs Google Fonts (frontend/index.html:30 loads fonts the CSP blocks — add fonts.gstatic.com or self-host). | trivial |

Latency budget after: webhook ack <200 ms · LLM turn p50 1.5 s / p95 3.5 s · portal <250 ms · throughput >20 msg/s. No Redis/Celery — single process + SQLite suffices at this scale.

### 0.4 Compliance (report 05 — TCPA/10DLC/Texas SB 140)
| Item | Location | Fix |
|---|---|---|
| STOP handler | `app.py:195` (STOP currently routes to the AI) | Regex on normalized message (`^(STOP\|END\|CANCEL\|UNSUBSCRIBE\|UNSUB\|QUIT\|REMOVE\|STOPALL\|STOP)[!. ]*$`), no LLM. Exactly one confirmation reply, then silence. |
| Consent columns | `state_store.py:60-67`, `:342-353` | `consent_at`, `consent_source`, `optout_at`, `optout_evidence` on `lead`; opt-out ledger table. |
| Send guard | `sms.py:27-54` | `send_text` refuses opt-out numbers; mirror Twilio 21610. |
| Quiet hours | `sms.py` + `enqueue_outbound_message` | Gate at send+enqueue: 09:00–20:00 local (per-number TZ via `phonenumbers.time_zones_for_number`); Sunday noon–21:00 (TX SB 140). |
| Disclosure line | `ai_conversation.py:184/193` | `marketing_disclosure()` helper: "Msg & data rates may apply. Reply STOP to opt out." on promo-style messages. |
| Cold outreach | `start_outreach.py:40-43` | Outbound promo blasts stay BLOCKED (policy). Sandbox remains sandbox. |
| OTP sender | `security/otp.py:48-50` | Segregate OTP from the marketing sender. |
| Opt-in page | new | Static `/sms-optin` with the 4 required 10DLC elements (type, frequency, "msg & data rates may apply", "Reply STOP"). |
| Privacy page | new | `/api/privacy/:phone` — access + delete (CCPA / Delete Act posture). Retention: consent records 5 yr, raw lead PII 90 days, transcripts 18 mo. |

---

## Phase 1 — Qualification Pipeline v2 (Weeks 2–4, report 08)

### 1.1 Staged pipeline (new `src/core/pipeline.py`)
```
Inbound → Stage 0 pre-flight (deterministic, <5ms, no LLM: STOP/HELP regex, freshness
        lookup → is_returning, media/URL caution flag)
   → [enqueue instant ACK template — fire-and-forget, <1s to carrier]
   → Stage 1 classify (T0): intent 11-way, eligibility, conf, inject_flag
        · inject/suspicious → T1 re-classify
        · conf < 0.70 → T1 (T1 also low → needs_human_review=1)
        · spam/illegal → polite decline, stop; optout → opt-out handler
   → Stage 2 deep extraction (T0, ONLY past the eligibility gate ← cost lever)
        Pydantic `LeadExtraction` (extra="forbid"): slots sqft, roof_age, membrane_type,
        slope, damage_type, leak_now, budget_band, timeline, address_present,
        insurance_claim, injected_content + per-slot {value, confidence, evidence}
        · repair-once loop w/ Pydantic error; then deterministic fallback + review flag
        · any slot conf < 0.60 → ONE follow-up question (max 1/turn, max 2/lead)
   → [deterministic score 0–100 — the LLM never emits the score]
   → [reply T0, T1 for price math] → [contract decisions: sequence start, enrichment gated]
```
**Core principle: "LLMs as constrained data processors"** — the model classifies/extracts/data-attaches;
**rules decide** escalation, scoring, and what gets sent.

### 1.2 Non-negotiables (from research, each CI-asserted)
- **Evidence contract:** every populated slot's `evidence` must substring-match the normalized
  input (`re.search(normalize(evidence), normalized_input)`). Empty slot is legal & preferred.
- **No invented prices:** reply regex-checked: no `$` number outside the configured price list.
- **Never echo user text verbatim** into a reply.
- **Slots inject as data, not prose:** `[FILLED] sqft=2400 (conf .92) | [UNKNOWN] budget_band` +
  last 10 turns; structured `conversation_turn` + `slot_store` replace the flat 2048-char
  `state_json.context` (keep context as legacy shim during migration).
- **Prompt-injection defusing:** MS spotlighting (`␟␟USER␟␟…` region, slots bind only inside),
  server-side URL allowlist (Stripe/Calendly/templates only), `injected_content=True` twice →
  human-review flag.

### 1.3 Scoring v2 (deterministic, explainable, sum=100)
| Signal | Max | Rules |
|---|---|---|
| Project size | 20 | ≥3000:20 · 2000–2999:15 · 1000–1999:10 · <1000:5 · unstated:0 |
| Budget band | 20 | ≥25k:20 · 10–25k:12 · <10k:6 · unstated:0 (never inferred) |
| Urgency | 15 | leak/emergency now:15 · weeks:10 · months:5 · research:0 |
| Damage trigger | 10 | leak/storm/hail/granule:10 · maintenance/aging:4 · none:0 |
| Engagement depth | 15 | 5+turns:15 · 3–4:10 · 2:6 · 1:3 |
| Completeness (membrane+slope) | 5 | both:5 · one:2 · none:0 |
| Responsiveness | 10 | <5min:10 · <30min:6 · <2h:3 · >2h:0 |
| Contact offered | 5 | address:5 · email/property:3 · none:0 |

Bands: **Hot ≥70** (instant contractor ping + priority) · **Warm 45–69** (daily digest) ·
**Nurture <45** (sequence only). `score_json` stores factors + evidence. `quality_score`
(legacy 0–1) stays for back-compat. `api/leads.py` sort: `ORDER BY score DESC, created_at DESC`,
`?sort=score|fresh|highest_contact`, `?band=hot|warm|nurture`.

### 1.4 Model strategy — two models, one job each (cheap + quality machine)
**Model policy (user directive 2026-09-02): NO local inference — API only.** Two-door setup:

| Model | Job | Why |
|---|---|---|
| **deepseek-v4-flash-vision** | ALL text + **still images**: classify, extraction, reply, repair, escalation, and image understanding (MMS/Telegram damage photos → slots) | cheapest capable text model; ~0.0002–5/msg; p50 1–2 s. Single env default. |
| **gemini-3.1-flash-lite** | **Anything deepseek can't see**: video understanding (incoming MMS video), **audio** (voicemail/voice notes), and **image + video GENERATION** (marketing/sequence visuals) | flash-lite is the cheap tier for video/audio perception and media generation; deepseek sees images but not video/audio and doesn't generate. |

Flow: `webhook → if media attached:` **photos → deepseek-v4-flash-vision** (image → damage
slots: damage_type, leak_now, approximate area, insurance evidence, merged into
LeadExtraction); **videos / audio → gemini-3.1-flash-lite** (transcribe/describe → same slot
merge). Generation surfaces (gemini-3.1-flash-lite): personalized visual assets for sequences
(e.g. quote-card image for S3), digest images, marketing visuals — all off the hot path,
cached to `/static/gen/` and never blocking a reply.
Escalation = same model + richer context/effort, not a pricier model (after research: model
escalation buys ~nothing on this vertical, rules decide anyway).

All LLM traffic on one shared `httpx.AsyncClient` pool + per-breaker (reuse
`circuit_breaker.py`; today the live path bypasses it entirely), key round-robin
(`T2B_ROUTER_KEYS`, `T2B_GEMINI_KEY`), deterministic template fallback (never empty reply).
Guardrails: `T2B_ESCALATION_RATE_LIMIT` (default 15% of turns), `T2B_DAILY_LLM_BUDGET`,
per-turn tier+cost→`turn_metrics`.

### 1.5 Schema additions (all idempotent ALTERs in `migrate_state.py` + `_ensure_tenant_tables` guards)
`lead`: `score`, `score_json`, `score_version`, `extraction_json`, `extraction_confidence`,
`needs_human_review`, `phone_e164` (UNIQUE partial index), `normalized_address`,
`first_contact_at`, `last_contact_at`, `is_returning`, `returning_turn_count`, `consent`,
`optout_at`, `sequence_id`, `sequence_state`, `sequence_step`, `score_fallback_used`,
`unlocked_at`, `first_reply_at` (analytics G3).
New tables: `conversation_turn`, `slot_store`, `sequence_run`, `sequence_event`
(`UNIQUE(run_id, step)` — crash-safe no-double-send), `optout_ledger`, `turn_metrics`.

### 1.6 Evals (gate BEFORE replacing the v1 prompt)
50-case golden JSONL (`tests/evals/golden_extraction.jsonl`): 22 core transcripts · 5 returning ·
6 intent edges · 4 optout/HELP · 10 adversarial red-team · 3 garbage. pytest is the gate
(promptfoo for matrix/report only — never block CI on an LLM judge):
intent ≥95% · eligibility ≥92% · core-slot F1 ≥90% · hallucination 0 (≤2% hard) ·
injection-catch ≥90% · fallback-on-clean ≤2% · p95 latency ≤5s (warn). `baseline.json` +
weekly drift cron (OpenRouter swaps providers silently).

---

## Phase 2 — Speed-to-lead + Sequences (Weeks 5–8, report 08)

1. **Three-layer acknowledgment:** webhook 200 <250 ms → template ACK <1 s to carrier
   (new: "Got it! How big is the roof (sq ft) and how old is it?" / returning: "Welcome back…")
   → real reply p95 <5 s (T0 classify+extract+draft in one call, ~2–3 s typical).
   10 s fallback: ACK doubles as the turn (`degraded=1`), result sent as next message.
   User texts again before reply → cancel pending, merge messages, send once.
2. **Sequence engine** (S0 instant → S1 d1 quote → S2 d2 financing → S3 d3 assumptive-choice
   inspection w/ 2 windows → S4 d7 confirm → S5 d14 close → d45 value re-engage, once,
   consent-gated). **Stop-on-reply rule:** any human reply at any step cancels the sequence
   (`state='paused'`) — never send a scheduled message after a reply arrived first.
   "Not ready" → pause 14 d; "booked someone else" → completed + conversion_tag.
   Quiet hours 09:00–20:00 local enforced at the scheduler, not the template.
3. **Re-qualification** for returning leads (slot carry-forward + reclassify, last-value-wins);
   recycled-number suppression (2× unqualified over 180 d).
4. **Enrichment gated** ≥45 (currently runs regardless of qualification); Apollo wiring
   replaces `lead_sourcing.py` mock scrapers (dead code today).
5. Funnel dashboard per sequence step + retention backfill → retune rubric once (2×/yr cadence).

---

## Phase 3 — Analytics & monitoring (report 09)

- **`events` table** (SQLite, same DB — business analytics never leaves the DB; Umami is for
  human visitor analytics only) + `daily_metrics` rollup (PII-free, kept forever).
  Instrument: `llm_intent` (capture `usage` — currently discarded at `ai_conversation.py:174`),
  `first_reply`/`reply_turn` (latency_ms), `outreach_sent`, `payment_received` (amount_total),
  `credit_purchase`, `lead_unlocked`, `disputed`, `breaker_open`, `webhook_error`, `stop_optout`.
- **`GET /api/metrics`** (tenant-scoped, masked fields via `api/leads.py:14-40`): the 12 metric
  definitions (M1–M12) with exact SQL in report 09 §2. Cards render from this — the current
  hardcoded "18 / 78.5% / $145,000 / 24%" stat strip (`frontend/app/index.html:50-71`) is
  fake data and gets replaced.
- **`/health`** exposes breaker states (G6: `{"circuit":{"openrouter":"OPEN"}}`).
- **`scripts/t2b_metrics_alert.sh`** (same shell idiom as `t2b_alert.sh`): A1 latency spike
  (p50>300s warn/>900s crit), A2 breaker open ≥3min, A3 cost/unlocked lead >$1.50 warn/$3.00 crit,
  A4 webhook error rate, A5 credit exhaustion, A6 supply drop, A7 weekly digest (Sunday 18:00 UTC)
  → Telegram (Bob, chat 8932953349). Dedupe by state file: one message per incident.
- **Umami v3.3** (MIT) self-hosted via same-origin proxy → existing strict CSP needs zero
  relaxation. 4 CTA events only (`cta_start_chat`, `pricing_view`, `contact_submit`, `plan_select`).
  Portal traffic gets its own site id. Cookieless → no banner.
- **A/B:** SQLite `experiments`/`assignments`/`variant_config` (50 lines) — GrowthBook only if
  >3 concurrent experiments. Exp 1: first-message template (question-hook vs. current,
  per-lead_token, ≥+10pp first-reply lift hypothesis). Exp 2: pricing page (same URL,
  variant via event property, gate ≥800 pricing views/30d).
- **Retention:** raw events + transcripts 18 mo → rollup + purge (`t2b_purge.sh` monthly);
  `events.props` is a hard whitelist (`price_tier, model, variant, intent, seq_step, channel,
  vertical`) — never message bodies or raw phones; payments/audit forever.

---

## Phase 4 — OSS stack & economics (reports 02, 03, 06)

| Paid today | Replace with | When | Save |
|---|---|---|---|
| OpenRouter gpt-4o-mini | **deepseek-v4-flash-vision** (all text + still images) + **gemini-3.1-flash-lite** (video/audio perception + image/video generation) — API-only, no local inference | P1 | ~90% per-turn cost; latency p50 4–6s → 1–2s |
| Findymail enrichment | python-email-validator + dnspython MX/SMTP + permutation scoring | Phase 1 (gated ≥45) | ~$8–25/mo, scales with success |
| Calendly | **keep free tier** — cal.com went closed-source Apr 2026; cal.diy (MIT) lost core features | — | ~$10–12/mo |
| — | Umami (MIT) · Uptime Kuma (MIT) · healthchecks.io (BSD-3) | Phase 3 | replaces GA/Statuspage |
| Twilio | **stays** — PlaySMS/Kannel = UI layer, no free US transport | — | — |
| Stripe | **stays** — 2.9%+30¢ unavoidable; BTCPay optional future channel | — | — |
| Frontend | htmx (0BSD) + lightweight-charts (Apache-2.0) for portal charts (no CDN — CSP) | Phase 3 | — |

Algo libs (all license-verified, Phase 0–2 — deterministic/CPU-cheap only, **no local model
inference**; the two-door LLM policy covers all "smart" classification): phonenumbers
(Apache-2.0), pydantic TypeAdapter + OpenRouter `json_schema` strict (client-side validation
always — DeepSeek only does `json_object`) + json_repair, SQLite FTS5 trigram + rapidfuzz
dedup, APScheduler 3.11 (pin <4), LightGBM/XGBoost (optional, offline training on the
laptop is fine — inference is one predict() call), Splink (MIT — dedupe-py inactive),
promptfoo (MIT). Dropped vs. research: fastembed/sqlite-vec, SetFit, GLiNER — API-side
classification via deepseek-v4-flash-vision is cheaper than running local models on this
box, and intent classification rides the same call as extraction for free.

**Margin model (verified):** COGS ≈ **$1.00/qualified lead** (SMS 99.3%, LLM 0.7%; worst case
$1.25). 10DLC fixed ≈ $24/mo. $149/5-pack → $29.80/credit → **93.6% margin**; break-even credit
price $1.09. Top risks: lead-acquisition CAC unmodeled ($10–40/qualified lead could make it 30%
not 93%), and the 20% dispute-rate erosion — dispute rate is the guardrail metric.

**Weekly order of operations after Phase 0:** deliverable is the pipeline replacing v1 prompt
ONLY when the eval gate is green; sequences ship only after stop-on-reply + quiet hours are in.

---

## Posture / no-go list (explicitly rejected by research)

- **No local LLM inference** — laptop host; all inference is API (deepseek-v4-flash-vision: text + still images; gemini-3.1-flash-lite: video/audio perception + media generation).
- Cold outbound SMS blasts — policy-blocked at `start_outreach.py`; sandbox stays sandbox.
- Voice, RTB/paid traffic — out of scope.
- Redis/Celery/Kafka — single process + SQLite WAL suffices at this scale.
- Plausible CE (AGPL + ClickHouse), PostHog (10 services) — Umami + SQLite events wins.
- External product-analytics vendor — PII + second source of truth for no gain.
- GrowthBook — parked until >3 concurrent experiments.
- PlaySMS/Kannel — no free US SMS transport; Twilio irreplaceable.
