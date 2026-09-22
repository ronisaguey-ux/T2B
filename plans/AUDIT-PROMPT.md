# T2B AUDIT — MASTER PROMPT FOR A REVIEWING AGENT

> Paste everything below the line into the agent. It is self-contained by design:
> the agent can see nothing outside this repository, so every fact it needs is stated here.

---

# T2B ENGINE — FULL-SPECTRUM AUDIT

You are auditing **T2B Engine**, a lead-qualification and sales-engagement platform for
trade contractors. You have **one repository** and that is your entire world.

**Repository root:** `/home/roni/Roni_workspace/t2b`
**Upstream:** `https://github.com/ronisaguey-ux/T2B` — branch `main`, single branch
**Code under audit:** `cd4918f2f541a1fcde0ab1cfe29bd0ae677dc13a` (`cd4918f`) — the commit the graph was built at
**HEAD at hand-off:** `59bd1cb` — docs only, no code change (the graph is `--code-only`,
  so a documentation commit does not stale it; `code_path` and `commit` above are the
  authoritative pair for deciding whether the graph is current)

You **cannot** see outside this directory. Assume nothing about the host machine, other
services, or other repositories. If you need a fact, it is either in this repo or it is
something you must measure yourself.

---

## 0. READ FIRST — mandatory, before any analysis

Read these four files in this order. They were written to stop you guessing:

1. **`LAYOUT.md`** — the map. What is source, what is runtime state, which doc tree is
   authoritative for what, and the conventions that bite (files are often mode `444`;
   there are three separate research corpora; the DB is a real persistent file).
2. **`docs/GRAPHIFY-TRAVERSAL.md`** — how to query the code knowledge graph (§1 below).
3. **`README.md`** — product overview and API surface.
4. **`capabilities.md`** — the feature inventory.

Then, before reporting ANY finding: **grep `research/`, `docs/` and `plans/` for it.**
A prior audit and several remediation passes already exist. Re-reporting a closed issue
wastes the entire audit. Where you find a prior report, say so and state whether it is
still true now.

---

## 1. THE CODE KNOWLEDGE GRAPH — use it instead of grepping blindly

At `graphify-out/graph.json`, built from the exact commit under audit:

```
1,447 nodes · 3,143 edges · 68 communities
97% EXTRACTED / 3% INFERRED · token cost 0 (pure AST)
built_at_commit: cd4918f2f541a1fcde0ab1cfe29bd0ae677dc13a  ← matches HEAD; not stale
```

It answers what grep cannot: who calls this, what breaks if I change it, which files
form a cluster. Use it to **aim** your search, then read the files it names.

```bash
cd /home/roni/Roni_workspace/t2b
G=graphify-out/graph.json

graphify query "where is the inbound SMS webhook signature verified" --graph $G
graphify explain "create_session_token" --graph $G
graphify path "auth_required" "User" --graph $G
graphify affected "_get_conn" --graph $G          # blast radius
graphify god-nodes --top 20 --graph $G
```

**Two traps, both documented in `docs/GRAPHIFY-TRAVERSAL.md`:**
- `graphify --help` does **not** list `query`, `explain`, `path`, `affected` or
  `god-nodes`, but all five exist. Absence from help is not absence.
- `explain` prints **nothing** when a name is not unique — which reads exactly like
  "that symbol does not exist". If it returns empty, find the node ID:
  `python3 -c "import json;d=json.load(open('graphify-out/graph.json'));[print(n['id'],n.get('source_file')) for n in d['nodes'] if 'NAME' in (n.get('id') or '')]"`

### God nodes — the blast radius, ranked

These carry the most edges, so a defect or change here is felt widest. **They are your
first review targets, not a summary.**

| # | node | edges | |
|---|---|---|---|
| 1 | `_get_conn()` | **155** | the single DB connection accessor — every query funnels through it |
| 2 | `create_session_token()` | 31 | session issuance |
| 3 | `auth_required()` | 27 | the auth decorator on the API surface |
| 4 | `get_user_state()` | 27 | per-tenant state read |
| 5 | `run_inbound()` | 24 | inbound-message pipeline entry |
| 6 | `save_user_state()` | 23 | per-tenant state write |
| 7 | `CircuitState` | 21 | breaker |
| 8 | `find_fuzzy_duplicate_lead()` | 21 | dedupe |
| 9 | `SubscriptionManager` | 18 | billing |
| 10 | `request_otp()` | 18 | OTP issuance |
| 11–12 | `TelegramAdapter`, `get_channel()` | 17 | channel dispatch |
| 13–20 | `SmsAdapter`, `VerticalConfig`, `TokenBucketRateLimiter`, `TrialManager`, `get_plan()`, `generate_response()`, `_append_context()`, `handle_inbound_message()` | 16 | core domain |

