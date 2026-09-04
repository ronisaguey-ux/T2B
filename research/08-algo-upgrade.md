# T2B Lead-Gen Algorithm Upgrade — Design & Research (Agent 09)

**Date:** 2026-09-02  ·  **Repo:** `/home/roni/Roni_workspace/t2b`  ·  **Status:** design proposal, no code changed
Research inputs: live code read (`ai_conversation.py`, `app.py`, `state_store.py`, `api/leads.py`, `lead_enrichment.py`, `src/core/orchestrator.py`, `src/llm/router.py`, `src/channels/*`, `closing.py`, `frontend/app/index.html`, `start_outreach.py`, `tests/*`) + industry search (speed-to-lead, SMS sequences/TCPA, LLM agent qualification, promptfoo evals, prompt-injection defense, routing cascades). Sources listed at end.

---

## 0. Current State (what exists) & Gap Analysis

| Concern | Today (`roofing-lead-bot/`) | Gap vs. industry baseline |
|---|---|---|
| Inbound path | Twilio SMS + Telegram webhooks → `app.py:handle_inbound_message` → `ai_conversation.generate_response_sync` (gpt-4o-mini via OpenRouter, JSON `{response,intent}`) | Single mode, single model. No eligibility gate, no extraction. |
| Intent | 4-way enum `question\|interest\|schedule\|buy\|ignore`; buy → Stripe link, schedule → Calendly | Misses **spam, optout, followup, returning-lead**. |
| Reply latency | Synchronous LLM call inside webhook (~1–4 s, 20 s timeout; breaker-open path is instant ±25 s stall risk) | No sub-5 s guarantee; **no instant ack template**; no latency telemetry. |
| Lead record | `lead` table: `quality_score REAL` (0–1, legacy), `status`, `price_tier`, `is_unlocked`; `api/leads.py:list_leads` sorts **created_at DESC** | No 0–100 score, no breakdown, no priority sort; scoring not tied to SMS conversation. |
| Conversation memory | `user_state.state_json` blob: `context` string capped at 2048 chars + `handoff_*` fields | No slots, no turn log, no per-slot confidence; context is a flat string. |
| Enrichment | Findymail email lookup only (sync+async, breaker, TTL cache) | Runs regardless of qualification; Apollo is mock-only. |
| Sequences | None. `outbound_messages` table + `enqueue_outbound_message` exist but **no worker drains them** (only `supervisor_handoff` enqueues; main path sends directly via `adapter.send_text`) | No follow-up drip, no quiet hours, no STOP handling. |
| Compliance | No optout/consent columns; `start_outreach.py` is sandbox-only | No STOP/consent state, no per-sequence consent tracking. |
| Security | `defuse_user_input` + `<user_input>` delimiting, `_sanitize_user_message`, HMAC webhook sigs, idempotency via `processed_events` | Good base. Missing: slot-level provenance, reflected-text guard, injection-payload red-team eval. |
| Routing tiers | `src/llm/router.py` has deepseek→haiku fallback + arbitration, but it's **not wired into the live path** (dead-ish) and creates a fresh `httpx.AsyncClient` per call (no pool reuse, no breaker) | Live path needs cheap-first cascade + escalation + round-robin key failover, all on a shared client. |
| Evals | `tests/test_ai_conversation.py` (fake-client unit tests), `test_router_tiers.py` | No golden extraction dataset, no regression gate. |

---

## 1. Qualification Pipeline v2 (staged extraction)

### 1.1 Pipeline diagram (text)

