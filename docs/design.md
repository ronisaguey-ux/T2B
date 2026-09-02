# T2B Frontend Design Specification

**Version:** 1.0 · **Date:** 2026-09-02 · **Audience:** frontend generation (then AGY integration)
**Stack:** vanilla HTML/CSS/JS, no build step, static files served from `frontend/`, dark theme only.
**Source research:** `research/01-feature-steal.md` (UX), `09-analytics-monitoring.md` (dashboard),
`06-economics-margin.md` (pricing), `05-sms-compliance.md` (consent surfaces), `04-security-audit.md` (XSS-safe DOM).

This document is the single source of truth for the new frontend. Every page, every button,
every state is specified. Where something already exists in `frontend/`, the spec says
"KEEP" (don't rewrite) or "CHANGE" with the exact change. All new UI must use the existing
design-token system in `assets/styles.css` — no new colors, no new fonts, no hardcoded hex.

---

## 0. Hard rules (violations = integration rejection)

1. **No inline `onclick=` handlers and no `innerHTML` string interpolation of lead/phone/name/user data.** All dynamic content must be created via `document.createElement` + `textContent`, or `Element.replaceChildren()`. (Security C-04: stored XSS in `app/index.html:263-306`.) Static trusted markup may stay in the HTML file.
2. **All data via `assets/api.js`.** Every fetch goes through the existing wrapper; it supports `?mock=1` mode so the UI is fully developable with no backend. Add new endpoints to the wrapper with the same `Promise<{data}>` contract and same error shape (`{error: {code, message}}`).
3. **Mobile-first, single column; desktop = multi-column at ≥960px.** No horizontal page scroll at 390px — tables become cards or scroll inside their own container (`overflow-x: auto`).
4. **Every icon button needs `aria-label`; every input needs a visible `<label>`; every modal is a `role="dialog"` with focus trap + Escape.**
5. **Dark theme only** — use `var(--color-*)` tokens exclusively. Existing token names are fixed; only additive tokens are allowed (list them in §1.10).
6. **44×44px minimum tap targets** on mobile; `:focus-visible` outline everywhere; `@media (prefers-reduced-motion: reduce)` kills all animations/transitions.
7. **Sticky bottom action bars** on mobile for primary actions in the portal; respect `env(safe-area-inset-bottom)`.
8. Everything below is **replacing the current fake-card strip** (`app/index.html:50-71` shows hardcoded "18 / 78.5% / $145,000 / 24%") — that fake data must not survive.

---

## 1. Design system reference

### 1.1 Tokens (already in `styles.css` — use as-is)

| Token | Value | Use |
|---|---|---|
| `--color-surface` | `#131314` | page background |
| `--color-surface-container-lowest/-low/-container/-high/-highest` | `#0d0e0f → #343536` | card ladder |
| `--color-on-surface` | `#e4e2e3` | primary text |
| `--color-on-surface-variant` | `#c3c7cb` | secondary text |
| `--color-primary` | `#b5c9d8` | links, primary btn text-on-dark, neutral accent |
| `--color-secondary` | `#41e575` | emerald — success, LIVE, money, hot band, primary CTA fill |
| `--color-tertiary` | `#e3c0a4` | copper — warm band, review/verify, sequence/keep-warm |
| `--color-error` | `#ffb4ab` / `--color-error-container` `#93000a` | errors, destructive |
| `--color-border` | `rgba(67,71,75,.4)` | borders, dividers |
| `--radius-sm/md/lg/full` | 8/12/16/9999px | controls/cards/full pills |
| `--space-xs..3xl` | 4→64px, 8px grid | all spacing |
| `--font-display` | Space Grotesk | h1–h4, stat numbers |
| `--font-body` | Inter | everything else |
| `--shadow-card`, `--shadow-modal`, `--shadow-glow` | — | cards, dialogs, emerald glow on key numbers |
| `--transition-fast/normal` | 150/250ms | all motion |

### 1.2 Buttons (`btn btn-primary|btn-secondary|btn-outline` + `btn-sm|btn-lg`)

All exist in styles.css. State matrix every button must honor:

| State | Requirement |
|---|---|
| default | as defined |
| hover | existing hover styles; CTA fills get slightly brighter, outline gets border brighten |
| active | translate/scale press feedback ≤2px |
| focus-visible | `outline: 2px solid var(--color-secondary); outline-offset: 2px` |
| disabled | `opacity: .45; cursor: not-allowed;` no hover change; still focusable but `aria-disabled` semantics — use `disabled` for real buttons |
| loading | label swaps to spinner (CSS `@keyframes` ring) + `aria-busy="true"` + `disabled`; keep button width stable (swap text, don't collapse) |

**Button semantic map (use consistently):**
- `btn-primary` — the ONE main action per view: `Launch App`, `Sign In`, `Unlock Lead`, `Buy Credits`, `Send`.
- `btn-secondary` — secondary action: `How It Works`, `Select Tier`, `Back to Pipeline`, `View Raw Transcript`.
- `btn-outline` — quiet/ghost: `Cancel`, `Skip`, `Export`, `Pause Sequence`, `Delete` variants (outline + error color for destructive).
- New additive modifier: `btn-danger` (outline style with `--color-error` border/text) — destructive only (`Delete Lead`, `Opt me out`).

### 1.3 Badges (`badge badge-emerald|badge-copper|badge-slate`)

| Badge | Meaning | Used on |
|---|---|---|
| `badge-emerald` | success / live / qualified / HOT / paid | hero pill, KPI deltas, hot rows, `✓ Unlocked` |
| `badge-copper` | warm / attention / needs verification | verify badge, warm band, sequence active, `Needs review` |
| `badge-slate` | neutral / info / status | funnel chips, intent chips, `DRAFT`, `PAUSED` |

**Lead status taxonomy (authoritative — replaces any loose status strings):**
`New` (slate) → `Qualified` (emerald) → `Quoted` (primary/blue-ish via slate) → `Unlocked` (emerald, filled) → `Lost` (slate, dim) + separate **read-dot** (unread = emerald dot on card corner, not a status).

### 1.4 Cards
`card` + optional `card-highlight` exist. Card anatomy for the lead inbox (§5.4): the card IS the row at all widths (the 7-column table dies). Grid: `repeat(auto-fill, minmax(320px, 1fr))`, gap `--space-md`.

### 1.5 Form controls
New additive classes (must match display of existing site): `field` (label + input wrapper, `--space-sm` gap), `input`, `select`, `textarea` (all: `background: var(--color-surface-container-high); border: 1px solid var(--color-border); border-radius: var(--radius-sm); padding: 12px var(--space-md); color: var(--color-on-surface); min-height: 48px`). Focus = `border-color: var(--color-secondary)` + subtle glow. Error = `border-color: var(--color-error)` + `<p class="field-error">message</p>` with `role="alert"` (light → use `--color-on-error-container` background for banner style errors).

### 1.6 Charts
Canvas/SVG drawn by hand (no library — CSP blocks CDNs, no-build constraint). One helper `sparkline(canvasEl, values, color)` in `assets/api.js` or a new `assets/charts.js`. Colors: emerald `#41e575`, primary `#b5c9d8`, copper `#e3c0a4`, error `#ffb4ab`. Bars = rounded top corners (`roundRect`, radius 4).

### 1.7 Modal / dialog
`role="dialog" aria-modal="true" aria-labelledby="<id>"` + focus trap + Escape + backdrop click closes (unless state = processing). Backdrop `rgba(13,14,15,.75)` + `backdrop-filter: blur(4px)`. Panel: `--radius-lg`, `--shadow-modal`, `max-width: 480px` (560px for thread panel), `max-height: 85dvh; overflow-y: auto`, padding `--space-xl`.

### 1.8 Toast
Fixed bottom-center stack (`position: fixed; bottom: calc(var(--space-lg) + env(safe-area-inset-bottom))`), `role="status"` for info/success, `role="alert"` for errors, auto-dismiss 4s (success) / 8s (error, with close X). Variants: success (emerald border), error (error border), info (primary border).

### 1.9 Skeleton / empty / error
- **Skeleton:** shimmer block `background: linear-gradient(90deg, container-high, container-highest)` on card-shaped skeletons matching real card height. `data-skeleton` grid.
- **Empty state:** centered illustration-free layout — emoji-free; icon (inline SVG, 48px, `--color-on-surface-variant`), title (`h3`), one-sentence body, ONE primary button, `aria-label` passthrough. Templates per surface in §5.
- **Error state:** same layout with `--color-error` icon, `Try again` primary button + retry logic.

### 1.10 New additive tokens (only these; everything else must be existing tokens)
```css
--color-verify: var(--color-tertiary);          /* semantic alias for review flags */
--color-money: var(--color-secondary);          /* semantic alias for currency/positive */
--color-hot-gradient: linear-gradient(135deg, rgba(65,229,117,.12), rgba(65,229,117,0)); /* hot card bg */
```

---

## 2. Global shell

### 2.1 Navbar (all public pages + portal)
KEEP the existing `.navbar` structure but update items:

| Page | Nav links |
|---|---|
| Public | `Overview` (/) · `How It Works` · `Pricing` · `Contact` · right: `Sign In` (secondary sm) · `Launch App` (primary sm) |
| Portal (`/app/`) | logo · tabs: `Pipeline` · `Dashboard` · `Settings` · right: credits chip (see §5.8) + `Sign out` (outline sm) |

Mobile (<760px): nav collapses to hamburger → slide-down panel; portal tab row becomes horizontal scrollable `role="tablist"` with `aria-selected`.

### 2.2 Footer (public pages)
KEEP minimal. ADD required legal links: `Privacy & Data Rights` → `/privacy.html` (NEW, see §7.4), `SMS Opt-In Info` → `/sms-optin.html` (NEW), `Terms` (placeholder → existing contact page), `Reply STOP to opt out of texts`.

---

## 3. Public pages

### 3.1 Landing — `frontend/index.html` (CHANGE, selective)

KEEP: navbar, hero structure, real-time funnel visualizer card, footer.
CHANGE:
1. **Hero badge:** `● Signal Engine v2.4 Live` → `● AI estimator replies in under 5 seconds — live now` (badge-emerald).
2. **Hero H1:** keep the sentiment, tighten to: `Turn Inbound Inquiries Into Signed Roofing Contracts — Automatically.` (emerald span on "Signed Roofing Contracts").
3. **Hero sub:** replace with the **new positioning** (sell the conversion layer, not lead inventory): `We text your leads back in seconds, qualify the job, and hand you a ready-to-close lead for one credit — at $29.80 per credit. No $500/mo platform fee. Reply STOP anytime.` (keep 2 sentences max).
4. **Hero CTAs:** primary `Start Free — 5 Credits` (→ `/auth`) · outline `Live ROI Calculator` (→ `/pricing.html#roi`).
5. **New section — "How the AI talks" (mid-page, replaces or augments current floating claims):** 3 step cards:
   - `1. Lead texts you` — sub: "Or we send your invite. Either way the AI picks it up in <5 s."
   - `2. AI qualifies it` — sub: "Roof size, age, budget, timeline — extracted with the quote it came from."
   - `3. You unlock the good ones` — sub: "Hot leads ping you instantly. One credit per unlock. Disputes auto-refund."
6. **New trust band** (right after CTAs): 4 inline stats, each `StatNumber` (Space Grotesk, emerald) + label: `<5s` avg first reply · `~93%` gross margin per lead · `3-day` self-serve credit on disputed leads · `0` platform fees.
7. **New demo strip** (before footer): a **text-thread mockup** (static HTML, `role="log"`, bubble styles) showing: homeowner text → AI ack (checkmark `✓ 3s`) → AI qualification question → homeowner answer → `Sq ft 2,400 · 12 yrs · leak now` chips → `[Hot · score 78]` badge → `Locked. Unlock to view contact.` This is the single highest-value marketing artifact — it shows the product.
8. **CTA footer band:** `Run your first conversation tonight` + primary `Get 5 free credits`.

All hero numbers/claims MUST match the backend (they're measured, §6.1).

### 3.2 How It Works — `frontend/how-it-works.html` (CHANGE)
KEEP page; ADD the **5-minute onboarding funnel** (this is the exact onboarding the portal uses; page mirrors it):
1. `Register` — email + password (or Google? NO — keep email, no OAuth scope creep).
2. `Verify phone` — 6-digit OTP (see §4).
3. `Get 5 free credits + 3 sample leads` — 3 sample leads are clearly labeled `SAMPLE` badges with fake-but-realistic data (`Sandbox` badge-copper).
4. `First unlock, free` — the 7-state unlock modal (§5.6) opens on the sample lead; first unlock shows `$0 — was $29.80` and does NOT deduct (server-side flag `first_unlock_free=1`).
5. `Test notification` — "Send me a test text" button (sends real SMS to their verified number; zero-marketing message + STOP line).
6. `Milestone checklist` — persistent 30px progress strip in portal until all 6 done: `Account created → Verified → Free credits → First unlock → Test text → (auto) First hot lead`.

### 3.3 Pricing — `frontend/pricing.html` (CHANGE — critical fix + A/B)

**CRITICAL:** the current page contradicts itself ($20/$40/$100 sub-tiers vs the $50/$150/$250 PaymentLinks vs "$150 value" anchor). New canonical — **two packs only**:

| | Starter Pack | Pro Pack |
|---|---|---|
| Credits | 5 | 15 |
| Price | **$149** | **$399** |
| Per credit | $29.80 | $26.60 |
| Eff. discount | — | 11% |
| For | shops testing the system | steady flow |
| CTA | `Claim Starter — $149` | `Claim Pro — $399` |

- Pro card gets `card-highlight` + `Most popular` badge-emerald.
- Stripe **PaymentLink** buys (server generates link, `closing.py`) — CTA buttons call `/api/buy/credits?pack=starter|pro` and redirect to the returned URL. After payment: `Purchase complete — 5 credits added.` toast + credits chip updates. **No sub-tier rows. No monthly placeholders.**
- Per-lead comparison row (removed confusion line): `$29.80/lead vs $300+/mo platforms + $50/lead shared leads` with a small 3-row comparison table (T2B / Angi-style shared / Thumbtack credits) — sourced from `00-market-comps.md`.
- **ROI calculator (`#roi`)** — exists; **FIX the `leads*30` math bug** → new model: inputs `leads/month`, `avg job value`, `win rate` → outputs `Est. closed dollars = leads × win rate × job value`, `Your cost = leads × $26.60 (Pro)` and `ROI multiple = closed / cost`, tolerance: if inputs < 5 leads, show `Outputs shown at 5+ leads/mo` note. Recalculate on input, sparkline-free.
- **A/B slot (Experiment 2, `09-analytics-monitoring.md` §5.3):** the SAME URL renders variant B for ~50% of visitors (server-side cookie assignment via `experiments` tables — do NOT build this INTO the frontend; frontend just needs to support variant B markup placed in the `#pricing-variant` container when `?variant=B` or a `data-variant` on `<html>`. Variant B = single "One plan. Pay per lead." card + savings slider `$10/lead → $5/lead` demo + hard proof points.)

### 3.4 Contact — `frontend/contact.html` (KEEP + small change)
KEEP form. CHANGE: it's currently contractor-only — add a **homeowner route** choice at top: two `badge` radio cards — `I'm a contractor (sell me leads)` vs `I'm a homeowner (I need my roof fixed)` — the second opens `consumer.html`. Add the 4-element marketing disclosure line under the form: `By submitting you agree to receive texts. Msg & data rates may apply. Reply STOP to opt out. Frequency varies.`

### 3.5 Auth & OTP — `frontend/auth/index.html` (CHANGE — polish per 01)

Two-step, single card (`max-width: 420px`):
1. **Step 1 — identify:** email + password + `Sign in`, or `Create account` (same fields, `Create account` button). Errors inline with `role="alert"`.
2. **Step 2 — OTP (the polish):** `Verify your phone` — 6 boxes, `inputmode="numeric"`, `autocomplete="one-time-code"`, auto-advance on digit, backspace goes back, paste spreads across boxes, `aria-label="Digit 2 of 6"`. Below: `Send code again in 30s` (countdown, disabled until 0, then `Resend code` bt... outline sm). Submit `Verify` (primary, full width). Errors: `Wrong or expired code — try again` (banner, `role="alert"`), shake animation (reduced-motion: none). Success → redirect `/app/`.
   - OTP is server-owned, one-time, 5 min TTL, resend 30s (already server-side per `05` — frontend must ONLY render states above; no client-side code gen).

### 3.6 consumer.html — **NEW PAGE** (homeowner landing — the missing surface)

Route: `/consumer.html` (nav: `Report damage` in footer + contact page route; NOT in main nav to keep contractor focus).

**Layout (top→bottom):**
1. **Trust bar** (immediately under mini-nav): license + insurance chips — `Licensed & insured roofers in your area` + `Lic. #TX-XXXXXX` placeholder + `★ 4.8 (326 reviews)` (static sample copy).
2. **Hero:** `Your roof is leaking. A roofer will text you back in under 5 minutes.` + emerald sub: `No waiting on callbacks. No spam. This is a real licensed contractor in your area.`
3. **Single CTA:** `Get My Estimate` → scroll to form.
4. **3-step form** (one visible step at a time, progress dots):
   - Step 1 `What's going on?` — 4 big option cards: `Active leak` (emerald), `Storm damage`, `Old/missing shingles`, `Just getting quotes`.
   - Step 2 `Your roof` — `Approx. sq ft` (select: `<1,000 / 1,000–2,000 / 2,000–3,000 / 3,000+ / Not sure`), `Roof age` (select bands), `Attach a photo (optional)` (file input, image preview thumbnail, client-side resize to ≤1000px).
   - Step 3 `How do we reach you?` — Name, Phone (US format auto-masking `(555) 123-4567`), Zip. Checkbox pre-checked: `Send me a text about this (Msgs rates may apply. Reply STOP to opt out.)` — exemption note styled 11px, slate.
5. **"What we'll ask" transparency block** (single card before submit): `A small AI will text you 2–3 quick questions. Then a licensed roofer confirms a window. No calls, no bots that pretend to be humans.` — this disclaimer is required for TC 10DLC + honesty.
6. **Mock chat preview** (right column on desktop, below form on mobile): the SAME thread mockup from §3.1.7, with `✓ delivered · 3s` markers.
7. **Insurance-claim block:** one-line disclosure + `Planning an insurance claim? Ask us about the documentation checklist when the roofer texts back.` (roofers hate surprise claims; qualify it early).
8. **Footer:** `Report a problem` mailto + the standard legal links.

Submit → success state (swap form → `✓ Sent. A roofer will text you within 5 minutes.` + `Text us now: +1 (555) 123-4567` fallback) → `umami.track('contact_submit')`.

---

## 4. Portal — `/app/` (the bulk of the work)

### 4.1 Shell
- `main` with tab bar (`role="tablist"`): `Pipeline` · `Dashboard` · `Settings`.
- **Credits chip** (always visible, top right): `● 4 credits` (emerald dot when >0, error dot when 0, click → Top-up modal §4.7). Tooltip (title attr ok): `1 credit = 1 unlocked lead`.
- Portal uses its **own Umami website id** — no event pollution.
- Onboarding checklist strip (§3.2 step 6) renders above tabs until complete.

### 4.2 Dashboard (replaces the fake stat strip — required FIRST for honesty)

Tab `Dashboard`, all numbers from `GET /api/metrics` (new backend endpoint; `?mock=1` returns believable data).

**Strip 1 — 5 KPI cards** (each: label slate 13px, value Space Grotesk 32px, delta chip, optional sparkline):
| Card | Value source | Delta chip | Accent |
|---|---|---|---|
| `Leads in (30d)` | M1 | `▲ 12% vs prior 30d` | default |
| `Unlocked leads` | M2 + `Unlock rate X%` sub | delta | emerald (north star card gets `card-highlight`) |
| `Median first reply` | M3 — `4:32` | green ≤5:00 / amber 5–10 / red >10 + `p90 9:10` sub | dynamic |
| `Cost / unlocked lead` | M9+M10 — `$1.02` | `Margin vs $26.60: 96%` sub | emerald unless >$1.50 (error) |
| `Credits left` | balance | `≈ N days` + `Top up` button (btn-secondary sm) | default |

**Strip 2 — 30-day funnel** (ONE card, horizontal 8 steps, each step: label + `62%` conversion + drop-off bar): `Sourcing → Outreach → First reply → Qualified → TG upgrade → Buy intent → Payment → Unlocked`. Footnote: `n leads in · unlock rate X%`.

**Strip 3 — Sequence performance** table (`overflow-x: auto`): columns `Step · Leads · Step conv % · p50 latency · Cost/lead · Δ vs last month`. Rows S0–S5 + re-engage. Best row gets a subtle emerald left border.

**Strip 4 — Spend vs leads** (canvas bar chart): weekly `Msg spend $` (primary) + `LLM spend $` (copper) bars + `Unlocked` line (emerald) overlay; below, `$1.50 cost-per-lead` dashed threshold line + margin % annotation.

**Strip 5 — Retention** (small card, only if >5 contractors: `% repurchasing next month` + 3/6-mo cohorts table).

### 4.3 Pipeline (tab `Pipeline`)

**Toolbar:** search input (debounced), sort select: `Score (default) · Newest · Highest engagement`, band filter chips: `All · Hot (score 70+) · Warm (45–69) · Nurture (<45) · Needs review` (review = copper).

**Lead inbox = CARD GRID** (replaces the table; cards primary at every width):
```
┌───────────────────────────────┐
│ [● unread dot] [HOT] [Needs review] │  ← badges row (HOT=emerald, review=copper)
│ 2,400 sqft · 12 yrs · leak now  │  ← top facts (13px slate)
│ Score 78  ▓▓▓▓▓▓▓▓░░  Hot       │  ← score bar + band
│ 12 min ago · SMS → Telegram     │  ← recency + channel
│ [Unlock ▸ $29.80]               │  ← single action (see §4.6)
└───────────────────────────────┘
```
- Sort: `score DESC, created_at DESC` (server default).
- `Needs review` cards: clicking opens thread detail with the **Raw transcript panel** ON (copper `Verify` badge visible; see §4.5).
- **Empty state:** `No leads yet — run an outreach (n/a on sandbox)` + `Import CSV` (outline) + `Return to dashboard`.
- **Keyboard:** `J/K` next/prev card, `Enter` open, `Esc` close — only when the grid has focus (`.focus-visible` shown).

### 4.4 Thread detail (drawer/panel on desktop, full-screen on mobile)

Opens from card click. Two-pane on ≥960px (left: conversation; right: summary), single column mobile with sticky bottom bar.

**Pane A — conversation:** `role="log"`, bubble list (user right-aligned `surface-container-highest`, assistant left `surface-container-low` + border). Every AI bubble renders its **reply metadata line** (11px slate): `✓ replied in 3s · deepseek-v4-flash · conf 0.92` (from `turn_metrics`). Quick-reply chips (assistant-generated suggestions, NOT auto-sent): `Book inspection` · `Price estimate` · `Insurance claim?` · `Follow up in 3 days` — clicking pastes into the composer, user hits Send.

**Pane B — summary:**
- **Facts** (slot chips with confidence tooltip): `Sq ft 2,400 (92%)` `12 yr (85%)` `Leak now` `Budget $10–25k` `Timeline: weeks` — low-conf chips (<70%) get `~` prefix + slate style.
- **Score breakdown** (factor list — `Project size 15/20 — "whole roof 2400"`, `Urgency 10/15 — "before storm season"` …) + `computed 14:05 · rubric v2`.
- **Contact block** — locked vs unlocked:
  - **Locked:** blurred placeholder rows (`••• ••• ••••`), lock icon, `Unlock to view phone/address — 1 credit` + `Unlock ▸` (primary) — starts §4.6.
  - **Unlocked:** phone + address + email (all via API-masked? NO — unlocked = full, owner owns it), `Call` / `SMS` / `Copy` buttons (tel:/sms: links).
- **Timeline:** `first contact 14:02 · last reply 14:11 · source: SMS invite`.
- **Actions:** `Mark action: Hot / Archived / Delete` (per existing `/action`), `Dispute this lead` (→ §4.8), `Export transcript` (downloads .txt via blob).

### 4.5 Raw transcript panel (Needs review)
Toggled by `Verify` badge click or auto-on for `needs_human_review=1` leads: switches Pane A to monospace `--font-mono` rendering with **slot/evidence highlighting** (evidence phrases underlined + emerald, any slot without evidence = copper `⚠ no evidence` mark), header: `Human review — check the highlighted quotes against the transcript.` + `Mark verified` (primary) → clears flag, `Not a lead` (outline) → status Lost. `Mark verified` calls `POST /api/leads/<id>/verify`.

### 4.6 Unlock modal — 7-state machine (THE critical flow)

States in order; every state is a distinct render of ONE modal (`role="dialog"`):

| # | State | Trigger | Render |
|---|---|---|---|
| A | Locked row | card action click | Summary preview (facts visible, contact hidden) + `Unlock for 1 credit` (primary). |
| B | Confirm | A→click | **Balance box**: `Your balance: 5 credits → 4 after this unlock` (mono). `Confirm unlock` (primary) · `Cancel` (outline). |
| C | Insufficient | A/B on 0 credits | Empty balance: `You're out of credits. Holds are kept for 48h while you top up.` + `Top up now` (primary) + `Back` (outline). |
| D | Processing | B→confirm | Spinner + `Unlocking…` + `aria-busy="true"` + `aria-live="polite"`; no close button (disables Trap). |
| E | Success | API 200 | ✓ (emerald, 56px) + `Lead unlocked` + contact block revealed + `View contact` (primary) + `Done` (secondary). Auto-open no less than 400ms so the reveal reads as an event. |
| F | Error | API failure | `Something went wrong unlocking. No credit was charged.` + `Try again` (primary) + `Cancel` (outline). (Server never charges on failure — H-03 fix.) |
| G | Already unlocked | API 409 | `Already unlocked — view contact` + `View contact` (primary). |

a11y: focus moves into modal on A; focus trap; Escape = Cancel in A/B, disabled in D, closes in E/F/G; backdrop click = Cancel in A/B only.

**After E:** card flips → `✓ Unlocked` (emerald) in the grid, contact visible in thread pane, toast `1 credit used · 4 left`.

### 4.7 Top-up modal
From credits chip or state C. Two pack cards (§3.3 table), CTA `Buy Starter — $149` / `Buy Pro — $399` → redirect to Stripe PaymentLink. State: `Redirecting to secure checkout…` (spinner). Always shows per-lead cost + `Credits never expire` (slate 13px). Success path after redirect (server credits via webhook H-05 fix): portal shows toast `+5 credits added`.

### 4.8 Dispute flow
From thread → `Dispute this lead` → inline confirmation (NOT a modal — inline expand): `Why?` 5 reason chips (exact set from backend) + note textarea + `Submit dispute` (btn-danger). Success: card → `Disputed` (slate, dim) + toast `Refunded 1 credit`. No way to re-unlock a disputed lead in UI (server blocks).

### 4.9 Settings tab
Sections (accordion cards):
1. **Account** — email (read-only), change password, phone (re-verify with OTP), `Sign out everywhere`.
2. **Notifications** — `Instant ping on Hot leads` (toggle, default on) · `Daily digest 8am Mon` (toggle) · `Weekly report Sun` (toggle) · channel chips `Telegram`/`SMS`/`Email` (mutually selectable, default Telegram).
3. **Quiet hours** — static info card: `We never text leads outside 9am–8pm their local time.` (no toggle to disable — compliance).
4. **Data & privacy (NEW — required)** — `View my data` → GET `/api/privacy/:phone` (own phone) renders masked record; `Delete my data` (btn-danger + confirm modal, red) → DELETE, logs out. `Opt me out of all texts` (btn-danger) → POST opt-out, shows permanent slate banner in portal: `You are opted out. No more texts to <masked number>.`
5. **Danger** — `Deactivate account` (btn-danger + confirm modal).

---

## 5. Global states & UX patterns

| State | Pattern |
|---|---|
| Loading (data) | skeleton cards matching real layout (`data-skeleton`), never spinners-only for lists |
| Empty | per-surface empty states (§4.3 template) |
| Error (fetch) | inline error card w/ `Try again`; never a blank screen; portal `?mock=1` never errors |
| Offline | `window.addEventListener('offline')` → toast `You're offline — changes will fail` + retry on 'online' |
| 401 session expired | redirect `/auth/?next=<current>` with toast `Session expired — sign in again` |
| 402 out of credits | any unlock → state C modal (never a raw JSON error page) |
| Mock mode | `?mock=1` shows `Sandbox data` badge-slate fixed bottom-left; it must be indistinguishable in flow (this is how you develop + how the user demos) |

---

## 6. Instrumentation & copy

### 6.1 Analytics events (Umami, data-attribute only — zero JS)
`data-umami-event="cta_start_chat"` (hero primary) · `data-umami-event="pricing_view"` (+`data-umami-event-data` w/ variant) · `data-umami-event="contact_submit"` · `data-umami-event="plan_select"` (pricing CTAs, data = pack). Portal tab switches: `umami.track('portal_tab', {tab})`.

### 6.2 Voice
- Contractor UI: terse, confident, numbers-first. `Unlock`, `Top up`, `Mark verified`.
- Homeowner UX: reassuring, human, no AI-speak. Never "AI assistant" — "a small AI" is fine once transparency is done.
- All marketing SMS/CTA copy ends with `Reply STOP to opt out` where promotional.

### 6.3 Exact strings (canonical — reuse everywhere)
- Unlock button: `Unlock ▸ $29.80` (grid) / `Unlock for 1 credit` (modal B) — the $29.80 is the Starter per-credit price; comes from server (`/api/config`), never hardcoded.
- Insufficient: `You're out of credits. Holds are kept for 48h while you top up.`
- 5s claim: `The AI replies in under 5 seconds. Measured across the last 30 days.`
- STOP claim: `You can opt out of texts any time by replying STOP.`

---

## 7. File map (what to create/change)

```
frontend/
  index.html            CHANGE  (§3.1)
  how-it-works.html     CHANGE  (§3.2)
  pricing.html          CHANGE  (§3.3 — packs + ROI fix + A/B container)
  contact.html          CHANGE  (§3.4 — homeowner route + disclosure)
  consumer.html         NEW     (§3.6)
  privacy.html          NEW     (§7.4 — data rights, static + API hook)
  sms-optin.html        NEW     (4 required 10DLC elements)
  auth/index.html       CHANGE  (§3.5 OTP)
  app/index.html        CHANGE  (§4 — shell, dashboard, pipeline, thread, unlock, top-up, settings)
  assets/styles.css     ADD     (§1.10 tokens + new component classes: field/input/btn-danger/
                                tabbar/kbd/toast/skeleton/bubble/chip/scorebar)
  assets/api.js         ADD ENDPOINTS (/api/metrics, /api/config, /api/privacy/:phone,
                                /api/leads/<id>/verify; mock data for each)
  assets/charts.js      NEW     (sparkline, bars, thresholds — no deps)
```
All POST bodies use the existing `api.js` JSON contract; all new backend endpoints are specified in `docs/IMPROVEMENT_ROADMAP.md` phases (metrics in Phase 3, verify in Phase 1) — **frontend may be built first against `?mock=1`**, that's the point.

---

## 8. Accessibility & responsiveness checklist (gate)

- [ ] Every interactive element keyboard-reachable, visible `:focus-visible` (2px emerald)
- [ ] Dialog focus trap + Escape + `aria-modal` (unlock modal, top-up, deactivate, delete-data)
- [ ] `aria-live="polite"` on toasts, `role="alert"` on errors, `aria-busy` on processing
- [ ] `role="log"` on threads, `role="tablist"` on tabs, `aria-current="page"` on nav
- [ ] Labels on all inputs; `autocomplete` on name/phone/email/otp; `inputmode` numeric
- [ ] Contrast: all text ≥4.5:1 vs its surface (errors use `--color-on-error-container` bg — don't put `--color-error` text on `--color-surface`)
- [ ] 44px targets, 8px grid; no horizontal scroll at 390px
- [ ] `prefers-reduced-motion` — no shake, no auto-advance animations, no shimmer (static skeletons)
- [ ] `env(safe-area-inset-*)` on bottom bars + toasts
- [ ] No innerHTML interpolation of user data anywhere (C-04)
- [ ] Chart canvas: `aria-label` summary + table-level `<caption>` fallback content for screen readers