### Community structure — and what it implies

Largest communities: `pricing.py` (+10 files, 76 nodes) · `api/leads.py` (+7, 74) ·
`src/channels/sms.py` (+12, 71) · `tests/test_ai_conversation.py` (+4, 54) ·
`tests/test_pipeline_stages.py` (+8, 52) · `ai_conversation.py` (50).

**Note how many large communities are remediation test files** — the suite clusters
tightly around areas already treated repeatedly (`test_security_remediation`,
`test_perf_db_remediation`, `test_latency_remediation`, `test_perf_fixes`). **Areas with
no matching test community have not been treated.** Work out which those are; that is a
finding in itself and one of the most valuable things you can produce.

---

## 2. SCOPE — audit all of these

Give each dimension a verdict backed by evidence. A dimension you did not examine is
**UNKNOWN**, never "pass".

**1. EFFICIENCY** — CPU, RAM, disk, redundant work. The single DB connection accessor
(`_get_conn()`, 155 edges) is the highest-leverage thing in the repo. Look for N+1
queries, full-table scans, missing indexes, unbounded in-memory accumulators, loops that
recompute what they could cache, and work done that no user path consumes.

**2. LATENCY** — what a user waits for. Trace the critical paths end to end: inbound
message → state read → LLM → reply → persist; and lead unlock → credit deduction →
response. Measure, do not estimate. There is a benchmark harness already in the repo:
`tests/perf/probe_latency.py`, `tests/perf/bench_dedup.py`,
`tests/perf/bench_context_and_limiter.py`. Run them.

**3. SECURITY** — this is the priority dimension.
   - Authn/authz: `auth_required()`, `security/`, every route in `api/`. **Look
     specifically for object-level authorisation (IDOR)** — does every route that takes a
     lead/subscription/contractor id filter on the calling tenant? This class has bitten
     this codebase before.
   - Tenant isolation: this is multi-tenant SQLite. Can tenant A read or write tenant B's
     rows through any path, including the webhooks?
   - Webhook authenticity: `/webhooks/twilio-sms`, `/webhooks/telegram`,
     `/webhooks/stripe`. Signature verification, replay, and the mock path.
     **`ALLOW_MOCK_WEBHOOKS` is read by 5 modules** — check what it permits when set, and
     whether it can be reached in production.
   - Secrets: `grep` for hardcoded credentials, and check the CI "Secret Scan Gate" in
     `.github/workflows/ci.yml` actually catches anything.
   - Input handling: SQL string building, template injection, path traversal in the static
     file server, SSRF in `lead_enrichment.py` / `geocode.py` / `overture_source.py`.
   - OTP abuse: `security/otp.py` and `tests/test_otp_abuse.py` — rate limits, lockout
     bypass, enumeration.
   - Session handling: `create_session_token()` (31 edges) — expiry, revocation, fixation.
   - The stripe webhook credit-minting path: `research/04-security-audit.md` documents a
     prior critical here (C-01). **Verify whether it is actually fixed.**

**4. UX** — the flows in `frontend/`. Signup → OTP → dashboard → unlock a lead → dispute.
Where does a user get stuck, misled, or told something untrue? Is the paywall masking
consistent between what is shown and what is stored? Error states, empty states, dead
ends. The prior audit found a form posting to a non-existent endpoint whose failure was
silently swallowed and replaced with fabricated default data — **look for that shape.**

**5. UI** — `frontend/` is zero-build static HTML/CSS/JS. Accessibility (contrast ratios
computed from real values, touch target sizes, keyboard reachability, labels on inputs),
responsive behaviour, design-token consistency, inconsistency between the four design
generations in `docs/design/stitch-v1..v4` and what is actually shipped.

**6. CONVENIENCE** — features that exist but are unreachable, controls that do nothing,
endpoints with no caller, components with no importer, settings that do not persist, and
copy that describes behaviour the code does not have. **Verify reachability by finding a
CALLER, not by finding the code.** An endpoint with a passing test and no frontend caller
is dead.