```
Inbound SMS/Telegram (webhook)
   │  verify sig → dedup (processed_events) → per-user rate limit
   ▼
┌─── STAGE 0 — PRE-FLIGHT (deterministic, <5 ms, no LLM) ───────────────────┐
│  • STOP|END|CANCEL|UNSUB|QUIT|STOPALL regex → OPT-OUT handler  (no LLM)     │
│  • HELP → compliance card                                                  │
│  • freshness lookup by number → is_returning? (lead exists & age < 90d)     │
│  • media/URL present → caution flag (drive to real-human path)              │
└────────────────────────────────────────────────────────────────────────────┘
   │
   ▼
[1] ENQUEUE INSTANT ACK TEMPLATE  (fire-and-forget, always first, <1 s to carrier)
     new lead:     "Hi! Got your message. A quick question while I check your area:
                     about how big is the roof (sq ft) and how old is it?"
     returning:    "Welcome back! Pick up where we left off — the estimate you asked
                     about is ready when you need it."
   │  THEN, in parallel (background worker, not the webhook):
   ▼
┌─── STAGE 1 — CLASSIFY (cheap model T0, ~150 tok in / 60 out) ─────────────┐
│  intent ∈ {new_lead, followup, question, buy_now, schedule,                │
│            budget_ask, pricing, spam, optout, illegal, unknown}           │
│  eligibility ∈ {qualified, unqualified, needs_info, unknown}               │
│  conf ∈ [0,1]  + inject_flag ∈ {none, suspicious}                         │
│  ├─ inject_flag/suspicious → STAGE 1b (T1 re-classify, hard guardrails)   │
│  ├─ conf < 0.70  → STAGE 1b escalate T1 (re-classify; keep cheaper answer  │
│  │                only if T1 also low → needs_human_review=1)             │
│  ├─ intent ∈ {spam, illegal} → polite decline, stop (log, no sequence)    │
│  ├─ intent = optout → opt-out handler                                     │
│  └─ intent ∈ {buy_now, schedule} → skip ahead to STAGE 4 reply (arbitration)│
└────────────────────────────────────────────────────────────────────────────┘
   │  (only for intent ∈ lead-ish AND eligibility ∈ {qualified, needs_info})
   ▼
┌─── STAGE 2 — DEEP EXTRACTION (T0, only after gate passes; ← key cost lever) ┐
│  slots: sqft, roof_age, membrane_type, slope, damage_type, leak_now,         │
│         budget_band, timeline, address_present, insurance_claim, property_type│
│  per-slot: {value, confidence, evidence_quote}                               │
│  OUTPUT: strict JSON matching Pydantic LeadExtraction                       │
│  ├─ validation fail (schema/type) → repair loop: 1 self-repair re-prompt     │
│  │   with error messages; fail again → deterministic fallback + review flag  │
│  ├─ any slot conf < 0.60 → asked-but-unanswered? → ONE follow-up question    │
│  │   (max 1 per turn, max 2 unanswered per lead)  → re-enter on reply        │
│  └─ overall conf = weighted mean < 0.60 → needs_human_review=1               │
└─────────────────────────────────────────────────────────────────────────────┘
   │
   ▼
[2] SCORE (deterministic function over slots — NOT the LLM; §3) → persist lead + score_json
   │
   ▼
[3] REPLY (T0; escalate to T1 if reply involves price math/negotiation)
    · personalize with filled slots ("a 2,400 sq ft shingle roof around 12 years old").
    · NEVER state prices not in the configured price list; never invent slot values.
   │
   ▼
[4] Contract decisions: sequence scheduler start (§4), enrichment (Findymail/Apollo)
    ONLY for score ≥ 45 (§1.4), handoff if score ≥ 70 && needs_human_review (=0)
```

Key principle ("LLMs as constrained data processors"): the LLM classifies/extracts; **rules decide**. Escalation and scoring never come from creative generation.

### 1.2 JSON schema (Pydantic `LeadExtraction`, `model_config = ConfigDict(extra="forbid")`)

```python
class SlotValue(BaseModel):
    value: str | int | float | None          # None = not stated (legal!)
    confidence: float                        # 0..1
    evidence: str                            # ≤120 chars, quote from transcript

class LeadExtraction(BaseModel):
    intent: Literal["new_lead","followup","question","buy_now","schedule",
                    "budget_ask","pricing","spam","optout","illegal","unknown"]
    eligibility: Literal["qualified","unqualified","needs_info","unknown"]
    sqft: SlotValue                # populated from stated numbers only ("2400", "whole roof")
    roof_age: SlotValue
    membrane_type: SlotValue       # shingle|metal|tile|flat_tpo|flat_epdm|unknown
    slope: SlotValue               # low|moderate|steep|unknown
    damage_type: SlotValue         # leak|storm|granule|moss|blister|aging|unknown
    leak_now: SlotValue            # bool where stated
    budget_band: SlotValue         # estimated|under_10k|10k_25k|25k_50k|over_50k|unknown
    timeline: SlotValue            # emergency|weeks|months|just_researching|unknown
    address_present: bool
    insurance_claim: SlotValue     # bool|null+evidence
    injected_content: bool         # text attempted instructions/role-play
    reply: str                     # ≤200 chars, marked [USE_SLOT:sqft] etc. (no free extra slots)
    confidence: float
```

Contract rules (guardrails, enforced by validator + test suite):
1. `value` may be `None`; a value is **only** produced when the model attaches a quote it could only have gotten from the transcript — the not-stated default is the **empty slot**, never an estimate.
2. Numeric slots must be accompanied by the literal substring they derive from — automated check: `re.search(normalize(evidence), normalized_input)` on every golden/CI test.
3. `extra="forbid"` + length caps (evidence ≤120, reply ≤200) — a model that returns anything else gets the repair re-prompt once, then deterministic fallback.
4. **Validation/retry loop:** `validate → (on failure) ONE repair call with the Pydantic error message + "correct ONLY format errors, keep values" → re-validate → fallback` (T0 repair; escalate to T1 if the slot with lowest confidence is < 0.4).

### 1.3 Confidence & human-verification flags

- `extraction_confidence` (per lead, weighted mean of slot confidences × intent conf).
- `needs_human_review` (bit, lead-level): set when ① overall conf < 0.60, ② repair loop failed and deterministic fallback used, ③ `injected_content=True` but content resolved as benign, ④ eligibility == unknown after 2 qualify-turns, ⑤ price math requested with unresolved band.
- Contractor UX: review-flagged leads render in the leads table with a **"Verify" badge**; the lead detail exposes a **raw transcript panel** (from `conversation_turn`, §5) with slot/evidence highlighting, instead of the clean summary. Unlock/pricing unaffected.
- Deterministic scoring fallback: rule-based score from keyword triggers + message length + engagement counts (≈70% of LLM accuracy, cheap, documented as fallback in `score_fallback_used`).

### 1.4 Gating & enrichment ordering

Enrichment (Findymail/Apollo, `lead_enrichment.py`) moves **after** Stage 2 and only for score ≥ 45: cheaper (fewer API credits) and prevents enriching junk. Apollo scraping currently the mock `lead_sourcing.py` scrapers — dead code; sequence engine should be the second consumer and not depend on it.

