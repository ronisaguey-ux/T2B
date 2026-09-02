# T2B Feature Steal Report — Product/UX Patterns to Steal (Contractor + Consumer Side)

**Date:** 2026-09-02 · **Author:** Research agent #2 · **Scope:** product/UX pattern research to STEAL, fitted to the current vanilla-JS stack (`frontend/index.html`, `app/`, `auth/`, `pricing.html`, `how-it-works.html`, `contact.html`, shared `assets/styles.css` + `assets/api.js`).

**Fit-notes used throughout:** zero-build vanilla HTML/CSS/JS; dark theme tokens (`--color-surface` `#131314`, `--color-secondary` `#41e575` emerald, `--color-primary` `#b5c9d8` slate, `--color-tertiary` `#e3c0a4` copper); `--radius-sm/md/lg/full`; 4px baseline / 8px grid; `badge-emerald|copper|slate`, `btn-primary|secondary|outline`, `modal-backdrop/modal-content`, `data-table`, `form-input`; `api.js` already has a full `?mock=1` localStorage mock mode (register/login/OTP/leads/unlock/usage/settings) — every recommendation below should be implemented mock-first so it demos at `/?mock=1`.

---

## 1. Contractor Onboarding Blueprint (signup → portal value in <5 min)

**Research anchor (TTV):** B2B SaaS onboarding compresses to **14–21 days enterprise / 5–7 days mid-market** with automation, but for a per-lead product the bar is **minutes, not days** — "SaaS buyers expect immediate proof of concept… they leave vendors that fail to show value within days instead of months." Data migration is the #1 TTV killer (avoid it entirely: T2B needs zero contractor data to start — this is a *selling point*). The flagship early-value milestone is the **first lead / first qualified opportunity**, targeted inside week 1 — for T2B: *inside the first 5 minutes*. The **5-minute lead-response rule** is the single highest-leverage conversion mechanic in lead-gen (ref: Angi data: "35–50% of sales go to the first caller").

### 1.1 The 5-minute funnel (steal wholesale)

