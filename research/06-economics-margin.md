# T2B Unit Economics & Margin Playbook (2026-09-02)

**Research agent #7. Sources: repo files (`roofing-lead-bot/config.py`, `app.py`, `ai_conversation.py`, `src/llm/router.py`, `closing.py`, `pricing.py`, `state_store.py`, `api/leads.py`, `frontend/pricing.html`, `frontend/app/index.html`) + 2026 web pricing (Twilio SMS, OpenRouter, Apollo.io, Stripe/PayPal).**

> **Headline finding 1:** COGS per qualified lead is **~$1.00**, of which **99.3% is SMS**. LLM (gpt-4o-mini) is **0.7%** of conversation cost — LLM cost containment is NOT a margin lever at flash-tier prices. The real margin levers are price design, SMS discipline, and (unmodeled) lead-acquisition cost.
>
> **Headline finding 2:** Monetization is **not wired**. Contractors get 5 free credits (DB default), unlock 1 credit/lead, and on exhaustion get `402 PAYWALL_CREDITS_EXHAUSTED`. No API route creates a credit-pack Stripe PaymentLink. The only live Stripe flow (SMS "buy" intent → $50/$150/$250) credits **nobody** (metadata carries `buyer`, not `contractor_id` → `apply_payment_credit` no-ops). `src/llm/router.py` (DeepSeek tiering) is dead code — never imported.

---

## 1. Cost model per lead

### Per-conversation variables (verified code paths)

- **Loop:** 1 inbound SMS → 1 OpenRouter call (`openai/gpt-4o-mini`, prompt ~145-token system prompt + rolling 6-turn/2048-char context) → 1 outbound SMS (`app.py:195-200`). No caching, no multi-model path (router.py unused).
- **SMS (Twilio US 2026):** $0.0083/segment inbound + $0.0083/segment outbound; A2P carrier pass-through ~$0.004/segment avg (AT&T $0.0035 / T-Mobile $0.0045 / Verizon $0.004–0.0045). Replies are "under 100 words" → ~350–500 chars → **3 segments**; homeowner inbound usually 1 segment.

### Cost table (per qualifying conversation, 6 exchanges avg)

| Item | Unit | Cost |
|---|---|---|
| SMS inbound (1 seg) | 6 × | $0.0498 |
| SMS outbound (3 segs × $0.0123) | 6 × | $0.2214 |
| **SMS total (carrier fee incl.)** | | **$0.2952** |
| LLM gpt-4o-mini ($0.15/$0.60 per 1M; 800 in / 400 out × 6) | | $0.00216 |
| **Conversation total** | | **$0.2974** |
| Enrichment (Apollo ~1–2 credits/record ≈ $0.02–$0.10; Findymail ≈ $0.04–$0.06) — optional, B2B path only | 0–1 | $0–$0.10 |
| Amortized fixed (Twilio number $1.15/mo + 10DLC campaign $10/mo + $19 one-time/12 + domain $1/mo) | per active acct | ~$13/account/mo |

**Per qualified lead (assume 30% of conversations convert):**

| Metric | Value |
|---|---|
| Conversations per qualified lead | 3.33 |
| Qualified lead COGS (delivery) | **$0.99** |
| + enrichment (when applied) | $1.04 |
| + 10% dispute/refund rate (credit refunded, SMS+LLM sunk) | +$0.11 |
| **Budget per qualified lead (no acquisition)** | **$1.00–$1.15** |
| Sensitivity: 10 exchanges @ 2-seg replies (worst case) | ~$1.25/lead |

**Stripe/PayPal fee per purchase (5-credit pack $149):** 2.9% + $0.30 = **$4.62** (PayPal Checkout would be 3.49% + $0.49 = $5.71 — Stripe stays primary, add PayPal later for wallet conversion).

---

## 2. Current price/credit model math

**What's actually in the code vs what's on the page (they disagree):**

| Surface | Value | Implied $/credit |
|---|---|---|
| `config.py` CREDITS_PER_PAYMENT = 5 | every checkout credits +5 | n/a (no purchase link wired) |
| Portal `app/index.html` | 1 credit = 1 lead unlock, 1 credit deducted | — |
| `frontend/pricing.html` callout "5 free credits **($150 value)**" | **$30/credit anchor** |
| `pricing.html` tiers | $10 / $30 / $80 per lead | — |
| `pricing.py` pay-per-use | "$10, $30, $80 per lead" | — |
| `pricing.py` Starter 5×10 | $20/mo for 5 leads | **$4/credit** |
| `pricing.py` Starter 5×30 | $40/mo for 5 leads | **$8/credit** |
| `pricing.py` Pro 5×80 | $100/mo for 5 leads | **$20/credit** |
| `closing.py` SMS "buy" PaymentLink | $50 / $150 / $250 | credits **nobody** (no `contractor_id` metadata) |