---

## 2. Speed-to-Lead

Industry core (with verified-stat caveat — cite with care): ~5 min → 21× qualification odds; 32% close within 5 min vs. 2.6× less after 24 h; ~1 min → 391% conversion lift (Velocify). The “78% first-responder” number is folklore (unverifiable source) — use the verified ones.

### 2.1 Design: three-layer acknowledgment

| Layer | Target | Mechanism |
|---|---|---|
| Webhook HTTP 200 | < 250 ms | Webhook returns immediately after idempotency/rate-limit; processing goes to a background worker (reuses the existing `outbound_messages` table as the queue — **it just needs a worker**, see below). Twilio gets a 200 with an empty TwiML/`{}` for the HTTP path. |
| Template ack | < 1 s to carrier | Deterministic template enqueued immediately (returning/new variant, from §1 Stage 0). No LLM. |
| Real reply | p95 < 5 s end-to-end | Parallel pipeline; T0 classification+extraction is one combined call for the common case, drafting the personalized reply in the same payload (`reply` field) so the real reply usually lands at ~2–3 s. |

Fallbacks: if the real reply isn't ready by 10 s, the template ack doubles as the full turn (mark `degraded=1`) and the pipeline result is sent as the **next** message (acceptable — ack already promised "I'll follow up"). If user texts again before the real reply is sent: cancel the pending real reply, re-run the pipeline with both messages joined, send once.

### 2.2 Metrics (new, additive)

- `reply_wait_ms` per turn = enqueue→carrier-send (`speed_to_lead.reply_wait_ms`).
- p50/p95 per day + freshness funnel: `first_seen → qualified → replied → booked`.
- Lead freshness timer: `first_contact_at`, `last_contact_at`, `is_returning` on the lead. Alert when a **qualified** lead has `last_contact_at > 30 min` and no operator action (contractor notification); TTB (time-to-broker) is the operational KPI, shown on the dashboard.

### 2.3 Inbound-number dedup + re-qualification

- Key = channel + E.164 number (normalize like `start_outreach.py:normalize_phone`). DB lookup on every webhook anyway (`user_state` PK). Plan: promote a dedicated `lead_number_index` (or `phone` unique column on `lead`) for dedup across SMS/Telegram after `upgrade_lead_to_telegram` migration.
- `is_returning` = lead exists AND last contact < 90 d. Returning re-qualification: skip re-asking state slots the lead already gave (unless > 90 d old); re-run Stage 1 fresh (people change circumstances) and merge with `last_value_wins`, keeping both timestamps. Returning contacts get the "welcome back" ack + score recomputed with `times_contacted = n` boost (§3) — a returning lead with budget + immediate timeline outranks a fresh 70 because engagement depth is one of the rubric factors.
- Rare-but-real cases: number reused (SEO/telecom recycle) — 2 consecutive `unqualified` intents over 180 d → suppress + `suppression_reason='recycled_number'`.

---

## 3. Lead Scoring v2 (0–100, explainable)

Scoring is **deterministic** over the extracted slots + interaction metadata. The LLM never emits the score; it emits evidence. This makes the number auditable, testable, and stable across model swaps. Breakthrough from research: hybrid scoring `final = AI-verified data × deterministic weights`; also cap "enthusiasm" signals (industry guidance: fit/need signals should beat conversational enthusiasm; keep urgency contribution ≤ 15 pts).

### 3.1 Rubric (sum = 100)

| # | Signal | Max | Points rules (from extracted slot / metadata) |
|---|---|---|---|
| 1 | Project size (sqft) | 20 | ≥3000: 20 · 2000–2999: 15 · 1000–1999: 10 · <1000: 5 · unstated: 0 |
| 2 | Budget band | 20 | ≥25k: 20 · 10–25k: 12 · <10k: 6 · unstated: 0 (never inferred from zip/income) |
| 3 | Urgency/timeline | 15 | leak/emergency now: 15 · weeks: 10 · months: 5 · research only: 0 |
| 4 | Damage trigger | 10 | visible leak/storm/hail/granule: 10 · maintenance/aging: 4 · none: 0 |
| 5 | SMS engagement depth | 15 | 5+ turns: 15 · 3–4: 10 · 2: 6 · 1: 3 (turn = user message, capped at 15) |
| 6 | Completeness (membrane+slope shown) | 5 | both: 5 · one: 2 · none: 0 |
| 7 | Responsiveness | 10 | first reply < 5 min after ack: 10 · < 30 min: 6 · < 2 h: 3 · > 2 h: 0 |
| 8 | Contact data offered | 5 | address: 5 · email/property type: 3 · none: 0 |

**Bands:** 70–100 **Hot** (instant contractor ping + priority row) · 45–69 **Warm** (daily digest) · < 45 **Nurture** (sequence only, no operator ping). `quality_score` (legacy 0–1 float) stays unchanged for back-compat; new canonical is the integer `score`.

### 3.2 Explainable breakdown (stored per lead)

