# T2B (roofing-lead-bot) — MASTER PLAN

**Repo:** `github.com/ronisaguey-ux/T2B` · **Branch:** `audit/2026-09-14-swarm`
**Audit:** 10 parallel agents, 2026-09-14 · **Evidence:** `roofing-lead-bot/research/*.json`
**Scope note:** T2B is an independent project. Nothing here relates to helpotron.

---

## VERDICT

**T2B is two products in one repo and is not currently running.** The honest
summary from the strategy track: it cannot be stated in three sentences, and
that is the finding. It contains (a) an inbound SMS conversation bot and (b) an
outbound lead-marketplace, with **no code joining them** — the pipeline stages
are standalone modules with no production caller, and the one live path (inbound
SMS) never creates a lead row, so a real prospect who texts in is **invisible to
the contractor**.

It also ships a financial and legal exposure: a database backup containing
password hashes and phone numbers is committed to git, the Stripe retry could
open a duplicate checkout, and the outreach does not carry STOP/identity copy.

Nothing has been merged. Everything below is on `audit/2026-09-14-swarm`.

---

## SEVERITY MAP

| Track | Sev | Findings | Headline |
|---|---|---|---|
| B1 economics | blocker | 13 | Trial + Starter priced **below the fixed cost of a tenant**; no spend cap |
| B2 pipeline | blocker | 14 | **No orchestrator**; inbound never creates a lead |
| B3 ai-llm | blocker | 11 | **Every inbound message dead-ends** at the classifier |
| B4 security | blocker | 9 | PII + password hashes committed; TCPA gaps |
| B5 design-ux | blocker | 14 | Dashboard shows **fake leads** and reads 7 fields the API never returns |
| B6 reliability | blocker | 18 | **Not deployed**, alert cron cannot run, no alarm path |
| B7 tests | major | 6 | 31% of functions never executed; order-dependent |
| B8 data-quality | blocker | 11 | **Lead data is fabricated end to end** (vendored stubs) |
| B9 strategy | blocker | 7 | No positioning; the wedge (booking) is not implemented |
| B10 config-deploy | blocker | 10 | Cold start dies on command 1; no lockfile |

**113 findings, 107 fixes.**

---

## IMPLEMENTED ON THIS BRANCH

Each is an individual commit, verified before the next.

| Commit | What | Why it mattered |
|---|---|---|
| `6f84442` | **Untrack `user_state.db.bak-20260904` + fix `.gitignore`** | 23 contractor accounts with `email` + `password_hash` + `phone`, 11 opt-out numbers, 3 leads with `phone_e164`. Shipped because `.gitignore` had `*.db` and the file is `*.db.bak-*` — the suffix defeats the pattern |
| `106ffeb` | **Stripe idempotency key minted outside the retry** + `monitor.timed` re-raises | The key contained `uuid4()` and was generated *inside* the retried function, so a retry made a fresh key — Stripe could not dedupe, and a create() that succeeded server-side but timed out would open a **second checkout**. `monitor.timed` also caught everything and returned `None`, so the retry decorator **never fired at all** |
| `67a2ccd` | **ai_filter off-policy model + missing `max_tokens`** | The highest-volume call in the pipeline ran on `openai/gpt-4o-mini` — off the deepseek-flash-only rule and a second vendor on the bill. No `max_tokens` meant the provider default was the model maximum |
| `ab2444e` | **`_is_transient_http_error` defined** | Called at `lead_enrichment.py:195` but defined nowhere → `NameError` on any Findymail HTTP error, turning a recoverable 429/503 into a crashed enrichment |

**Verification:** stubbed-Stripe retry test (2 attempts, identical key);
transient classifier (429/503/500 transient, 404/401/400 fatal);
`tests/test_stripe_webhook.py` + `test_pricing_model.py` 22 passed;
`test_lead_enrichment.py` + `test_oss_enrichment_and_dedupe.py` 14 passed.

---

## ⚠️ IMMEDIATE — OWNER DECISIONS REQUIRED

1. **Rotate every password.** The hashes were public in the repo since `d773a3d`.
   Untracking does not remove them from history.
2. **Purge the file from git history.** Needs `git filter-repo`/BFG across all
   refs and a force-push. Not done here — it rewrites shared history.
3. **The Stripe webhook grants credits without checking `payment_status`**
   (`app.py:488-517`) or that the amount matches the plan price (B1-F7). Real
   money. Not fixed — needs a decision on the reconciliation rule.

---

## WORKSTREAM RANKING (what to do, in order)

### W1 — Make it run, and tell someone when it doesn't  *(B6, B10)*
Nothing else matters until the thing is up and an operator finds out when it
isn't. Port 5000 is held by another application; the alert cron redirects into a
non-existent directory; `/health` returns a constant 200 that checks nothing.
**Definition of done:** a stranger follows the README to a green `/health`, and
a forced failure produces a Telegram alert.

### W2 — Join the pipeline  *(B2)*
An orchestrator that drives sourced -> enriched -> filtered -> contacted ->
booked, with a dead-letter and a rejection reason. **This is the product's whole
value and it does not exist.** B2-F1 through F14 are symptoms of the one gap.

### W3 — Make a prospect visible  *(B2-F2)*
Inbound conversations must create/update a lead row. Today the contractor cannot
see the person who texted them.

### W4 — Money and legal correctness  *(B1, B4)*
Spend caps (the guard is dead code), monthly quota enforcement, dispute-refund
cap, Stripe webhook reconciliation, TCPA STOP/identity/DNC. The pricing is also
~100x below the market value of the asset it sells (B1-F5, B9-F5) — a strategy
decision, not a patch.

### W5 — Stop lying to the operator  *(B5)*
The dashboard shows six fake leads when the API is unreachable, fabricates
healthy metrics when data is missing, has inert primary actions, and its login
accepts any six digits. **A dashboard that invents data is worse than none.**

### W6 — Real data or none  *(B8)*
Four vendored stub packages (`dns/`, `email_validator/`…) shadow the real
libraries, so validation is theatre. Phone parsing mangles formatted numbers;
the TCPA timezone table is wrong for 142 of 438 area codes including Hawaii.

### W7 — Decide what it is  *(B9)*
Two products, two buyers. The differentiator — booking the inspection — is
implemented nowhere. **This is a decision, not a patch, and it gates W2-W6.**

---

## NOT IMPLEMENTED (honest list)

The four commits above are the fixes that were both unambiguously correct and
safely mechanical. The remaining ~109 findings are documented in
`roofing-lead-bot/research/*.json` with file:line and a verification step each.
They were deliberately **not** applied in an overnight unattended pass because
most change behaviour the owner has not yet decided on — pricing, product scope,
compliance posture, and whether to enforce the quota that is merely advertised.

**Highest-value next three, ready to apply:** B1-F1 (wire the dead budget guard),
B1-F7 (webhook payment_status check), B2-F3 (AI filter dead-letter instead of
silently dropping a lead).