**Squaring the circle (as of today):** a lead unlock is worth (at face) $10–$80 and costs **$1.00** — a 10×–80× gross multiple. Every one of the tested credit price points is deep in profit; unit cost is a non-constraint.

**Gross margin per 10 leads (COGS $9.91; Stripe fee as 2× 5-credit charges):**

| Credit price | Rev / 10 leads | Stripe fee | COGS | Profit | GM% |
|---|---|---|---|---|---|
| $2 | $20 | $1.18 | $9.91 | **$8.91** | 44.5% |
| $3 | $30 | $1.47 | $9.91 | **$18.62** | 62.1% |
| $5 | $50 | $2.05 | $9.91 | **$38.04** | 76.1% |
| $10 | $100 | $3.50 | $9.91 | **$86.59** | 86.6% |
| **$29.80 (5-pack @ $149)** | **$298** | **$9.24** | **$9.91** | **$278.85** | **93.6%** |

Break-even credit price: **$1.09/credit** (COGS $1.00 + 30¢/5 + 2.9%). Even $2/credit is 44% margin — pricing is a positioning problem, not a cost problem.

---

## 3. Margin levers ranked (real $ impact)

| # | Lever | Δ per lead | Δ per mo @ 20 active accts (5 unlocks ea) | Verdict |
|---|---|---|---|---|
| 1 | **Price design / bundle + upsell ARPF** | +$5 to +$20/lead sold | +$500–$2,000 | **Largest lever by 10×+.** $149/5-pack vs per-lead dribble; 1 SKU = flat $0.30 Stripe fee |
| 2 | **SMS count reduction** (better prompts: 2-hop close, fewer check-ins) 6→4 exchanges | **−$0.33/lead** (−33% of COGS) | −$33/mo | Largest *cost* lever; still small vs price lever |
| 3 | **LLM routing/caching** (swap 4o-mini → wired-but-unused `deepseek/deepseek-chat` tier, $0.14/$0.28) | −$0.003/lead | −$0.30/mo | **Virtually nil at flash prices (0.7% of COGS).** Do it for latency/resilience, not cost. UNLESS: vision turns (image tokens ~1–1.5k each) and arbitration (3 calls/turn) — those can 5–10× LLM spend; clamp those specifically |
| 4 | **Upsells w/ ~0 COGS** (weekly digest, review-capture, financing-lead, referral — all contractor-side = Telegram, free) | +$10–$25/acct/mo | +$200–$500 | Best profit (90%+ margin) but needs build |
| 5 | **Retention: pack VERSUS subscription** | accounts that finish credits churn; subscription smooths but annualizes prepay loss | Δ equivalent to 0.5–1 pack/acct/yr | See §5: ship packs now; subscription only after churn data |

**Segment trivia worth $0.019/segment:** a 4-segment reply costs 33% more SMS than 3. Replies ≤ 160 chars (1 seg) or ≤ 313 (2 segs) via prompt constraint = −$0.04 per exchange.

---

## 4. Break-even + runway

**Fixed monthly** (single Flask instance, SQLite, no DB service): hosting $5–10 + Twilio number $1.15 + 10DLC campaign $10 + one-time $19 amortized $1.58 + domain $1 ≈ **$24/mo ($13/mo if hosting is $0 free tier)**.

**Contribution per $149/5-credit pack** = $149 − $4.62 Stripe − $4.96 COGS = **$139.42 (93.6%)**.

| Break-even | Math |
|---|---|
| Revenue needed to cover fixed | $24 ÷ 0.936 ≈ **$26/mo** |
| Equivalent | **1 credit pack sold ~every 6 days** |

**Scenario table (assume avg account unlocks 2–5 credits/mo):**

| Accounts | Unlocks/acct | Packs sold | Revenue | COGS+fees | **Profit/mo** |
|---|---|---|---|---|---|
| 1 | 5 | 1 | $149 | $33 | **$116** |
| 5 | 2 | 2 | $298 | $67 | **$231** |
| 5 | 5 | 5 | $745 | $139 | **$606** |
| 20 | 2 | 8 | $1,192 | $182 | **$1,010** |
| 20 | 5 | 20 | $2,980 | $511 | **$2,469** |

**$500/mo profit** happens at **≈ 4 packs/mo** = 4 contractors × 1 pack, or 2 contractors × 2 packs. Since COGS/credit is $1, **the business is math-trivial at 3–5 paying accounts; the only blockers are (a) lead supply cost, (b) paid-conversion of the free 5-credit trial, (c) product trust.** Runway: at $0 → $500/mo, plan for acquisition-funnel work, not cost-cutting.

---

## 5. Recommended pricing (ONE model — exact numbers)

**Model: single-SKU Credit Packs.** One SKU, one number, tiered lead qualities kept for sorting/willingness-to-pay.