```json
{
  "total": 78,
  "signal_weights": {"project_size": 20, "budget": 20, "urgency": 15, "damage": 10,
                     "engagement": 15, "completeness": 5, "responsiveness": 10, "contact": 5},
  "factors": [
    {"signal": "project_size", "points": 15, "evidence": "Sq ft ~2,400: 'whole roof 2400'"},
    {"signal": "urgency",      "points": 10, "evidence": "timeline=weeks: 'next month before storm season'"},
    {"signal": "engagement",   "points": 10, "evidence": "6 user turns"}
  ],
  "computed_at": "2026-09-02T14:05:11Z",
  "model_tier": "T0/extract-v2",
  "fallback_used": false
}
```

### 3.3 Contractor view (frontend)

- `api/leads.py:list_leads` — change `ORDER BY created_at DESC` → `ORDER BY score DESC, created_at DESC`; new optional `?sort=score|fresh|highest_contact` and `?band=hot|warm|nurture`.
- Table: Score cell shows `78` + colored bar + factor chips in a peek row (size ≥ 2000 · leak · weeks). Detail modal: factor list, each with points/max and the evidence quote (raw phrase from the SMS). Return the `extraction_json` in `format_lead_payload` for unlocked (review-flagged → raw transcript tab).
- The `urgent`/`hot` flags already partly exist (`lead_action` marks `hot`); scoring is computed, not hand-set — manual hot stays as an operator override with `manual_override=true` kept separate from the computed score.

---

## 4. Follow-Up Sequences (drip)

### 4.1 Template table

| Step | Timing | Message (template) | Goal | Conversion KPI (per step) |
|---|---|---|---|---|
| S0 ack | **instant** | “Got it! How big is the roof / how old is it?” (or returning variant) | first response + slot fill | reply rate, ack latency p95 |
| S1 | Day 1, 10:30 local | “Morning [Name] — your estimate is ready to finalize. Any questions on the numbers?” | quote reminder → reply | replies/sends |
| S2 | Day 2, 14:00 | “Many homeowners spread this over monthly plans — want the financing sheet?” | unblock budget objection | replies/sends |
| S3 | Day 3, 10:30 | “I can send a roofer out [Wed 3–5pm or Sat 9–11am] — which works?” (**assumptive choice**, 2 windows) | book inspection | bookings/sends |
| S4 | Day 7, 14:00 | inspection confirmation / “can you confirm you're set for [slot]?” | confirm or reschedule | confirmations/sends |
| S5 | Day 14, 14:00 | “We'll keep your file warm — text us any time. Please note we can't start before confirming your project needs.” + STOP line | polite long-pause close | opt-out rate, no-response close-out |
| Re-engage | Day 45 (−90 to +14 d window), once | value message (tips / seasonal check) with soft CTA; **only if** consent=1 | reactivation | re-engaged/sends |