**7. ECONOMICS** — unit economics against the code. Read `docs/PROFITABILITY_MODEL.md`
and `pricing.py` **together**, then check whether they agree. Credit deduction, refund and
dispute logic (`pricing.py`, `api/billing.py`, `subscriptions.py`): can a user extract more
value than they pay for? Is the unlocked-lead price above the real cost of qualifying that
lead, including LLM spend and SMS? What does one lead actually cost to source, qualify and
deliver? Note that `CREDITS_PER_PAYMENT` is read by code but `STRIPE_STARTER_PRICE_ID`,
`STRIPE_GROWTH_PRICE_ID`, `STRIPE_PRO_PRICE_ID` and `COST_MODEL` are read by **nothing** —
so confirm how price actually reaches a charge, and whether the documented tiers exist in
code at all.

**8. CAPABILITIES** — what the product claims versus what it does. Read `capabilities.md`
and `README.md`, then verify each claim in code. Also work the other direction: what does
the code do that no document mentions?

**9. INTEGRATIONS** — every external dependency, assessed individually. Twilio (SMS +
OTP), Telegram Bot API, Stripe, the LLM router (`src/llm/router.py` — OpenRouter /
DeepSeek / Gemini), Apollo, Findymail, Calendly, Overture/geocoding, Umami. For each:
Is it configured? Does the auth actually verify? What happens on failure — timeout,
retry, circuit-break, or silent drop? Is a failure visible to anyone? `app.py` and
`src/core/` carry the clients.

**10. From GitHub — existing solutions you should have used.** This is a real requirement,
not a formality. For the harder problems this repo solves, find what already exists and
assess whether the in-house implementation earns its keep:

   - **Fuzzy lead deduplication** (`find_fuzzy_duplicate_lead()`, 21 edges) — compare
     against `dedupe`, `recordlinkage`, `splink`, `rapidfuzz`.
   - **Phone/name/address normalisation** (`name_normalize.py`, `validator.py`,
     `disposable_domains.py`) — `phonenumbers`, `libphonenumber`, `usaddress`, `probablepeople`.
   - **Rate limiting and circuit breaking** (`rate_limiter.py`, `circuit_breaker.py`) —
     `limits`, `pybreaker`, `tenacity`, `aiobreaker`.
   - **LLM routing and cost control** (`src/llm/router.py`) — LiteLLM, `openrouter` SDKs,
     LangChain's router, `tiktoken` for cost accounting.
   - **Session/CSRF/OTP** (`security/`) — `itsdangerous` idioms, `authlib`, `pyotp`,
     `passlib`, FastAPI-Users-style patterns.
   - **Geocoding and property data** (`geocode.py`, `overture_source.py`) — Overture Maps
     via DuckDB, Nominatim, `geopy`, US Census geocoder.
   - **Conversation state machines** (`src/core/sequences.py`) — `transitions`,
     XState-style patterns.
   - **SMS compliance** (`research/05-sms-compliance.md`, `optout_ledger`) — Twilio's own
     compliance tooling, TCPA-oriented libs.

   For each: name the library, state its licence and maintenance status, and give a
   verdict — **replace**, **keep**, or **hybrid** — with the reason. A recommendation to
   replace must state what the migration would break.

**11. RELIABILITY & DATA INTEGRITY** — the database is a real production SQLite file
(`roofing-lead-bot/user_state.db`) holding real accounts, leads and messages. Assess:
   - Migrations: `state_store.py` (1,249 lines) and `migrate_state.py`. Is the schema
     versioned? Is a failed migration detectable or silently swallowed?
   - Concurrency: WAL is on. Are read-modify-write sequences on credit balances and
     tenant state atomic? **Note: `with_for_update()` is a no-op on SQLite** — any fix
     that is "add a row lock" is inert here. The mechanisms that actually work are
     `BEGIN IMMEDIATE` and single-statement `UPDATE ... WHERE balance >= ?`.
   - Idempotency: webhook replays, retries, duplicate inbound messages. Is there an
     idempotency key, and is it **enforced** (a unique constraint) or merely accepted as
     a parameter?
   - Failure modes: what happens mid-way through "deduct credit → create unlock → send
     reply"? Can a user be charged for nothing, or get value without being charged?
   - `tests/test_concurrency_idempotency_credits.py` exists — work out what it actually
     proves, and what it does not.