| Time | Milestone | Screen |
|---|---|---|
| 0:00 | Register (business name, email, phone, password — exists) | `auth/` "Register" tab |
| 0:30 | OTP phone verification (exists, needs polish — see 1.2) | `auth/` "SMS OTP" tab |
| 0:45 | Seeded state: **5 free credits + 3 sample leads** (exists in mock; bless it as a real backend seed) | `app/` |
| 1:00 | **First unlock of a sample lead is free/refunded** — teach the paywall on a player who costs nothing (not a dark pattern: it's a guided tutorial event) | `app/` unlock modal, sample leads tagged `Sample` |
| 2:00 | First-lead-arrival hook: toast + Telegram push sent when the AI qualifies a live lead | `app/` + Telegram bot |
| 3:00 | Milestone checklist renders ("3 leads in your pipeline — unlock your first one to see the phone number") | `app/` |

Requirements that make this real (not mock theater):
- **Demo data must be visibly labeled** — each seeded lead shows a `SAMPLE` slate badge so nobody mistakes mock leads for real pipeline value. A "Demo mode" banner is fine; *silently* faking live leads is not.
- **Seeded sample should include one locked lead with a strong teaser** (masked `+1 (954) •••-1234`, `D. Miller`, `d•••••@miamibiz.com` — already exactly what `api.js` seeds). The first unlock is the *aha moment*; put it one click in.
- **First-lead arrival hook:** after registration, show an explicit "We'll text you the moment a lead qualifies" line plus a `Test notification` button that fires the same toast/push path (instantly gives the contractor the "new lead" dopamine hit without waiting).
- **Milestone checklist card** (sequential progress, research-backed — see §5.2) with 4 items: ☑ Account created ☑ Phone verified ☑ Credits loaded (5) ☑ First lead unlocked. Items flip to a filled checkmark with `aria-live="polite"`.
- **Onboarding completion rate is a leading indicator** — instrument it programmatically (a `completed_steps` array in the contractor row) — but the whole funnel is 4 steps, so the fix for a low completion rate is *shortening*, not more steps.

### 1.2 OTP UX upgrade (exists; high-impact polish — research: SMS OTP best practices)

Current `auth/index.html` OTP form: text input, "Send Code" button, no countdown, no autofill hint. Steal:
- **Auto-advancing 6-digit boxes** (6 `<input inputmode="numeric" maxlength="1">` cells) — typing advances, Backspace in empty box goes back, arrow keys navigate; paste distributes digits.
- **Auto-submit on the last digit**; keep an explicit **Verify & Access** button as the a11y fallback.
- **`autocomplete="one-time-code"`** on the input + `inputmode="numeric"` so iOS/Android auto-fill the code from the SMS.
- **Resend countdown**: swap the dead "Send Code" for `Resend in 27s` live text (30s cooldown; 60s is the common alternative); on resend, clear all digits, refocus box 1, and flash a transient `new code sent` status (≈2.5s auto-dismiss).
- **Server owns state**: challenge ID + expiry + 5-min TTL + 5 verify attempts + 6 daily resends enforced backend-side; client countdown is display only. Return `retryAfter` from the server rather than computing client-side.
- **Feedback**: success → boxes flash emerald (`--color-secondary`), error → `role="alert"` message ("Code expired. We sent a new one."), then clear + refocus first box. Never make the user delete 6 digits manually.
- **Never let OTP style imply payment tone** — keep numbers-only, keep the copy "We texted you a 6-digit code" distinct from purchase messages.

### 1.3 What NOT to ask at signup (friction budget)

Everything requested must have a "later" path: no Twilio number config, no Telegram bot name, no service-area setup at registration. `app/` Settings already exists for that. Only business name + email + phone + password. (Research: **every extra form field costs 5–10% of completion** for consumer forms; the same friction math applies to B2B signup.)

---

## 2. Lead Inbox + Detail Patterns

**Research anchor (unified inbox):** the winning layout is a **three-column inbox** — left: filters/views with **live counts**; center: conversation list rows (company/name, channel icon, last-message preview, unread count, timestamp, status tag); right: full thread + persistent contact card with quick actions — designed so urgency is visible *without reading*, and context never requires tab-switching. **Status lives on the contact, not on individual messages.** Freshness via timestamps + "Last message date" + remind/snooze (resurface at top on a set time, auto-cancel if contact replies).

### 2.1 List vs cards verdict

**Cards win for this audience.** Roofers pull the portal up on the job site on a phone; the current `data-table` (7 columns) per the app's own `design-audit.md` *already plans* "Card view switch on <768px" and the mobile spec's matched Stitch screens show `LeadCard mobile variant`. Recommendation: make the **card list the primary view at every width** (it is simpler to keep one render path in vanilla JS, and cards stack 2-3 wide on desktop), with the table kept only as an optional dense mode. If the table stays, at `<768px` convert rows to cards using `dl`-style label/value pairs **with the column header as the label** (never gutted columns).

Card anatomy (top → bottom):
```
[Sample] [NEW pulsing dot]           Doral Corporate Plaza LLC   ▪ 2m ago
AI chips:  42,000 sq ft · TPO · Flat · $45k · Urgent: active leak
Teaser:     +1 (954) •••-1234  ·  d•••••@miamibiz.com   [Locked icon]
Score:      96  [Premium $80]         [Unlock — 1 Credit]
```

### 2.2 Status taxonomy (normalize the current mess)

Mock data currently uses `status: "hot" | "contacted" | "new"` AND `is_unlocked` AND `quality_tier` AND `count` — inconsistent. Standardize to exactly four pipeline statuses + one read state (per the brief):

| Status | Badge | Color mapping (respect existing tokens) | Behavior |
|---|---|---|---|
| **New** | `badge-emerald` + pulsing dot | `--color-secondary` on `--color-secondary-container` | Fresh inbound, LLM qualified, not yet acted on |
| **Quoted** | `badge-slate` | `--color-primary`-ish slate | Contractor replied / estimate sent; AI keeps nudge loop |
| **Unlocked** | `badge-copper` | `--color-tertiary` | Credits spent, contact visible — no longer gated |
| **Lost** | outline/ghost, muted text | `--color-outline` | Dead, superseded, or homeowner gone; kept for history |

- **Read/unread is a separate dimension** (dot on card; clears on open). Unlock ≠ read: a lead can be unlocked but unopened.
- **Never color-only**: status badges always carry the text label (WCAG 1.4.1) — current implementation already does this correctly.
- **Filter tabs with live counts**: `All (3) · New (2) · Quoted (1) · Unlocked (1) · Lost (1)` — counts make "nothing to do" vs "one thing to do" visible in one glance (research: live counts are standard in every unified inbox).
- **Status auto-transitions**: AI reply → stays New; contractor reply sent → Quoted; contact dead (2 unanswered follow-ups) → suggest Lost via a soft prompt, never auto-mark Lost silently.

### 2.3 Freshness & urgency chips

- Relative timestamps ("2m ago", "Yesterday 4:15 PM") — absolute time on hover / `title`, and in the detail header.
- **Fresh badge**: `NEW` + pulsing emerald dot for <30 min; plain after; **stale dimming**: muted opacity on cards not touched in 48h ("no activity 3d" ghost text).
- **When the contractor sees a stale-but-good lead**: "This lead went quiet — our bot sent 2 follow-ups. Last heard 3 days ago." + [Re-engage via bot] button.
- **Priority flags** (research: color-coded urgency without reading): urgency already exists in data — surface as `Urgent` chip (copper) when LLM flagged active water intrusion / dispatch requested. A "Needs action" auto-badge when a status sits in New > 1h.

### 2.4 Auto-qualification labels (the LLM extraction, made readable)

The bot already extracts square footage, membrane, slope, budget, timeline. Display as **chips with confidence**, because a 92% roof-size field and a 55% field deserve different treatment (research: stage/priority tags must be scannable; confidence chunking avoids "wall of AI vocab"):

```
[42,000 sq ft ✓]  [TPO membrane ✓]  [Flat/6:12 pitch]  [Budget $45k ✓]
[Urgency: active leak — dispatch requested]           [AI confidence 92%]
```

- Chip rule: high confidence (≥85%) gets a ✓; medium (70–84%) no mark; low (<70%) renders as "needs verification" outline style and **never blocks unlock**.
- Every chip group gets a one-line explainer toggle: "How did the AI know?" → "Extracted from conversation: *'the TPO roof on the Biscayne Blvd building is leaking, budget is around $45k, need someone this week'*" — this is the #1 trust builder for a per-lead product *and* the lead-quality proof that beats HomeAdvisor (see §5.5).
- Show the **ratio** scannably: `3/4 fields verified`.

### 2.5 SMS-thread-style lead detail (the money screen)

Replace the flat unlock-with-alert flow with a right-hand thread panel (three-column at desktop; a full-screen slide-over sheet `<768px`, per design-audit's planned "Bottom action sheet for filters" pattern extended to detail).

Structure (vanilla-JS friendly):
- **Header:** company/contact name + status badge + tier + score + freshness; actions row: `[Call]` (`tel:` link), `[Text]` (massive list item → opens SMS app with prefilled body), `[Export vCard]` (exists — keep), `[Book Survey]` (Calendly deep link — exists in `how-it-works.html` mock copy).
- **Thread:** `role="log"` + `aria-live="polite"` + `aria-relevant="additions"` container; bubbles: inbound left (surface-`high` bg) / outbound right (emerald `--color-secondary-container` w/ `--color-on-secondary-container` text); channel icon (SMS vs Telegram) + timestamp on every bubble; **grouping/tails rule**: same-sender messages within 2 min collapse (no tail) — the Quik app pattern.
- **Locked contact block** sits *inline at the top of the thread*, not a separate modal: masked phone/email with a copper `[Unlock — 1 Credit]` button (the modal only appears on click — see §3).
- **One-tap SMS reply composer**: `<input type="text">` + [Send]; Enter sends (Shift+Enter newline); after send, keep focus in composer, append the bubble, show `Sent ✓` (with `Sent`/`Failed — retry` text states, never icon-only).
- **Quick reply chips** (research: canned replies multiply response speed; the 5-min rule is won in the composer): `[Book inspection]` `[Price estimate]` `[Insurance claim?]` `[Follow-up in 3 days]` — chips fill the composer, contractor edits, sends.
- Every reply **logs as message on the contact** (status lives on contact; messages attach).
- Keyboard shortcuts (research standard): `J`/`K` next/prev card, `/` focus search, `R` reply, `E` export — cheap in vanilla JS, great demo.

---

## 3. Unlock / Payment States (exact states, buttons, labels)

**Research anchors (paywall/usage-limit CRO):** value before ask; show price *before* the payment step; keep the flow **in-context (modal/slide-over, ≤2 clicks from the point of friction)**; warn at **75% thresholds, never a silent hard cap** ("users who get cut off with no warning associate the interruption with the product failing"); always a **visible escape hatch**; post-purchase needs a **confirmation that the thing you wanted actually unlocked** (a vague "you're all set" is a documented mistake); pay-per-use conversion jumped **0.4% → 7.8%** and signup→first-search 38% → 91% when a $99/mo sub was replaced by free credits + top-up packs with **credits that never expire** — that last paper is literally T2B's model.

### 3.1 Gating semantics (fix first)

Credits deduct at unlock; lead tier price ($10 / $30 / $80) is *value*, not cost. Current modal copy says "atomically deduct **1 credit**" — keep atomic, but **show the dollar value of what the contractor is about to buy** so the spend reads in money terms: "Unlock this **$80 premium lead** for 1 credit."

### 3.2 The modal state machine (exact states/labels)

**State A — Locked row (no modal):** masked contact + copper button `Unlock — 1 Credit` + subtext `$80 value · 92% AI confidence`. (Button label order verbatim; current `Unlock (1 Credit)` is fine but lead-price visibility is the delta.)

**State B — Unlock confirm (has credits) — replace current modal content minimally, keep it in-context:**
```
Badge:  PAID LEAD UNLOCK
Lead:   Doral Corporate Plaza LLC — TPO commercial flat roof
        42,000 sq ft · active leak · budget $45k · score 96
        $80 value  |  Premium tier
[Balance box]
Current balance        5 credits
After unlock           4 credits   ← emerald, --color-secondary
Buttons:  [Cancel]  [Unlock & Reveal — 1 Credit]
Footnote: Unlimited contact with this homeowner after unlock. No subscription.
```
Escape hatch exists ("Cancel" + × + Escape key). Never a "no, I don't want this lead" shame line.

**State C — Insufficient credits (credits = 0):** this is the paywall moment — do the *usage-limit pattern*, not a hard block:
```
Heading:  You're out of credits.
Body:     This $80 lead is still yours — it holds for 48h. Refill your wallet
          and it's yours. (If you don't unlock it, we keep helping the homeowner
          and the credit stays with you.)
Pack list (see §3.3) rendered inline, cheapest-sufficient prechecked.
Primary:  [Buy 3 Credits — $30]        ← price + quantity explicit
Secondary:[See lead later]
Footnote: Credits never expire · good for any lead tier
```
No fake countdowns, no fabricated urgency (research: both are dark patterns that lift conversion but raise refunds and churn).

**State D — Processing:** confirm button → disabled + label `Unlocking…` + `aria-busy="true"`; block double-submit client- and server-side (idempotency key on the unlock call; research: never ask a user to buy again while delivery is unresolved).

**State E — Success (verified purchase → reveal):** the money moment.
```
Headline:  Lead unlocked — 1 credit used.  (emerald check)
Reveal:   phone/email unmask with a quick CSS transition (150ms; none under
          prefers-reduced-motion)
Actions:  [Call Now]  [Text Homeowner]  [Book Survey]  [Save vCard]
Footnote: 4 credits left · A receipt and full contact card were added to your
          pipeline.
```
Plus a global **toast on completion** (the "confirmation that it worked" requirement).

**State F — Error (Stripe decline / balance race):**
```
role="alert" inline: Payment didn't go through. No credits were deducted.
[Try Again]  [Use another card]
Support line: "Need help? support@t2b.test — we'll respond within 2 hrs."
```
Never show a second purchase CTA on top of an unresolved purchase (double-charge risk).

**State G — Already-unlocked lead:** clicking a card with lock removed goes straight to thread detail, plus a gentle "You unlocked this lead on 09-01" meta line. `Unlock` buttons must never appear on unlocked rows.

### 3.3 Top-up / credit packs (impulse + anchoring)

Credit-packs research (game top-up screens + Listeo wallet packs): **anchor credits to real tasks** ("= 1 premium lead"), **show unit math honestly**, preselect a sufficient pack and *carry the user back to the unlock* after purchase; bulk discount optional-but-visible; **explain expiry (none) and consumption order**; display balance from an **append-only ledger** on the server (never a client counter — current `localStorage` credit counter in mock mode is fine for mock only).

Recommended pack table (anchored: standard lead = $30 ↔ 1 credit ≈ $30 value):

| Pack | Credits | Price | Effective | Anchor copy |
|---|---|---|---|---|
| Starter | 5 | $40 | $8/lead | "Try 5 leads — save 20%" |
| Growth (most popular, prechecked) | 15 | $100 | $6.67/lead | "$2 per lead against the $80 tier" |
| Pro | 40 | $240 | $6/lead | "For active pipelines" |

- Rules line under packs: `Credits never expire. Any credit works on any lead tier ($10 / $30 / $80).`
- **Low-balance inline banner** (not a modal — research prefers context-bound banners): when balance hits 2, a slim copper banner above the pipeline: `2 credits left — a premium lead is worth $80. [Refill]`; at 0, elevate into the State C modal only when the user *attempts an unlock*.
- **Preselect + return-to-task**: if the user clicked Unlock with 0 credits, the pack screen pre-checks the *smallest pack that covers it* (research: "carry the required amount and current balance into the selector, preselect a sufficient pack… and return to the task after a verified purchase") — after Stripe completes: "Purchase verified. Returning to your lead…" → modal auto-advances to State E for the originally-queued lead.
- **Receipt state**: inline confirm + `Receipt sent to name@company.com` + a `Billing` line in Settings listing past purchases (mockable via `localStorage` in mock mode).
- **Empty/error top-up states**: Stripe checkout in an iframe/redirect with a loading skeleton; `Payment failed — nothing was charged. [Try again]`; and the classic: *never* show a "You're all set" without a real confirmation.
- Repeated `Buy` CTAs per pack — fine; keep the tap target ≥44px, and the current-token color for the recommended pack matches `--color-secondary`.

### 3.4 Anti-fraud / trust guardrails (why payroll math matters)

From the Listeo + DatabaseLists research: single-lead unlocks go through normal checkout; packs via hosted checkout; **grant each purchase exactly once, server-side** (webhook idempotency). Add a **48h hold** copy on unlocked premium leads to reduce impulse-regret refunds ("Lead held 48h after unlock; after that, refunds become credits" — see HomeAdvisor complaint: refunds as credits capped is actively hated; T2B can advertise: *cash refund within 48h, credits after*).

---

## 4. Landing / Consumer Chat Patterns (the homeowner side)

**Gap in the current product:** `index.html` is 100% contractor-facing. But the bot texts *homeowners* (`https://t.me/t2b_sales_bot?start=tok_xxx`). The homeowner needs a tiny web page behind that link (a `/hi/`-style route or `consumer.html`), because the SMS deep link first lands you in Telegram, not a web page. This section covers that landing page + the chat expectations it must set.

### 4.1 Trust bar (first 3 seconds — research: it converts or kills)

Contractors sites fail this constantly — **50.3% of real contractor homepages omit licensing/insurance** (audit of 145 sites). Headline formula that wins: **[Specific outcome] + [timeframe] + [location]** — e.g., "Get a Free Roof Estimate for Your Miami Property in 48 Hours."

Above the fold, in order:
1. **Licensed & insured** line with license number: `FL Licensed & Insured · License #CCC1329454 · $2M liability`
2. **Rating strip**: `4.9★ (312 Google reviews) · GAF Master Elite · BBB A+`
3. **Service area**: "Serving Miami-Dade and Broward Counties"
4. **Primary CTA** — ONE per page (research: single CTA beats multi-CTA by +371% on home-services pages): `[Get My Free Estimate by Text]`
5. Secondary escape for talkers: persistent `Call (954) 555-0119` sticky button, top-right, mobile-first (70%+ of emergency roofing searches are mobile; sticky click-to-call is the standard pattern).

Photos/social proof: **real crew + truck photos**, project entries labeled with city + roof type + problem (research: contextual before/afters convert at 2x bare photos — but T2B flows the proof through the chat, so a compact 3-photo strip is enough).

### 4.2 Quote/lead form (3–5 fields, multi-step)

Research numbers: forms over the fold beat below-fold by +304%; every extra field −5–10% completion; **personalized CTA beats generic by +202%** (use the actual address/city from the bot probe: "Get your free **Doral** roof estimate…").

Multi-step stepper (matches "feels easy" research and the audit's step UX preference):
```
Step 1 — What's happening with your roof?
  [Active leak] [Storm / hail damage] [Missing or broken shingles]
  [Need an estimate / pre-purchase inspection] [Something else]
Step 2 — The basics
  Address, City, ZIP (address autocomplete if available)
  Approx. roof age: <5y / 5–15y / 15y+ / None
Step 3 — How do we reach you?
  Mobile phone + full name (+ email optional)
  ☐ "I agree to be contacted by text or phone about this estimate." (consent link)
  [Send — Fast, free, no obligation]           ← step 3 of 3 progress "Almost done"
```
- Wait-for-response promise under the button: **"Instant response from our AI assistant · a real human estimator after"** — sets the chat expectation.
- Privacy line: "We never sell your information." (research: reduces form friction).
- **No captcha** on the flow (SMS-to-bot is already the abuse gate — per the repo's token-bucket/rate-limiter design); phone verification is the trust signal.

### 4.3 "What we extract" transparency block

Display the field list up-front so the bot's questions are not a surprise (and the contractor's confidence chips get provenance):
```
Our assistant will ask you (takes ~2 minutes by text):
□ Roof size (sq ft)     □ Material / membrane (TPO, PVC, tile…)
□ Budget range           □ How urgent (leak now? planning for spring?)
□ Homeowner vs. property manager
```
Caption: "This lets us send you a serious number, not a guess — and it's why we reply in minutes."

### 4.4 Chat-UI expectations (WhatsApp-ish, set before the first message)

The deep link lands in **Telegram** — so the expectations have to be set on the page *and* in the bot.
- Render a **mock chat preview** on the landing page (the `how-it-works.html` simulator is already close — reuse the bubble styles): an assistant greeting, typing indicator (3-dot CSS animation, respects `prefers-reduced-motion`), an inline quick-reply button row (Telegram supports inline keyboard — use real `reply_keyboard` buttons, not prose: research shows rich UI buttons drive channel upgrade, and the repo's own claim is a 78.5% SMS→Telegram upgrade rate).
- Promises to state in the bot's greeting verbatim: `No spam. No calls unless you ask. This is a chat — reply any time. You can stop anytime by replying STOP.`
- **Identity**: bot introduces the actual contractor ("I'm the assistant for **Apex Roofing Pros**, licensed & insured"), never a nameless bot.
- **Photos/video**: homeowner sends a photo → Gemini Flash vision path (already in the model routing per `how-it-works.html`) — the UI must confirm receipt: "Got your photo — this really helps. Looking at it now…" so the homeowner isn't sitting in silence (response-latency expectation is the core promise; keep total < 15s, which is already an advertised metric).
- **Estimate delivery**: after extraction, deliver the estimate as a card (not a wall of text): scope + price range + next step buttons `[Book inspection]` / `[Ask a question]` / `[Share with a decision-maker]`. Remember: **the homeowner who pays the deposit is a different conversion than the contractor's unlock** — the landing page promises value to the homeowner even when the contractor hasn't unlocked/bought anything.

### 4.5 Insurance-claim framing (highest-margin vertical)

Weather leads (hail/storm) convert hardest with the insurance path: dedicated block — "Roof claim? We document damage and speak directly with your insurance adjuster. Free claim review." + CTA. This is also the trigger for the contractor's `[Insurance claim?]` quick-reply chip and adjuster-status field that `pricing.html` already promises ("Insurance deductible / adjuster status verified").

---

## 5. Dashboard / Retention Patterns

**Research anchors:** engagement is a **leading churn indicator** (login frequency, dashboard breadth, feature depth, export actions); define "active" as ≥1 core value event in a 7-day window; retention by **aha-moment completion** (day-30 retention 20% overall vs 45% for users who hit the aha → the job is *more users to the aha,* not more features); **progress-bar nudges at 75–80% of a usage limit drove a +31% upgrade lift**; referral loops: trigger at a **win moment, not signup**, **double-sided incentives**, gate the reward on a **real milestone (recipient activates or pays)**, measure `invite → accept → activate`, sustain K 0.3–0.7, cap rewards at ~15–25% of referred gross profit.

### 5.1 KPI row (today → next)

The 4 stat cards exist. Two fixes:
1. **Kill invented numbers** — `+4 new today` / `$145,000` / `78.5%` hardcoded strings are demo bloat that breaks trust the moment a real account differs. Render from state; in mock mode, seed honest values that change with actions (unlock 3 → pipeline value +$80).
2. **Make them action-linked**: `New leads today (2) → [Open]`, `Credits left (3)`, `Avg response time (2m — beat 91% of businesses)`, `Pipeline value ($120,000 — from Quoted+Unlocked)`. The response-time stat is the retention hook: it's the KPI the contractor can *improve right now*.

### 5.2 Sequential progress ("3 leads in your pipeline")

Steal the progressive bar pattern: a single always-visible progress card:
```
Your week: [■■■□□]  3 of 5 leads unlocked
$80 premium lead waiting — your last credit covers it.  [Unlock]  [Refill]
```
- Research-backed nudge timing: surface the refill nudge at **75–80% consumption** (e.g., 1 credit left of 5 → "3 of 5 used"), not at zero.
- Sequential milestone checklist (§1.1) and weekly lead goal share this one component.

### 5.3 Streak/engagement — adapt, don't copy Duolingo

Pure daily streaks misfit bursty buyers (research: pay-per-use matched "a few days a month" usage; this is literally why the subscription model failed for this audience). Steal instead:
- **Respond-in-X-min streak**: "You answered 4 first messages within 5 min this week — tops 10% of roofers." (research: 5-min rule / first-caller model).
- **Weekly unlock progress** (5.2) — behavioral, not calendar.
- **Login → dashboard breadth**: track views of Leads/Settings as an internal at-risk signal (churn leading indicator) — internal analytics only, not a UI widget.

### 5.4 Weekly digest (retention engine)

Steal the classic digest: **Monday 8:00 AM local** delivery (email via existing plumbing; Telegram since the bot already owns the channel — Telegram is free, embedded, and the contractor is already there; research: SMS/chat beats email reach 38% vs 27%, 98% open rate).
```
Subject: Your roofing pipeline this week — $8,640 in quotes out

Apex Roofing Pros — Sep 1–7
■ 3 leads qualified (2 new, 1 quoted)
■ 12 min median response time (was 45 min)
■ Pipeline value: $120,000 · 1 lead unlocked
■ 1 lead went cold — our bot followed up twice [Re-engage]
If it's a slow week: "Nobody new this week. Want us to widen
your radius to Broward?"  [One-tap opt-in]  ← the digest is also the
growth lever: geo-expansion consent
```
One CTA per section, nothing that looks like a marketing blast; unsubscribe link. (Research cadence: weekly for operational metrics, monthly for strategy.)

### 5.5 Review capture (steal the timing research)

- **Trigger**: when a lead's job is marked done/quoted-closed — thank-you first, then review.
- **Timing is the lever**: requests **within 2 hours of completion convert ~3x next-day** (15–20% at 1–2h vs 5–8% at 24h); direct link beats "search us" 3–4x. Sequence: thank-you SMS 0–2h → review request SMS 2–4h with direct Google link → photo follow-up 1–2 days → referral ask 7–14 days.
- **Never reward reviews.** Google/consumer-law bans review incentives. (Reward *referrals* all you like — that's legal.)
- Spokk's gate: only send the AI-drafted review message **after positive feedback** ("Was everything OK?" → yes → review link; no → human fixes, no review ask).
- Template to steal (see §7.6) plus: `Reply STOP to opt out`, ≤160 chars, and the reviewer's technician name in the ask (research: +35% response with tech name).

### 5.6 Referral loop (contractor → contractor)

This is the highest-ROI steal for a lead-gen SaaS with bursty usage (referral was also the #1 growth driver in the DatabaseLists pay-per-use case: word-of-mouth 4% → 23%):
- **Trigger**: a *win* moment — the moment a contractor unlocks 3+ leads or marks a Quoted lead confirmed. Not at signup (research: loop triggers at wins; signup triggers are weak).
- **Loop**: [Refer a roofer] button → generates a unique invite link + a prewritten SMS/Telegram share message → recipient signs up → reward granted when **recipient unlocks their first paid lead** (real milestone; prevents reward farming and screens fraud).
- **Double-sided**: inviter +2 credits, invitee +2 credits (double-sided beats single-sided; credits match product value — not cash).
- **Framing**: "Your referrals never compete with you" + radius-exclusivity promise (research: the #1 Angi/HomeAdvisor complaint is shared leads sold to 3–8 competitors — this is T2B's killer differentiator, see `pricing.html` "priority arbitration routing" language).
- **Measurement + caps**: `invite_sent → invitee_signup → invitee_activated → reward_granted` funnel; max 10 credits/month referral cap; fraud guard (same-IP sim etc.).

### 5.7 The anti-Angi proposition (positioning copy in product)

Research on Angi/HomeAdvisor is a *gift* — every complaint is a T2B differentiator to state in-app and in marketing:
- "Exclusive lead — never sold to your competitors" (vs. 3–8/16 competing contractors per inquiry)
- "You only pay when a lead is verified and qualified" (vs. per-lead charged whether or not you connected; $15 dead-lead fees; monthly membership ~$300/yr upfront)
- "No $99/mo subscription that you forget" (research: forget-subscription chargebacks were the churn engine in the subscription model)
- "Cash refunds within 48h of unlock" (vs. refunds as capped credits)
- Honest claim hygiene required: the FTC made Angi pay $2.8M+ for overstating lead quality. T2B's AI-converstion transcripts are the *receipt* — link them into the lead card.

---

## 6. A11y + Mobile-First Checklist (per-surface)

**Research anchors:** WCAG 2.2 AA; role/aria for chat = `role="log"` + `aria-live="polite"` + `aria-relevant="additions"` + `aria-atomic="false"`; modal = `role="dialog"` + `aria-modal="true"` + focus trap + focus restore to trigger + Escape; ≥44×44px tap targets; contrast 4.5:1 text / 3:1 large text; never color-only; `prefers-reduced-motion`; mobile = different use case (monitoring mode), thumb zone, sticky bottom action bar, `env(safe-area-inset-*)`, tables → cards <768px.

**Global (already partly done, keep it):** semantic HTML with real `<button>`/`<label>` (design-audit noted labels bound via `for`/`id`); visible focus rings on btn/input; Chinese-free, ok — *English-only*, no emoji as the only state signal (the offline banner already mixes `⚠` + text — fine).

### 6.1 Auth
- OTP boxes: `inputmode="numeric"`, `autocomplete="one-time-code"`, `aria-label="Digit 1 of 6"` etc.; auto-advance; resend timer is *text* (`Resend in 27s`), not a disabled button; errors `role="alert"`.
- Demo-credentials banner: `role="note"`; Autofill button ≥44px tall.

### 6.2 App shell + pipeline
- **Tabs are buttons with `aria-selected` + `tabs` semantics** — currently `onclick` buttons alone. Use `role="tablist"/"tab"/"tabpanel"` and `aria-controls`; arrows-left/right optional.
- Table → ensure `<th scope="col">` (already) and a `<caption class="visually-hidden">"; cards variant `<768px`; on cards, the Unlock button label must stay text (`Unlock — 1 Credit`), lock icon decorative only.
- Status + freshness: always text + color together.
- Inline `onclick` handlers with string-interpolated `lead_id` are both an XSS vector and an a11y dead end — **switch to event delegation + `data-lead-id` attributes** and keep elements as real buttons/links (this is also the fix for row-level keyboard access).
- Filter chips: real `<button>`s, `aria-pressed`.
- Search input: `<label class="sr-only">` (currently a placeholder-only input).

### 6.3 Thread / chat detail
- Container `role="log"` + `aria-live="polite"` + `aria-relevant="additions"`; messages marked `role="article"` with the sender's name in markup; timestamps in full text (`2:15 PM`) with `datetime` attr.
- **Announce new-message arrival once** (never per streaming chunk; stream silently, announce "New lead message" on completion).
- Unread/toast: polite live region; errors `role="alert"`/assertive only for genuine blocking states.
- Composer: labeled (`aria-label="Reply to lead"`), Send/Stop real buttons, Enter=send documented, Shift+Enter newline; focus stays in composer after send; a `Jump to latest` button exists instead of auto-scroll past the user (research: do not force-scroll while the user reads older messages).
- Quick-reply chips ≥44px.

### 6.4 Unlock modal (spot the current misses)
- Current `.modal-backdrop` has no `role`, no focus trap, no Escape handling, and uses `hidden`-less `display:none` toggling via `.active` class — add: `role="dialog"`, `aria-modal="true"`, `aria-labelledby` → heading id, focus moves to the confirm button on open (or the close ×), **Tab/Shift+Tab trapped** (or at minimum Tab cycles and Escape closes), **focus restored to the triggering Unlock button on close**, plain `aria-hidden` + `inert` on page content behind a *real* overlay (or render the dialog with the `<dialog>` element — native focus management, best fit for vanilla JS).
- Balance rows: `text` — never chart/color alone.
- Reduced motion: review reveal transition disabled, confetti (audit's "unlock confetti") suppressed under `@media (prefers-reduced-motion: reduce)`.

### 6.5 Payment / top-up
- Stripe checkout: `role="progressbar"`-equivalent loading label ("Opening secure checkout…" with `aria-live`); failure state `role="alert"`; receipt confirm text (not just color).
- Money formatting always `$1,234` with locale; per-credit math in text so contrast isn't the only signal.

### 6.6 Consumer landing
- Form fields: real labels + `aria-describedby` error messages (inline, `role="alert"`), autofocus on first field after consent; `tel` inputs `inputmode="tel"`; never color-only required markers.
- Sticky call bar: `position: sticky; bottom: 0` + `padding-bottom: env(safe-area-inset-bottom)` and `<meta name="viewport" content="…, viewport-fit=cover">`.
- 44px minimum targets; form submits never rely on off-screen buttons; simulated typing dots `@media (prefers-reduced-motion: reduce)` → static "…" not animated.

### 6.7 Mobile-first checklist (job-site reality)
- **Sticky bottom action bar** on detail/payment screens (`position: sticky; bottom: 0`, above keyboard), primary action in the bottom thumb zone — research: top-corner actions are unreachable one-handed.
- Cards: 2–3 critical fields visible (name, score/badge, locked info), tap → thread.
- Offline banner already exists (steal the pattern into the chat: queued-but-unsent bubble state `Sending… / Failed — Tap to retry`).
- `env(safe-area-inset-*)` on mobile UI.
- Big-table view only ≥768; cards on everything below.

---

## 7. Sample Copy Blocks Worth Stealing (quoted)

### 7.1 Onboarding / first-run
```
> "No setup. No CRM imports. Your first qualified lead lands here, usually within 24 hours."
> "You've got 5 free credits — a $150 value. Spend the first one on a sample lead: it's on us."
> "We'll text you the second a lead qualifies. Want to see the notification first? [Test it]"
> [Submit] "Create Account (Get 5 Credits)"   ← keep the existing button verbatim
```

### 7.2 Statuses & freshness
```
> Badge labels: NEW · QUOTED · UNLOCKED · LOST
> "New — replied to in under 5 min: 2m ago"         
> "Went quiet 3 days ago — our bot followed up twice. [Re-engage]"
> "AI confidence 92% — 3 of 4 fields verified from the conversation"
```

### 7.3 Unlock modal
```
> "Unlock this $80 premium lead for 1 credit."
> "Current balance 5 credits → After unlock 4 credits"
> [Cancel]  [Unlock & Reveal — 1 Credit]
> (success) "Lead unlocked — homeowner contact is live. 4 credits left."
> (error)   "Payment didn't go through. No credits were deducted. [Try Again]"
```

### 7.4 Insufficient credits / top-up
```
> "You're out of credits. This $80 lead stays yours for 48 hours."
> "Buy 3 Credits — $30"  (prechecked — the smallest pack that covers the lead)
> "Credits never expire. Any credit unlocks any lead — $10, $30, or $80."
> (receipt) "Purchase verified. Returning to your lead…"
```

### 7.5 Homeowner chat / landing
```
> "Get a free roof estimate for your Miami property in 48 hours."  ← outcome + timeframe + location
> "FL Licensed & Insured · License #CCC1329454 · GAF Master Elite"
> "Our assistant will ask about roof size, materials, budget, and timing — about 2 minutes by text."
> "No spam. No calls unless you ask. Reply STOP any time."
> "Got your photo — this really helps. I'm looking at it now…"
```

### 7.6 Review + referral
```
> "%FIRSTNAME%, thanks for having %TECH% out today. If you have 60 seconds, a Google
> review means a lot to our small team: %GOOGLE_REVIEW_LINK%. Reply STOP to opt out."
> (referral, 7–14 days later) "A competitor roofer you know? Refer them — you both
> get 2 free lead credits when they unlock their first lead. They never compete with you."
```

### 7.7 Weekly digest
```
> Subject: "Your pipeline this week — $8,640 in quotes sent"
> "3 leads qualified · 12 min median response time · $120,000 in play
>  1 lead unlocked [Open]  1 went cold [Re-engage]"
```

---

## 8. Source list

- SaaS onboarding/TTV: [Pepper Effect — time-to-value](https://peppereffect.com/blog/time-to-value), [SaaS Hero — 4-week accelerated onboarding](https://www.saashero.net/strategy/accelerated-saas-onboarding-leadgen-framework/#1), [AimDoc — AI onboarding reduces TTV](https://aimdoc.ai/blog/how-ai-onboarding-reduces-time-to-value-in-b2b-saas)
- Unified inbox/lead lists: [BizMagnets inbox docs](https://docs.bizmagnets.ai/conversation/inbox), [Dalil unified inbox](https://www.usedalil.ai/knowledge-base/understanding-the-dalil-unified-inbox), [Pedowitz — inbox activity → deal progression](https://www.pedowitzgroup.com/why-connect-inbox-activity-to-deal-progression)
- Pay-per-lead/wallet: [Listeo pay-per-lead docs](https://docs.purethemes.net/listeo/knowledge-base/listeo-pay-per-lead/), [DatabaseLists — pay-per-use model math](https://dev.to/amar_kovacevic_8112db50f5/we-killed-zoominfo-style-pricing-and-built-pay-per-search-business-data-instead-here-is-the-math-1g1h)
- Angi/HomeAdvisor model & complaints: [RoofPredict — is Angi worth it for roofers](https://roofpredict.com/blog/is-angi-worth-it-for-roofers), [ConsumerAffairs — HomeAdvisor reviews](https://www.consumeraffairs.com/homeowners/homeadvisor.html), [Core6 — why bad leads from Angi](https://core6.marketing/blog/why-do-i-get-bad-leads-from-homeadvisor-or-angi/), [LeadTruffle — Angi guide 2026](https://www.leadtruffle.co/blog/complete-guide-angi-leads-home-service-contractors-2026/)
- Consumer roofing landing/forms: [ZIO — roofing website design that converts](https://www.zioadvertising.com/articles/roofing-website-design), [QuantumByte — roofing landing blueprint](https://quantumbyte.ai/articles/roofing-landing-page), [Roof Contractor Marketing — lead capture forms](https://www.roofcontractormarketing.com/roofing-marketing-tips-lead-capture-forms-that-get-calls/), [Cinch Local — roofing web design lessons](https://www.cinchlocal.com/hard-lessons-i-ve-learned-about-roofing-web-design-inspiration)
- Paywall/usage-limit CRO: [Corey Haines paywall-upgrade-cro skill](https://github.com/aiskillstore/marketplace/blob/d11af420e07cd866fe39cfa937efef3223896c06/skills/coreyhaines31/paywall-upgrade-cro/SKILL.md), [The billing UX problem killing freemium conversion](https://www.exposedmagazine.co.uk/featured-articles/the-billing-ux-problem-killing-saas-freemium-conversion-2/)
- Credit packs/anchoring: [ScreensDesign — 10 credit pack purchase examples](https://screensdesign.com/articles/in-app-credit-pack-purchase-examples/), [Behavioral economics in game pricing](https://thegames.pro/what-game-designers-can-learn-from-economists-behavioral-eco), [Spiffy — psychological pricing](https://spiffy.co/glossary/psychological-pricing/)
- Chat/thread a11y & semantics: [Kendo conversational UI accessibility](https://www.telerik.com/kendo-angular-ui/components/conversational-ui/chat/accessibility/aria-support_chat), [Stream chat accessibility guide](https://getstream.io/chat/docs/sdk/react/guides/accessibility/), [Accessibility.build — accessible AI chat](https://accessibility.build/guides/accessible-ai-chat), [UserTesting message bubbles a11y](https://design-system.usertesting.com/latest/components/message-bubbles/accessibility-lOQnqRc1)
- Retention/engagement/streaks/referral: [Dashrendr — dashboard engagement data reduces churn](https://dashrendr.com/en/blog/how-to-use-dashboard-engagement-data-to-reduce-churn/), [ProductQuant — signals predicting retention](https://productquant.dev/blog/saas-product-engagement/), [Herdr — AARRR playbook](https://blog.herdr.io/business-strategy/aarrr-pirate-metrics-framework-a-guide-for-saas-growth/), [Upsolve — customer engagement metrics](https://upsolve.ai/blog/customer-engagement-analytics), [AnnounceKit — engagement metrics 2026](https://announcekit.app/blog/10-useful-customer-engagement-metrics-to-track/)
- Review capture timing: [Pipelineon — post-job review timing](https://pipelineon.com/blog/thank-you-follow-up-after-job/), [Spokk — SMS review/referral automation](https://www.spokk.io/products/automation), [ReviewRoket — review request templates](https://reviewroket.com/resources/review-request-templates/), [GoHighLevel — automating Google reviews](https://hlgrowthpartner.com/post/gohighlevel-reputation-management-google-reviews), [Nector — get more reviews](https://www.nector.io/blog/get-more-customer-reviews)
- SMS OTP UX: [shadcn input-otp resend example](https://www.shadcn.io/examples/input-otp-otp-with-resend-flow), [Dev.to — OTP challenge tracking & autofill](https://dev.to/felixhoffmann556/nodejs-challenge-tracking-for-react-native-sms-otp-autofill-and-resend-3i4e), [fwdtools — resend OTP cooldown](https://fwdtools.com/ui-snippets/resend-otp-timer/)
- Mobile-first dashboards/tables: [Sumboard — responsive dashboard design](https://www.sumboard.io/blog/responsive-dashboard-design), [Designpixil — mobile-first SaaS dashboard](https://designpixil.com/blog/mobile-first-saas-dashboard), [mobile-responsive-ux skill](https://skills.rest/skill/mobile-responsive-ux), [Muz.li — complex dashboard to mobile](https://medium.muz.li/i-turned-a-complex-dashboard-into-a-seamless-mobile-experience-heres-what-i-learned-0bb244db64cd)

---
*Report ends. All recommendations are patterns only — no repo files were modified.*