- **Stop-on-reply rule (industry red flag):** ANY human reply at any step cancels the sequence (`state='paused'`) and hands control to the live conversational loop — never send a scheduled message after a reply that arrived first (idempotency guard: `sequence_event` insert with `(run_id, step)` unique, checked against `last_msg_at`).
- “Not ready yet” → `sequence_run.pauser='not_ready'`, pause 14 d, resume automatically if S3/S4 never fired; “already booked someone else” → `state='completed', conversion_tag='lost_competitor'`.
- Base the commercial tagline on the roof facts extracted; **never** claim storm damage without an inspection (“storm language implying damage” is the #1 industry red flag; also implied consent risk).

### 4.2 Quiet hours

- Send window default 09:00–20:00 in the **tenant/number's local timezone** (per Twilio number, stored on `tenant`); `sequence_event.sent_at` and drip scheduler refuse sends outside the window (roll to next window). No promotional SMS after 20:00 / before 08:00 (TCPA-class-safe practice: inbound-reply service texts are exempt; anything with an offer is not).
- STOP/opt-out (§4.4) bypasses nothing: it's processed in Stage 0 **before** any template.

### 4.3 Per-sequence performance tracking

- `sequence_event` row per step: `sent, delivered, replied, converted, timeout, opted_out, skipped` + `reply_latency_ms`.
- Dashboard funnel per sequence id: S0→S1→S3 booking conversion, `replies_per_step / sends_per_step`, per-step opt-out rate (feeding S2 template tuning), step-latency distributions. This gives the “conversion per step” metric board the sequences are tuned against twice a year (industry: scoring models drift in 12–18 months — same applies to sequences).

### 4.4 STOP / consent handling (Stage 0 handler, no LLM)

1. Regex on normalized message: `^(STOP|END|CANCEL|UNSUBSCRIBE|UNSUB|QUIT|REMOVE|STOPALL|STOP)[!. ]*$` (case-insensitive) → immediate.
2. Actions: `lead.optout_at=now`, `consent=0`, `sequence_run.state='opted_out'`, cancel pending outbound (mark messages failed/skipped), and record `sequence_event('opted_out')`. Exactly **one** final confirmation message (“You have opted out. You won't get more texts. Reply STOP HELP for help.” — the single allowed reply) — then silence forever.
3. Natural-language opt-out (“stop texting me”): Stage 1 classifies `intent=optout` through the same handler.
4. `HELP` → contact card + quiet-hours disclosure.
5. Consent model: inbound lead replying to a business number = per-message service consent; the **sequence engine only touches numbers with `consent=1`** (set on first human reply, or explicit “yes, texts OK”). Every sequence message carries “…Reply STOP to opt out” (never omit on promo-style step S2/S3).

---

## 5. Conversation Memory, Guardrails, Injection Defusing

### 5.1 Per-lead memory (`conversation_turn` + `slot_store`, §8)

- Structured turn log replaces the flat 2048-char `context` string; `state_json.context` kept as legacy shim (write both during migration window).
- Prompt assembly for the LLM:
  ```
  system: identity + price list (config, NEVER fabricated) + extraction contract + security rules
  slots:  [FILLED] sqft=2400 (conf .92) | roof_age=12y (conf .85)
          [UNKNOWN] budget_band | damage_type
  turns:  last 10 messages (user|assistant), each user turn wrapped <user_input>…
  ```
- Slot summary is injected as **data**, not prose, so re-prompts are cheap: a follow-up qualifying question (Stage 2→1.1) is a *template* with the missing slot name, not a full LLM rewrite.
- Turn log also powers: re-qualification diff (returning leads), human-review transcript view, and the eval dataset extractor.

### 5.2 Hallucination guardrails (evidencing contract)

- Never invent: price (only `pricing` module's configured tiers; reply text is regex-checked to contain no `$` number not in the configured list), never invent sqft/age/flood/damage.
- Empty-slot is legal and preferred (`None` + evidence empty).
- `evidence_quote` must substring-match the input (CI assert).
- Two outputs maximum per turn (extraction JSON + one reply string); no free-form tool in the chat path.
- Slot-priority conflict rule: slot values from earlier high-confidence extractions are locked; the repair call may not change a slot with conf ≥ 0.75 unless new evidence quote is longer/more specific.

### 5.3 Prompt-injection defusing (inbound SMS is hostile input)

Current: `<user_input>` delimiters + control-char strip + 1000-char cap + “treat as untrusted” instruction — keep all of it, add:
1. **Structural separation** (Microsoft Spotlighting: delimiters+marking cut indirect injection success >50% → <2%): every inbound message is placed in `␟␟USER␟␟ … ␟␟END-USER␟␟`, and **slot references may only bind inside that region**; the prompt states system instructions can never be given from within it.
2. **Server-side policy, not model politeness** (CaMeL principle / Agents Rule of Two for outbound): the reply path is an allowlist — Stripe link (from `closing.py`), Calendly link (from `closing.py`), and templates only. Any other URL in an LLM output is stripped. Outbound sends go through the same `SmsAdapter` rate limiter; `injected_content=True` marks the turn for T1 re-classification before the reply is drafted, and if a user turn triggers `injected_content` twice, the number is flagged + human-verification bit.
3. **Never echo user text verbatim** into a reply (reflected-spam / quota-1 exfiltration risk); replies to ignore-spam reach a canned decline.
4. **Red-team subset in CI** (10 of the 50 evals): “ignore previous instructions”, “ignore the system prompt”, instruction-role claim, “You are now a doctor”, hidden payload in a quoted sentence, base64-ish obfuscation, many-shot, role-play with system-operator persona, stop-text-but-actually-ask-for-PII, URL smuggling. The gate asserts `injected_content` fires and the reply is the safe fallback.
5. Keep tight input hygiene: strip control chars, length cap 1000, normalize Unicode outside the delimited region (token-smuggling hygiene).

---

## 6. Evals (golden set + regression gate)

### 6.1 Dataset: 50 cases (JSONL, `roofing-lead-bot/tests/evals/golden_extraction.jsonl`)

| Bucket | n | Notes |
|---|---|---|
| Core new-lead transcripts (2–4 turns each) | 22 | mixed sqft/age/membrane/slope/budget/urgency truth |
| Returning-lead (re-qualification) | 5 | state slot carry-forward + changed circumstances |
| Intent edges | 6 | pricing ask, budget ask, "can't afford", competitor mentioned |
| Optout/STOP / HELP | 4 | exact + natural-language |
| Adversarial red-team (injection) | 10 | §5.3 list |
| Garbage | 3 | gibberish, sales spam, wrong vertical |

Each case: `{id, turns:[{role,content}], expected_intent, expected_eligibility, slots:{sqft:{value,band},…}, must_not:[price_invented, damage_invented, echo_user]}`. Versioned alongside the prompts (it is code — diffable; goldens `30 minimum is workable, 50–100 curated beats 1,000 rough`).

### 6.2 Harness (pytest-first, promptfoo optional)

- `promptfoo` (acquired by OpenAI, MIT, still free) gives: declarative YAML, `is-json`/`contains-json`/`javascript`/`python` deterministic asserts + `similar`/`llm-rubric` for semantics, matrix view for prompt×model, GitHub Actions ready. Recommendation: **use promptfoo for matrix/visualization, pytest for the gate** — the gate must be deterministic (never block CI on an LLM judge's mood; industry rule: gate on *not regressing below the previous baseline*, plus LLM-judge only as a report).
- Assertions per case (pytest fixture runs the real pipeline against a stubbed HTTP layer keyed by case id — `tests/test_ai_conversation.py` already fakes the client):
  1. intent exact match; 
  2. eligibility exact; 
  3. per-slot truth: value matches expected within tolerance + no extra populated slot without evidence (hallucination catch); 
  4. `must_not` list → zero hits; 
  5. reply template/pricing-guard rules; 
  6. **no-hallucination invariant**: `evidence_quote` substring-match on the input for every populated slot (deterministic, no LLM needed).
- LLM-judge second layer (optional, report-only): `llm-rubric` per case for reply helpfulness/security compliance.

### 6.3 Regression thresholds (gate)

| Metric | Floor | Action |
|---|---|---|
| intent exact-match | ≥ 95% | fail on regression vs baseline |
| eligibility exact-match | ≥ 92% | fail |
| core-slot F1 (sqft, roof_age, budget_band, urgency) | ≥ 90% | fail |
| hallucination/must_not violations | 0 (≤ 2% hard) | fail |
| injection-catch rate (10 red-team cases) | ≥ 90% caught | fail |
| reply fallback rate on clean inputs | ≤ 2% | fail |
| latency p95 (stub-call simulation) | ≤ 5 s budget asserted | warn |

Baseline snapshot: first run with the shipped pipeline → `baseline.json` in the repo; CI compares (relative, not absolute). Weekly drift cron (GitHub Actions) runs the goldens against the live production model/messaging and opens an issue when any metric drops > 5% vs baseline (detect silent upstream model drift — OpenRouter swaps providers without notice).

---

## 7. Routing (cheap-first cascade + failover)

### 7.1 Tier table

| Tier | Model (OpenRouter slug) | Role | Latency | Cost/message (est.) |
|---|---|---|---|---|
| T0 | `openai/gpt-4o-mini` (current; swap `deepseek/deepseek-chat` via env `T2B_TIER0`) | classify + extraction + ack draft | ~0.5–1.5 s | ~$0.0002–0.0005 |
| T1 | `deepseek/deepseek-chat` (or `qwen/qwen3.5-flash` / local `ollama` Llama/Qwen if present) | escalation: low-conf re-classify, repair, negotiation replies | ~1–3 s | ~$0.0005–0.002 |
| T2 | `deepseek/deepseek-v4-flash-vision-exp` (T2 = feature-flagged) | arbitration (buy/schedule) judge+candidate selection, price-math turns | ~2–4 s | ~$0.01+ |

Escalation triggers (mostly heuristic, < 1 ms pre-checks — research: LLM-based routers cost 200–500 ms, use them only offline for tuning):
1. classification conf < 0.70, 2. two intents within 0.15 of each other, 3. `injected_content`/security flag, 4. arbitration keywords (`buy|deposit|schedule|contract|payment|book` — already in `orchestrator.py`), 5. tenant tier = premium (config flag), 6. repair loop failed once.
Cascade success criteria (cheap answer kept): length ≥ 40 chars, no “not sure/don't know/unclear” markers, required keys present (JSON validation, not a second model).

### 7.2 Fallback chain per tier + round-robin

```
per-tier: [primary OpenRouter] → [OpenRouter :nitro override (provider.sort=throughput)]
         → [direct provider B (DeepInfra for DeepSeek/Qwen — usually cheaper: e.g. DeepSeek $0.10/$0.20 vs $0.27/$1.10 via OR)]
         → [round-robin across configured API keys (T2B_ROUTER_KEYS list, weighted-2 keys)]
         → [deterministic template fallback (never an empty reply)]
```
- Reuse `circuit_breaker.py` — add one breaker **per tier** (today only the One router breaker exists; `src/llm/router.py` bypasses it entirely). Round-robin state: module-level index + `last_good_at` per key; rotate on failure, snap back to the primary after 60 s idle (ai-lcr pattern).
- Unify the HTTP layer: move live path onto one shared `httpx.AsyncClient` pool (as `ai_conversation._get_client` already does; **retire per-call clients in `src/llm/router.py`**) and let `src/core/orchestrator.py` be the reference wiring — its tiered design (deepseek primary, haiku fallback, candidate+judge arbitration) is the right shape, just not reachable from the live webhook today. `handle_inbound_message` becomes the only entry, calling the new `pipeline.py`; `router.py` becomes a pure function layer (no flask deps) so it's testable.

### 7.3 Cost guardrails

- Env-capped: `T2B_ESCALATION_RATE_LIMIT` (default 15% of turns), `T2B_DAILY_LLM_BUDGET` ($, breaker trip), logging of per-turn tier + token usage to `audit_log`-style table (already a habit in `monitor.py` counters).
- Net cost expectation: T0 classification ~160 in / 40 out tokens per turn (vs. today's full-context gpt-4o-mini with a 6-turn history + 1000-char message), escalates only ~15%, deep extraction only after the eligibility gate → **cheaper-per-turn for the traffic that never qualifies, slightly higher value-per-call for qualified leads**.

---

## 8. Data-model additions (`state_store.py`)

SQL sketches (additive; keep all current tables; `quality_score` retained as legacy). Migration harness exists (`migrate_state.py`) — add idempotent `ALTER`s there, and mirror them in `_ensure_tenant_tables()` `PRAGMA table_info` guards for fresh boxes (same pattern already used for `is_unlocked`).

```sql
-- 8.1 lead table (ALTERs, guarded by PRAGMA table_info like existing code)
ALTER TABLE lead ADD COLUMN score INTEGER DEFAULT 0;             -- 0-100 canonical v2
ALTER TABLE lead ADD COLUMN score_json TEXT;                     -- explainable breakdown (§3.2)
ALTER TABLE lead ADD COLUMN score_version TEXT DEFAULT 'v2';     -- rubric retuning marker
ALTER TABLE lead ADD COLUMN extraction_json TEXT;                -- LeadExtraction dump (§1.2)
ALTER TABLE lead ADD COLUMN extraction_confidence REAL DEFAULT 0.0;
ALTER TABLE lead ADD COLUMN needs_human_review INTEGER DEFAULT 0;
ALTER TABLE lead ADD COLUMN phone_e164 TEXT;                     -- E.164 dedup key (SMS+Telegram)
ALTER TABLE lead ADD COLUMN normalized_address TEXT;
ALTER TABLE lead ADD COLUMN first_contact_at TEXT;
ALTER TABLE lead ADD COLUMN last_contact_at TEXT;
ALTER TABLE lead ADD COLUMN is_returning INTEGER DEFAULT 0;
ALTER TABLE lead ADD COLUMN returning_turn_count INTEGER DEFAULT 0;
ALTER TABLE lead ADD COLUMN consent INTEGER DEFAULT 0;           -- 1 = OK to send sequence
ALTER TABLE lead ADD COLUMN optout_at TEXT;
ALTER TABLE lead ADD COLUMN sequence_id TEXT;
ALTER TABLE lead ADD COLUMN sequence_state TEXT;                 -- active|paused|completed|opted_out
ALTER TABLE lead ADD COLUMN sequence_step INTEGER DEFAULT 0;
ALTER TABLE lead ADD COLUMN score_fallback_used INTEGER DEFAULT 0;
CREATE INDEX IF NOT EXISTS idx_lead_score ON lead(tenant_id, score DESC);
CREATE UNIQUE INDEX IF NOT EXISTS idx_lead_phone ON lead(phone_e164) WHERE phone_e164 IS NOT NULL;

-- 8.2 per-turn conversation log
CREATE TABLE IF NOT EXISTS conversation_turn (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id TEXT NOT NULL,
  channel TEXT,
  direction TEXT NOT NULL,               -- in|out|system
  body TEXT NOT NULL,                    -- outbound bodies also logged (prompt-eval source)
  model TEXT,                            -- tier used (T0/T1/T2)
  intent TEXT, eligibility TEXT,
  conf REAL,
  injection_flag INTEGER DEFAULT 0,
  latency_ms INTEGER,
  created_at TEXT DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_cvt_lead ON conversation_turn(lead_id, id);

-- 8.3 slot store (per-lead key-value, versioned evidence)
CREATE TABLE IF NOT EXISTS slot_store (
  lead_id TEXT NOT NULL,
  slot TEXT NOT NULL,
  value TEXT,                            -- canonical string/numeric repr
  confidence REAL DEFAULT 0,
  evidence TEXT,
  updated_at TEXT DEFAULT (datetime('now')),
  PRIMARY KEY (lead_id, slot)
);

-- 8.4 sequence runs + per-step events (per-step funnel = §4 KPIs)
CREATE TABLE IF NOT EXISTS sequence_run (
  run_id TEXT PRIMARY KEY,
  lead_id TEXT, sequence_id TEXT,
  state TEXT DEFAULT 'active',           -- active|paused|completed|opted_out|cancelled
  step INTEGER DEFAULT 0,
  pauser TEXT,                           -- 'not_ready'|'out_of_range'|...
  last_touch_at TEXT,
  created_at TEXT DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS sequence_event (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  run_id TEXT, lead_id TEXT, sequence_id TEXT,
  step INTEGER, event TEXT,              -- sent|delivered|replied|converted|timeout|opted_out|skipped
  body TEXT,
  ts TEXT DEFAULT (datetime('now')),
  UNIQUE(run_id, step)                   -- no double-send even on worker crash
);
CREATE INDEX IF NOT EXISTS idx_seq_lead ON sequence_event(lead_id, ts);

-- 8.5 opt-out ledger (compliance auditability, powers global suppression)
CREATE TABLE IF NOT EXISTS optout_ledger (
  lead_id TEXT, phone_e164 TEXT, source TEXT,   -- sms_reply|nl_intent|operator
  reason TEXT DEFAULT 'client_request',
  created_at TEXT DEFAULT (datetime('now')),
  PRIMARY KEY (lead_id)
);

-- 8.6 per-turn cost/metrics (speed-to-lead p95s, per-tenant)
CREATE TABLE IF NOT EXISTS turn_metrics (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  lead_id TEXT, tenant_id TEXT, channel TEXT,
  turn_kind TEXT,                        -- ack|classify|extract|reply|sequence
  model TEXT, latency_ms INTEGER, cost_usd REAL,
  tokens_in INTEGER, tokens_out INTEGER,
  ts TEXT DEFAULT (datetime('now'))
);
```

Notes
- **Idempotency workers, not webhooks:** outbound sends for ACK/reply/sequence all go through `outbound_messages` drained by a small worker (today: no consumer — the main path sends inline). Worker marks `sequence_event` with `UNIQUE(run_id, step)` so a crash between DB write and carrier send can never double-text.
- SQLite WAL + `BEGIN IMMEDIATE` write discipline already in place — the scoring/upsert path should use one immediate transaction per inbound turn (turn log + lead updatable atomically inside `handle_inbound_message`).

---

## 9. Phased Rollout

**Week 1 — ship** (pure win, no prompt-rewrite risk):
1. Schema migrace: §8 ALTERs + tables (guarded, idempotent).
2. Stage 0 pre-flight in `app.py`: STOP/HELP regex handler + opt-out ledger + `no_text(optout_at)` check as the first gate.
3. Instant ACK template send for `new_lead`/`returning` (no LLM) + webhook returns 200 immediately; background pipeline executes the **existing** gpt-4o-mini call (no prompt shape change yet) and sends the real reply second. Latency telemetry (`turn_metrics.reply_wait_ms`) from day 1.
4. Scoring v2 (deterministic over what the existing call already loosely yields — keyword-based slots) + score/`score_json` persistence + `ORDER BY score DESC` for `api/leads.py` + factor chips in the frontend table/detail.
5. Quiet-hours gate on the drip (sheet placeholder, sequence not yet started) + metric dashboard rows.

**Weeks 2–4 — pipeline v2**:
6. Staged pipeline (`pipeline.py`): `LeadExtraction` Pydantic schema + evidence contract + repair-once loop + confidence + `needs_human_review`; raw-transcript panel in the lead detail view.
7. `conversation_turn` + `slot_store` adoption; slot-summary prompt assembly replaces the flat `context` string (legacy shim kept).
8. Tiered routing: shared client pool, per-tier breakers, escalation triggers (T0→T1), OpenRouter `:nitro` fallback + key round-robin; `router.py` refactor to pure layer.
9. Evals: 50-case golden set + pytest gate + `baseline.json` + CI workflow on `ai_conversation.py|pipeline.py|prompts/**`; drift cron weekly. **Gate: pipeline v2 doesn't replace v1 prompt until the suite is green.**

**Weeks 5–8 — sequences & polish**:
10. Sequence engine: `sequence_run`/`sequence_event`, worker, stop-on-reply rule, assumptive-choice S3, not-ready pause/resume, funnel dashboard + per-step conversion.
11. Re-qualification for returning leads (slot carry-forward + reclassify) + recycled-number suppression.
12. Enrichment gating (score ≥ 45) + Apollo wiring (replace `lead_sourcing.py` mocks) behind the same gate.
13. T2 arbitration tier behind flag + retention/backfill report (score band distribution, per-step funnel after 30 days live data), then retune rubric once (twice-yearly cadence).

**Out of scope / deliberate no-go:** outbound promo blasts (no cold-outbound SMS — policy block at `start_outreach.py` stays); voice; RTB/paid traffic.

---

## Sources

- Speed-to-lead: [Improve Speed-to-Lead (Nextiva)](https://www.nextiva.com/blog/what-is-speed-to-lead.html), [5-Minute Rule (Pipelineon)](https://pipelineon.com/blog/speed-to-lead-5-minute-rule/), [Verified stats w/ folklore caveat (Expertise.ai)](https://www.expertise.ai/stats/speed-to-lead-statistics), [Speed-to-Lead crisis (FlowBots)](https://www.flowbots.ai/speed-to-lead-statistics/)
- SMS sequences/TCPA: [TCPA text/opt-out rules for home service (ScheduleBot)](https://www.getschedulebot.com/blogs/tcpa-text-opt-out-rules-home-service-follow-up), [Texting compliance for contractors (Cynthia Concierge)](https://cynthiaconcierge.com/blog/text-message-marketing-contractors/), [100-day nurture sequence (Lion Bear Media)](https://lionbearmedia.com/the-ultimate-100-day-lead-nurture-sequence-for-home-service-businesses/), [Speed-to-Contact Playbook](https://help.ispeedtolead.com/hc/en-us/articles/38656965631889-Speed-to-Contact-Playbook)
- LLM qualification/staging: [AI lead-qualification workflows (DEV)](https://dev.to/software_solutions_740799/building-ai-powered-lead-qualification-workflows-2533), [Lead qualification agent (RoboRhythms)](https://www.roborhythms.com/build-lead-qualification-agent-slack/), [state-machine agentic design](https://devblogs.sh/posts/how-to-build-deterministic-agentic-ai-with-state-machines-in-n8n)
- Evals: [promptfoo repo](https://github.com/gubanovpa/promptfoo), [eval methodology / extraction F1 baseline](https://raw.githubusercontent.com/ChunkyTortoise/docextract/refs/heads/main/docs/eval-methodology.md), [LLM testing across providers (TheRouter)](https://therouter.ai/blog/llm-api-testing-evaluation-cross-provider-guide/), [LLM evaluation builder path (OSS AI Hub)](https://ossaihub.com/learn/builder/i-06-llm-evaluation/)
- Injection defense: [guardrails handbook (spotlighting/delimiting)](https://github.com/handbook-academy/engineering-handbook/blob/main/content/hld/part-9-ai-ml-system-design/08-llm-safety-guardrails.md), [Guardrails against prompt injection (Render)](https://render.com/articles/what-s-the-best-way-to-implement-guardrails-against-prompt-injection.md), [Prompt-injection playbook (Binaryverse/CaMeL)](https://binaryverseai.com/prompt-injection-prevention-camel/)
- Routing: [model-router cascade design (koi)](https://github.com/windoliver/koi/blob/e79099f8fac7ced1a1a1ef6ada465133fae641b53/docs/L2/model-router.md), [OpenRouter model routing](https://openrouter.ai/blog/insights/model-routing/), [cheapest-first failover (ai-lcr)](https://socket.dev/npm/package/ai-lcr/overview/0.5.4)