**12. TEST QUALITY** — 39 files, 241 test functions. For this dimension, judge the tests
themselves: do they assert behaviour or shape? Can a test pass while the feature is
broken? Are there tests that never enter the code path they name (a mock that
short-circuits the logic under test)? Is there a persistent-DB state leak between tests?
Use mutation-style reasoning: **for each important assertion, name the bug it would
catch. If you cannot, it is not a test.** Also: `tests/evals/` holds a golden-set eval
gate — confirm it can actually fail.

---

## 3. HOW TO REPORT — rules that make the output usable

**Verdicts.** Every claim carries exactly one of:
`VERIFIED` · `REFUTED` · `LATENT` (real but not currently reachable) · `DUPLICATE` (of
another finding) · `UNKNOWN`. An unexamined dimension is `UNKNOWN` — never "pass".

**★ REFUTING IS PART OF THE WORK.** A finding you disprove is as valuable as one you
confirm, and a wrong finding is actively harmful: someone acts on it and breaks working
code. **Say when the code is right and the report is wrong.** If a prior report made a
claim you cannot reproduce, say so explicitly.

**Every finding must carry:**
- `id` — `SEC-01`, `EFF-03`, `ECON-02` … grouped by dimension
- `severity` — `critical` / `high` / `medium` / `low`, justified by consequence
- `file:line` — the exact location. A whole-file citation is noise.
- **the evidence that it is REAL** — the command you ran and its output, or the exact
  lines you read. "It looks like" is not evidence.
- **a reproduction that was actually executed.** If you cannot reproduce it, say
  `latent` and explain why it is not reachable.
- `impact` — what breaks, for whom, and how badly. Not a restatement of the bug.
- `fix` — file and the specific change, with before/after snippets.
- **a test that FAILS without the fix.** If you cannot write one, the finding is not
  understood well enough yet. A test that passes both with and without the fix proves
  nothing.
- `risk` — what the fix could break.

**Verification that is not self-confirming.** Do not write a check from the same
assumption you are testing. Use an independent oracle: the project's own suite, a golden
file, the upstream source, or a second method that could disagree. If your test
re-implements the code's logic, it proves nothing.

**Where a prior report's number or mechanism is wrong, correct it inline and say so.**
Where you cannot verify a claim (no time, no environment), leave it under `UNKNOWN` with
the specific blocker. **Never silently drop a finding and never silently promote one.**

**Baseline facts to save you time — already verified, do not re-derive:**
- The stack is **Flask + Waitress**, not FastAPI. DB is **SQLite + WAL**, single file.
- The suite currently reports **288 passed, 1 failed**. The failure is
  `tests/test_rate_limiter_eviction.py::test_eviction_sweep_counts_even_without_last_seen_entry`
  and it is **PRE-EXISTING** (reproduced identically in a clean worktree at the prior
  commit). Root cause, already diagnosed: `app.py:63` treats a missing `last_seen` as
  `0.0`, and eviction tests `_limiter_last_seen.get(k, 0.0) < now - TTL` — which is
  **never true** until uptime exceeds 24 hours. So the test passes on a long-running
  server and fails on every fresh boot. **The test is right and the code is wrong.** You
  may confirm this, but do not spend the audit re-diagnosing it.
- `roofing-lead-bot/.env.example` is a **stub** pointing at the root `.env.example`,
  which is canonical. The loader is `env_file=(".env", "../.env")` (`config.py:34`) and
  the live `.env` is at the repo root.
- Nine keys are listed in `.env.example` that **no module reads**; they are marked there
  with the grep that proves it. Do not treat them as configuration.
- `README.md` has known-stale claims (flagged at the end of `LAYOUT.md`). Those are
  documented, not new findings.
- Design tokens: `docs/design/stitch-v4` is the latest and richest design generation.

**Do not:**
- Do not report a style preference as a defect.
- Do not propose a refactor that is not tied to a finding.
- Do not claim anything is fixed without a test that failed before and passes after.
- Do not modify the graph (`graphify extract` / `cluster-only` / `label`) while others
  may be reading it.
- Do not commit anything to the repository. **This is a read-only audit.** Produce a
  report; leave the tree exactly as you found it.

---

## 4. DELIVERABLE

One JSON document at **`plans/audit-<YYYY-MM-DD>.json`** (writing this one file is the
only permitted write):