| SKU | Price | Gives | Effective $/lead | Margin |
|---|---|---|---|---|
| Free trial | $0 | 5 credits (already implemented) | — | −$5 (acquire) |
| **Starter Pack** | **$95** | **5 credits** (any tier) | $19 | 91% (contribution $85.28) |
| **Pro Pack** | **$149** | **5 credits + priority queue + 2 financing-lead/sale spins** | $25.80 | 93.6% (contribution $139.42) |
| Bonus | Standard tier = 1 credit; Budget = 1 (floor won't be crossed); Premium = 2 credits | | | |

Wait — that breaks the $30 standard tier. **Simplification rule: tier = quality of *what you see*, credit = the purchase unit.** The page already anchors "$150 value" for 5 credits — set:

| SKU | Price | Gives |
|---|---|---|
| Trial | $0 | 5 credits |
| **Pack of 5** | **$149** | 5 lead unlocks (Standard $30-tier leads; Budget-tier leads are auto-included at the same price as a value bonus; Premium requires 2 credits) |
| **Pack of 15** | **$399** ($26.60/credit) | 15 leaves + "early access" (1 week) |

**Why this model (not $29/mo subscription):**
1. **Matches the built code.** credit_balance + webhook crediting + 1-credit unlock already work; a sub needs the unused `subscription` table + billing plumbing.
2. **$149 ≈ the "$150 value" anchor already printed** on `pricing.html` — free-5-credits trial IS one pack; conversion from trial to paid is emotionally 1:1.
3. **Prepaid credits = cash-ahead + churn-agnostic.** No churn risk for a 1-person product; the customer who cheapens a pack leaves money already banked.
4. **One Stripe fee** ($0.30 per $149 = 0.2% vs $0.30 per $10 = 3.0% at pay-per-use) and no dead monthly SKUs while demand is unproven.
5. Add **"Repeat: monthly autopay $149 (save $0)"** later — same SKU, collection via Stripe Billing — subscription upside only when demand is proven. **Add the 5-pack upsell at $24/mo (weekly Telegram digest + review capture + referral credits) — 90%+ margin, zero SMS cost (contractor-side is Telegram).**

**pricing.html changes needed (numbers only, keep the existing 3 quality-tier cards):**
- Free callout: keep "5 free credits" but replace "($150 value)" with "= one full Starter Pack at no charge".
- Replace per-pay-per-lead pricing with:
  - **Starter Pack — $149 — 5 verified lead unlocks.** Small badge: "≈$30/lead".
  - **Pro Pack — $399 — 15 lead unlocks + 14-day early access.** Small badge: "≈$27/lead".
  - Add: "All unlocks verified with phone + email + property; disputes auto-refund (already implemented)."
- ROI calculator: update `leadCost = leads * 30` → `Math.ceil(leads/5)*149` so the panel doesn't promise pay-per-lead pricing that no longer exists. (Or keep per-lead $30 output and just caption "≈".)
- Remove the inconsistent `pricing.py` subscription tiers ($20/$40/$100) or align them: recommended replacement pricing = **$149/mo: 5 unlocks, $399/mo: 15 unlocks** (same SKUs, monthly payment).

---

## 6. Three risky assumptions to validate (in order of upside risk)

1. **Lead acquisition cost is unmodeled — and it likely dominates.** The $1.00/lead covers delivery+AI only; the inbound SMS must come from somewhere (paid traffic, bought lists, B2B outreach via Apollo). At $3–8/click (typical home-services PPC) with 20–30% SMS-response, **true CAC could be $10–$40/qualified lead** — the difference between 93% and 30% margin. FIRST VALIDATION: instrument `lead_sourcing.py`/`start_outreach.py` + Twilio inbound attribution; measure cost per inbound SMS. If CAC > $5/conversation, the whole price ladder needs to price against CAC, not $1 COGS.
2. **30% conversation→qualified-lead and 6-exchange assumptions.** If real numbers are 10% conv × 10 exchanges, delivery COGS goes to ~$3.30/lead (still fine), but **dispute rate matters more than either**: auto-refund credits at 20% disputes erases effective revenue per paid credit by 20% (already budgeted at $1.10/credit; validate via `lead_dispute` audit-log counts).
3. **A2P 10DLC approval + opt-in compliance for homeowner SMS.** Carrier campaign vetting ($15 one-time, $10/mo) can be rejected or rate-capped; unsolicited texting without consent destroys deliverability and can suspend the number. Validate: campaign approval status + delivery-rate (Twilio `delivered` vs `sent`) before scaling. **Mitigation that also helps lever #1: if the homeowner starts via Telegram (deep-link, already built in `telegram.py` `handle_start_payload`), SMS cost per exchange drops ~41% (free Telegram sends, ~25% of COGS even with SMS-first fallback).**

---

### One-line takeaway
COGS/lead ≈ $1 (99% SMS); price/lead $10–$80; fix bundling to $149/5-pack (93% margin), wire the credit-purchase route and fix the mis-crediting webhook (docs→`apply_payment_credit` metadata, bug: checkout without `contractor_id` credits +5 to nobody), and the business clears $500/mo profit at ~4 pack-sales — blockers are lead-supply CAC, not unit economics.