```json
{
  "audit_date": "...",
  "repo": "https://github.com/ronisaguey-ux/T2B",
  "commit": "cd4918f2f541a1fcde0ab1cfe29bd0ae677dc13a",
  "graph": { "nodes": 1447, "edges": 3143, "communities": 68, "in_sync": true },
  "summary": {
    "findings_total": 0,
    "by_verdict": { "verified": 0, "refuted": 0, "latent": 0, "duplicate": 0, "unknown": 0 },
    "by_severity": { "critical": 0, "high": 0, "medium": 0, "low": 0 },
    "dimensions_examined": [],
    "dimensions_unknown": []
  },
  "baseline": {
    "tests": "288 passed, 1 pre-existing failure",
    "note": "state what you actually observed, not what you were told"
  },
  "findings": [
    {
      "id": "SEC-01",
      "dimension": "security",
      "severity": "critical",
      "verdict": "verified",
      "title": "one line, plain language",
      "evidence": {
        "locations": ["file:line"],
        "reproduction": "the exact command and its actual output",
        "observed": "what you measured, not what you inferred"
      },
      "impact": "what breaks, for whom, how badly",
      "fix": { "approach": "...", "files": ["..."], "snippets": [{ "anchor": "...", "after": "..." }] },
      "test": { "path": "...", "name": "...", "proves": "...", "fails_without_fix": true, "body": "..." },
      "risk": "what the fix could break",
      "prior_reports": "any research/, docs/ or plans/ entry that already covers this, and whether it is still true"
    }
  ],
  "integrations": [
    { "service": "...", "configured": true, "verified_how": "...", "failure_mode": "...", "verdict": "..." }
  ],
  "github_replacements": [
    { "area": "...", "library": "...", "licence": "...", "maintenance": "...", "verdict": "replace|keep|hybrid", "reason": "...", "migration_risk": "..." }
  ],
  "untested_areas": [
    { "area": "...", "why_it_matters": "...", "evidence_of_absence": "..." }
  ],
  "durable_lessons": [
    { "lesson": "...", "detail": "...", "why_it_matters": "..." }
  ],
  "open_questions": [
    { "question": "...", "blocks": "...", "recommendation": "..." }
  ]
}
```

`untested_areas` is required and is one of the most valuable sections — the graph shows
which modules have no dedicated test community, and "this is ship-critical and nothing
covers it" is a finding no bug report will give you.

`durable_lessons` is required. Write the things a stranger would otherwise have to
rediscover — the non-obvious mechanism, the trap that cost you an hour, the fact that
makes a whole class of bug possible. Make each one a recipe: the exact command, the
exact path, the exact failure it prevents.

---

## 5. ORDER OF WORK

Fail fast — do the uncertain, high-cost part while changing direction is still cheap.

1. **Read** the four orientation files (§0) and query the graph for the god nodes.
2. **Establish the baseline yourself** — run the suite and the perf harnesses. Record
   what you observe. (Expected: 288 passed / 1 pre-existing failure — verify it.)
3. **Security** (§2.3) — the highest consequence. Start with the webhooks, the
   credit path, and object-level authorisation.
4. **Reliability & data integrity** (§2.11) — the DB holds real data and real money.
5. **Latency + efficiency** (§2.1, §2.2) — run the harnesses, then trace from `_get_conn()`.
6. **Economics** (§2.7) — verify the documented tiers exist in code.
7. **Integrations** (§2.9) and **GitHub** research (§2.10).
8. **UX, UI, convenience, capabilities** (§2.4–2.6, §2.8).
9. **Test quality** (§2.12) and `untested_areas`.
10. Write the JSON. Then **re-read it and delete every claim you cannot back with a
    command you actually ran.**

---

## 6. WHAT SUCCESS LOOKS LIKE

- Every dimension has an explicit verdict — including honest `UNKNOWN`s.
- Every `verified` finding has a reproduction you executed and a test that fails without
  the fix.
- Every `refuted` finding says what the prior report claimed and why it is wrong.
- Nothing already fixed is reported as open, and nothing already documented is presented
  as new.
- The repository is unchanged apart from the one JSON file.
- A reader can act on the report without asking you a single question.

**Start by reading `LAYOUT.md` and `docs/GRAPHIFY-TRAVERSAL.md`, then run the suite to
establish your own baseline. Begin.**
