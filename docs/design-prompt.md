# T2B ENGINE — COMPLETE FRONTEND GENERATION PROMPT (v3)

You are generating the ENTIRE frontend for **T2B Engine** — a dark-themed web app for roofing contractors. Contractors buy AI-qualified roofing leads. The product answers homeowner SMS inquiries with AI, qualifies the job (roof size, age, damage, budget, timeline), scores each lead 0–100, and sells the contractor the right to contact the homeowner. 1 credit = 1 unlocked lead. Subscription plans: Starter $5/mo (3 credits), Growth $15/mo (10), Pro $50/mo (40) — plus a 7-day free trial with 3 credits, no card required.

Output: a complete static site in **vanilla HTML + CSS + JavaScript** — no frameworks, no build step, no npm, no content from any external CDN. Everything local. Dark theme only — there is no light mode, ever. The site must be fully usable with no backend: all data flows through `assets/api.js`, which has three modes — `?mock=1` (demo data, default), real (same-origin `/api/...`), and fallback-to-mock on network error. The app never renders a broken UI from missing data — skeletons and empty states are the fallbacks.

**This is the frontend for the FUTURE backend, not today's demo.** The wire contract below matches the Phase 0–3 target backend: pipeline v2 (slot extraction where every stored fact carries the evidence quote it came from, deterministic 0–100 rubric score), sequence engine S0–S5 with stop-on-reply and quiet hours, `events` → `daily_metrics` (every dashboard number is real — the old hardcoded figures 18 leads / 78.5% / $145k / 24 months are dead and banned from the build), Stripe PaymentLink packs with credits fulfilled asynchronously by the Stripe webhook, A/B experiments served from SQLite, media understanding (damage photos, voicemail, video) via gemini-3.1-flash-lite, deepseek-v4-flash-vision for all text and still images. When a design question is "what does the old site do?" — irrelevant. Build what the target backend will support. Things marked `target:` exist only in the future backend.

---

# RULE 0 — THE HARD BANS (read twice, they override everything)

1. **NEVER generate, render, or reference an image of a human.** No AI-generated people, no stock photos, no illustrated contractors, no "hero shot of a blue collar guy", no hands, no faces, no avatars with faces. If a section seems to call for a person, replace it with one of the allowed visuals below. **If your tool offers image generation, decline it — every visual in this deliverable is inline SVG you write as code, or a UI/chat mockup built from real components.** There are zero image files in the deliverable.
2. **Allowed visuals, closed list:** (a) line icons — 1.5px stroke, `currentColor`, inline SVG (icon set at the end of §2); (b) abstract geometric decoration — layered roof-line chevron rows, concentric arcs, dot grids, low-poly shapes, waveform lines, in emerald/ice-blue/copper at 8–15% opacity, `aria-hidden`, never competing with content; (c) UI mockup graphics — fake message threads, chat bubbles, phone frames, mini charts — this is the signature visual, the product is the hero; (d) data visuals — sparklines, bar charts, radial gauges, 10-segment score bars, funnel bars; (e) the logo — an abstract chevron-rows mark in emerald on a rounded square plus the "T2B" wordmark in Space Grotesk 700. No mascot, nothing resembling a person.
3. **The single exception:** a damage photo the homeowner actually sent renders inside the portal thread — that's user content, not generated imagery. Capped at 160px tall, never on public pages, never cropped for emphasis. Rule 0.1 still bans everything else everywhere.
4. **NEVER use emoji as icons.** No emoji anywhere in UI elements, buttons, badges, empty states. Unicode ✓ ▶ ● as text glyphs are fine (e.g. `✓ Verified`, as page copy, in the page font).
5. **No invented design tokens.** Every color, font, radius, spacing, shadow comes from §1. Never name a new hex value.
6. **Copy is final.** Every string in quotes in this document appears verbatim — do not improve, paraphrase, truncate, or add marketing words to the copy. These strings are tested.
7. **No gradients** except the one hero wash `linear-gradient(135deg, rgba(65,229,117,0.10), transparent 55%)` and the hot-card tint `linear-gradient(135deg, rgba(65,229,117,0.12), rgba(65,229,117,0))`. No glassmorphism, no noise, no scanlines, no 3D, no drop-shadow outside the shadow tokens.
8. **Zero `innerHTML` interpolation** of API data or user input — all dynamic content via `createElement`/`textContent`/`replaceChildren`. No inline `onclick=""` — one delegated listener per container using `data-action`/`data-id`.
9. **No hardcoded numbers in the portal.** Every KPI, funnel step, sequence row, and credit figure renders from the API payload. If the payload lacks a field, render the empty/skeleton state — never a fake figure.
10. **Generate page by page** — each page spec below is self-contained; it's fine to do one at a time, in the order listed. Keep file names and class names exactly as specified; the integration later diffs them.

---

# SECTION 1 — DESIGN SYSTEM (the exact vocabulary)

Color tokens (the ONLY colors):

| Token | Value | Use |
|---|---|---|
| --color-surface | #131314 | page background |
| --color-surface-container-lowest | #0d0e0f | footer, dark alt sections |
| --color-surface-container-low | #1b1c1c | cards |
| --color-surface-container | #1f2020 | inputs, chips |
| --color-surface-container-high | #292a2b | modals, kpi cards, buttons |
| --color-surface-container-highest | #343536 | hover fills |
| --color-on-surface | #e4e2e3 | primary text |
| --color-on-surface-variant | #c3c7cb | secondary text, captions |
| --color-primary | #b5c9d8 | ice blue — links, outline buttons, slate badges |
| --color-on-primary | #20333e | |
| --color-secondary | #41e575 | emerald — money, success, CTAs, hot |
| --color-on-secondary | #003915 | text on emerald fills |
| --color-secondary-container | #06c85d | primary-button hover |
| --color-tertiary | #e3c0a4 | copper — warm, review, nurture, sequences |
| --color-error | #ffb4ab | errors, destructive |
| --color-error-container | #93000a | |
| --color-border | rgba(67,71,75,0.4) | hairline borders |
| --color-outline-variant | #43474b | component borders, inactive |
| --color-outline | #8d9195 | hover borders |

Typography: headings h1–h4 in 'Space Grotesk', weight 700, h1 `clamp(36px, 5vw, 60px)`, h2 `clamp(28px, 4vw, 40px)`, h3 24px, h4 18px, `letter-spacing: -0.01em` on h1/h2. Body in 'Inter' 15–16px, line-height 1.6. Captions 12–13px in `--color-on-surface-variant`. All numeric/score/credits/prices/timestamps/transcripts in 'JetBrains Mono'. Font stacks: display `'Space Grotesk', -apple-system, sans-serif`; body `'Inter', -apple-system, sans-serif`; mono `'JetBrains Mono', monospace`.

Spacing scale (use only these): 4 / 8 / 16 / 24 / 32 / 48 / 64px. Radii: 4 / 8 (buttons, inputs) / 12 (cards, form areas) / 16 (modals) / 9999 (pills, badges). Shadows: card `0 4px 20px rgba(0,0,0,0.4)`; modal `0 20px 50px rgba(0,0,0,0.7)`; glow `0 0 25px rgba(65,229,117,0.15)` (primary buttons on hover only). Motion: fast 150ms / normal 250ms, `cubic-bezier(0.4,0,0.2,1)`. Transitions apply to color, border-color, background, box-shadow, transform — never layout properties. `@media (prefers-reduced-motion: reduce)` sets all durations to 0.01ms and disables pulse/spin/shake.

Layout: `.container` max-width 1280px, centered, 24px side padding (16px below 768px). Responsive: single column below 768px, expanded columns from 768px, full at 1280px. Never horizontal page scroll — data tables and charts scroll inside their own `overflow-x: auto` wrapper. Button/icon tap targets ≥44px on mobile.

## Components (all states)

**Buttons** — `.btn`: inline-flex, gap 8px, min-height 44px, padding 10px 20px, 14px/600, border-radius 8px, border 1px transparent, transition all fast. Variants: `.btn-primary` emerald bg / `--color-on-secondary` text (the ONE strong CTA per view — hover: `--color-secondary-container` bg + glow shadow + `translateY(-1px)`; active: flat). `.btn-secondary` surface-container-high bg, on-surface text, outline-variant border (hover: container-highest + outline border). `.btn-outline` transparent, primary text/border (hover: `rgba(181,201,216,0.1)` bg). `.btn-danger` transparent, error text/border (hover: `rgba(255,180,171,0.08)` bg). Sizes: `.btn-sm` 36px height / 8px 14px padding / 12px font; `.btn-lg` 48px / 14px 28px / 16px (landing CTAs only). Disabled: opacity .45 + `cursor: not-allowed` + no transforms. Focus-visible: `outline: 2px solid var(--color-secondary); outline-offset: 2px`. Loading: button swaps label for a 16px ring spinner (`border: 2px solid rgba(255,255,255,0.3); border-top-color: currentColor; border-radius: 50%`, spin .8s linear), `aria-busy="true"`, keeps its width.

**Badges** — pill, 12px/600, uppercase, 4px 10px padding, letter-spacing .05em. Emerald: `rgba(65,229,117,0.15)` bg, `--color-secondary` text — HOT, Unlocked, Live, Verified, Success, Paid. Copper: `rgba(227,192,164,0.15)` bg, `--color-tertiary` text — Needs review, Warm, Sample, In sequence. Slate: `rgba(181,201,216,0.15)` bg, `--color-primary` text — New, Quoted, Archived, Enriched, statuses. Unlocked-emerald variant: solid `--color-secondary` bg, `--color-on-secondary` text. Dimmed (opacity .6) for Lost/Disputed. Status map used everywhere: New=slate, Qualified=emerald, Unlocked=solid emerald, Hot=emerald, Warm=copper, Nurture=slate, Needs review=copper, Disputed=dimmed slate, Lost=dimmed slate.

**Cards** — `.card`: surface-container-low bg, 1px `--color-border`, radius 12px, padding 32px (24px for compact cards), card shadow. Hover: border → `--color-outline-variant`. Clickable cards get a strong emerald focus-visible outline. `.card-highlight`: emerald border + glow. Hot lead cards: `border-left: 3px solid var(--color-secondary)` + hot-gradient tint. Long single-line content truncates with ellipsis (never wrap mid-word on cards).

**Forms** — label 14px/500 `--color-on-surface-variant` above the field; `.form-input`: full width, surface-container bg, 1px outline-variant border, radius 8px, 12px 16px padding, 15px text. Focus: primary border + `box-shadow: 0 0 0 2px rgba(181,201,216,0.2)`, no default outline. Error: error border + 12px error text below. Checkboxes/radios: 18px custom box (`appearance: none`, 1px outline-variant border, radius 4px; checked: emerald fill + on-secondary check). Toggles (settings only): 44×24 pill, thumb 18px, track outline-variant → emerald when on, `role="switch"` + `aria-checked`.

**Modal system** — backdrop: fixed inset-0, `rgba(0,0,0,0.75)` + blur(8px), fade 250ms; panel: container-high bg, 1px outline-variant border, radius 16px, width 90% max 520px, padding 48px, modal shadow, `translateY(20px) → 0` on open. `role="dialog" aria-modal="true" aria-labelledby` its heading. Escape + backdrop click close (except Processing/Redirecting states), focus trap, focus returns to trigger. Below 768px: bottom sheet — `align-items: flex-end`, radius 12px top only, max-height 85dvh with internal scroll, padding accounts for safe-area-inset-bottom.

**Toast** — fixed bottom-center above safe-area, z 1200, card style with 3px left border (emerald / error / primary), `role="status"` (or `alert` for errors), auto-dismiss 4s/8s with ×, slide-up 150ms entrance, max 3 stacked.

**Empty/error/skeleton** — skeleton: shimmer blocks (base `--color-surface-container-high`, sweep to container-highest, 1.2s) mirroring the real layout 1:1. Empty state: centered, 48px icon, h3, one sentence in variant color, ONE primary action, padding 64px 24px. Error state: same with error-colored icon/heading + `Try again` wired to re-fire.

**Chips** — pill 4px 12px padding, 13px, 1px outline-variant border, container bg, variant text; hover: on-surface text; selected: emerald border/text + `rgba(65,229,117,0.08)` bg; disabled opacity .45. Fact chips: value in on-surface + confidence `(92%)` or `(62%)` in mono 11px variant; confidences under 70% get a `~` prefix and copper text.

**Score bar** — 10 segments, 8×16px, 2px radius, 2px gap; unfilled outline-variant; filled: emerald (hot) / copper (warm) / primary at 40% opacity (nurture); count = score/10 rounded.

**Chat bubbles** (threads and every mockup) — homeowner: right-aligned, container-highest bg, radius `16px 16px 4px 16px`, max-width 75% (85% mobile), 10px 14px padding, 14px, `✓✓` in emerald 11px bottom-right. AI: left-aligned, container-low bg, 1px border, radius `16px 16px 16px 4px`. Meta line under AI bubbles: 11px mono variant — `✓ replied in 3s · deepseek-v4-flash · conf 0.92`. Thread list is `role="log"` with `aria-live="polite"`. **Media bubbles** (`target:` gemini understands them): photo — `max-height: 160px`, radius 12px, 1px border, meta below `photo_024.jpg · gemini-3.1-flash-lite · 1.1s`; voice note — 44px play button + 120px progress bar (emerald fill at playback position) + `voice_note.m4a · transcribed · gemini-3.1-flash-lite`; video — thumbnail + circular play overlay + `video_001.mp4 · 0:41 · gemini-3.1-flash-lite`. The AI bubble answering media says `✓ replied in 6s · saw photo · gemini-3.1-flash-lite`.

**Icon set** (inline SVG, stroke 1.5–2px, `currentColor`, `aria-hidden="true"`, 16–24px) — exactly these, no substitutes: check, x, lock, unlock, phone, message-circle, clock, calendar, chart-line, bar-chart, arrow-right, arrow-left, search, settings, shield, mail, file, trash, refresh, plus, minus, chevron-down, home, download, copy, warning-triangle, star, credit-card, zap, users, map-pin, camera, play, send.

---

# SECTION 2 — GLOBAL SHELL

**Public navbar** (all public pages): sticky, `rgba(19,19,20,0.85)` + blur(12px), 1px bottom border, 72px tall. Left logo (mark + wordmark). Center links `Overview · How It Works · Pricing · Contact` (14px variant, hover/gold on-surface, `aria-current="page"` on active). Right: `Sign In` (btn-secondary sm) + `Launch App` (btn-primary sm). Below 768px: links collapse to a 44px hamburger (`aria-label="Open menu"`, `aria-expanded`), panel slides down 250ms with 48px-tall rows + both buttons; body scroll locks; link tap closes it.

**Portal navbar** (`/app/`): same bar, center links are tabs `Pipeline · Dashboard · Settings` (role=tablist; active tab = on-surface + 600 + 2px emerald underline). Right: **credits chip** — pill, 1px outline-variant border, mono 13px: 8px status dot (emerald if >0, pulsing error dot at 0) + `4 credits` + 12px chevron — opens Top-up modal. Then `Sign out` (btn-outline sm).

**Footer** (public pages): container-lowest bg, 1px top border, padding 48px 0, 14px variant text. Columns: brand + one-liner `Autonomous lead conversion for roofing & trade contractors.`; nav (Overview/Pricing/How It Works/Contact); legal (`Privacy & Data Rights` → privacy.html · `SMS Opt-In Info` → sms-optin.html · `Reply STOP to opt out of texts.`). Bottom mono 12px line: `T2B Engine — replies measured real-time. No platform fees.`

---

# SECTION 3 — PUBLIC PAGES

## 3.1 `index.html` — Landing
**Hero** (96px top padding, centered): eyebrow badge emerald `● AI estimator replies in under 5 seconds — live now` (the ● is a pulsing 8px ::before dot, 2s). H1 (max 980px): `Turn Inbound Inquiries Into` + emerald `Signed Roofing Contracts` + ` — Automatically.` Sub (max 720px, 18px variant): `We text your leads back in seconds, qualify the job, and hand you a ready-to-close lead. Plans from $5/mo — first week free, no card required. Reply STOP anytime.` CTAs: `Start Free — 5 Credits` (btn-primary lg → /auth/) · `Live ROI Calculator` (btn-outline lg → /pricing.html#roi). Background: hero wash gradient.

**Trust band**: 4 stats, 2×2 on mobile, value 32px Space Grotesk emerald (`<5s`, `~93%`, `3-day`, `from $5/mo`) over 13px slate labels (`avg first reply`, `gross margin per lead`, `self-serve dispute credit`, `plans — first week free`).

**Live funnel card** (max 960px): header `badge-slate: Real-Time Funnel` + title `Autonomous SMS → Telegram Conversion Engine` + right mono 12px emerald `● Outbound Rate Limiter: Active (1 msg/s)`. Seven rows, each: channel tag mono 12px | italic message 14px | mono 12px emerald latency:
1. `SMS →` `"hi my roof is leaking in the back corner"` `+2s`
2. `AI →` `"Got it — quick question while I check your area: how big is the roof (sq ft) and how old is it?"` `+3s`
3. `SMS ←` `"around 2400 sq ft, built 2014 maybe"` `+2s`
4. `AI →` `"2,400 sq ft, ~12 years old, active leak. A licensed roofer can confirm a window this week."` `+4s`
5. `TELEGRAM →` `"Qualified — migrating conversation to free channel"` `+1s`
6. `AI →` `"score 78 · HOT · budget band $10–25k · timeline: weeks"` `+1s`
7. `HOT LEAD →` `"Contractor notified — 1 credit to unlock contact"` `+0s`
Rows separated by 1px border lines. Card footer: `badge-emerald: Live demo` + mono 11px `Measured against the real pipeline · p50 reply 3.1s`. Horizontal scroll inside card below 768px.

**Problem strip** (3 columns): h2 `Roofing leads die in the first 5 minutes.` Three cards (icon + bold title + 14px body): `5-minute rule` — `Leads that get a reply within 5 minutes are ~21× more likely to qualify. You're running a crew, not a call center.` · `Shared leads are junk` — `Platforms sell the same lead to 5+ contractors. You pay for a race you don't know you lost.` · `Missed texts are lost money` — `74% of people who text a business expect a reply in under 5 minutes. 32% get one.`

**3 steps** (container-lowest section): h2 `The AI does the first 5 minutes. You do the close.` Cards numbered 01/02/03 in 40px display at 20% opacity (corner): `01 · Lead texts you` — `We send your invite, or they come to you. Either way the AI picks it up in under 5 seconds.` · `02 · AI qualifies it` — `Roof size, age, damage, budget, timeline — extracted with the exact quote it came from. No guessing, no invented details.` · `03 · You unlock the good ones` — `Hot leads ping you instantly. One credit per unlock. Wrong or duplicate lead? Dispute it — credit refunds in 3 days.`

**Demo thread** (2-col ≥1024px; left copy / right thread card max 420px): h2 `See the first 5 minutes of every conversation.` + 4 bullets (emerald check): `Instant ack — the lead gets a reply before they finish typing` · `4-question qualification — size, age, damage, timeline` · `Score + evidence — every fact shown with the quote it came from` · `No calls, no spam — STOP works, quiet hours work`. The thread (bubble rules above), verbatim:
- homeowner: `hi my roof is leaking` ✓✓
- AI: `Got it — sorry about the leak. Quick question while I check your area: about how big is the roof (sq ft) and how old is it?` `✓ replied in 3s`
- homeowner: `around 2400 sqft, built 2014 i think` ✓✓
- AI: `Thanks! A 2,400 sq ft roof at ~12 years with an active leak — that's right in the zone. A licensed roofer can text you a window this week. Anything storm-related, or just wear and tear?` `✓ replied in 4s`
- decorative reply chips: `Book inspection · Price estimate · Insurance claim?`
- fact chips: `2,400 sq ft (92%)` · `12 yr (85%)` · `leak now` · `~$10–25k`
- badge row: `badge-emerald: HOT` + `Score 78` + 10-seg bar at 78%
- **locked contact strip**: lock icon + `+1 ••• ••• ••••` in mono 16px letter-spaced + right `Unlock ▸ 1 credit` (btn-primary sm) + 11px mono `1 credit`.
Caption 12px: `Sample data. Every number here is what a real conversation produces.`

**Social proof**: `badge-slate: Trusted` + `Built for roofers, storm-chasers, and trade shops doing $300K–$5M/yr. Contractors are live in 13 states.` + mono 12px state chips `TX · FL · LA · NC · OK · TN`. No fake logos, no fake testimonials, no photos.

**Final CTA band** (gradient wash, 96px padding): h2 `Run your first conversation tonight.` + `5-minute setup · no card required · 1 week free trial.` + `Start your free week` (btn-primary lg) + mono 12px `Reply STOP to opt out. Quiet hours respected: 9am–8pm local.`

## 3.2 `pricing.html`
H1 `Simple monthly plans. Zero-risk trial.` + sub `All plans include the same AI: instant replies, qualification with evidence, scoring, and sequences. The only difference is how many leads you can unlock.` + `badge-emerald: 1 week free trial — no card required`.

**Two packs** (2-col ≥768px, max 920px). Starter: `Starter Pack` (13px mono uppercase) · `5 credits` · price row `$149` (48px) + `/ one-time` + mono emerald `$29.80/credit` · ✓ features: `Every lead pre-qualified by AI` · `Instant SMS + Telegram reply` · `Score + evidence on every lead` · `3-day dispute credit` · CTA `Claim Starter — $149` (btn-secondary full). Pro (card-highlight + `badge-emerald: Most popular`): `Pro Pack` · `15 credits` · `$399` + mono emerald `$26.60/credit` + `badge-slate: Save 11%` · same features + `Priority hot-lead alerts` · CTA `Claim Pro — $399` (btn-primary full). Under both, mono 12px: `Credits never expire · Payment via Stripe secure checkout · Refunded disputes return credits (never cash).`

**Comparison strip** (3-col ≥1024px): h2 `Why contractors switch.` `T2B Engine` (highlight): `$29.80–26.60 per lead` · `Exclusive — the lead is yours` · `AI reply <5s + full transcript` · `Dispute credit in 3 days` · verdict `badge-slate: Best value`. `Angi-style shared leads`: `$15–100 per lead` · `5–14 contractors competing` · `Replies in 24–48h` · `badge-slate: Competitive auction`. `Thumbtack-style credits`: `$8–150 per credit` · `~70% "ghost" leads that never reply` · `"Best match" routing — pay per shot` · `badge-slate: Pay-per-shot`.

**ROI calculator** `#roi` (2-col card: inputs left, outputs right, stacks on mobile, recalculates on input — no button). Inputs: `Leads / month` (number, 20, min 1) · `Average job value $` (9,000) · `Win rate %` (30). Outputs: `Est. closed dollars` (36px emerald) = leads×winrate×value · `Your cost` = leads×26.60 · ROI chip (`≥5x` emerald / `2–5x` slate / `<2x` copper) · below 5 leads show `Outputs shown at 5+ leads/mo — small samples swing wildly.` Money formatted `$54,000` style.

**A/B** — the pack section lives in `#pricing-variant`. Variant B (`<html data-variant="B">` AND `?variant=B` AND `GET /api/experiments?key=pricing-v2` — first match wins, API applied before paint, no flash): ONE card — `badge-emerald: One plan` · h2 `One plan. Pay per lead.` · `$26.60/lead` (64px emerald) · range slider 5–15 credits with live `10 credits · $266` · same feature list · CTA `Get started — 5 free credits` · `Cancel anytime. Credits never expire.` Variant B header gets `badge-copper: Test group B`. The comparison and ROI sections are identical in both variants. Build it generic (`api.applyExperiment(key, el)`) — the backend can serve any key.

**Bottom strip**: `Every pack includes:` + chips `Instant AI replies` · `Quiet hours 9am–8pm local` · `Reply STOP to opt out` · `Dispute credit in 3 days` + `Claim Starter — $149` (btn-primary lg).

## 3.3 `how-it-works.html`
H1 `Set up in 5 minutes. Close more in your first week.` + sub `The AI does the answering, the qualifying, and the follow-up. You get the ready-to-close ones.`

**6 steps** (vertical on mobile, 2-col ≥1024px; each: mono copper `STEP 01` + h3 + 14px slate): 1 `Register` — `Email + password. No card. 5 free credits loaded instantly.` 2 `Verify your phone` — `6-digit code by text. That's the number that gets the leads.` 3 `See 3 sample leads` — `Badge: SAMPLE. Realistic conversations, clearly marked, zero risk.` 4 `Unlock your first lead — free` — `The unlock modal shows $0 — was $29.80. First unlock never deducts.` 5 `Test notification` — `"Send me a test text" sends one real message to your phone with the STOP line.` 6 `First hot lead` — `Score ≥70 arrives → instant ping. The checklist top bar goes green.` Note: portal shows a 6-step progress strip until complete.

**4 questions card**: rows Q1–Q4 in mono copper + question + 12px slate why: `Q1 · About how big is the roof (sq ft)?` — `size is 20% of the score` · `Q2 · How old is it?` — `age drives material condition` · `Q3 · Is it leaking or storm damage?` — `urgency is 15% and damage 10%` · `Q4 · Timeline and budget ballpark?` — `weeks vs months decides hot vs nurture`. Footnote mono 12px: `The AI never invents answers — every stored fact carries the quote it came from, and unanswered questions stay blank.`

**What you get** — 6 tiles (icon + title + one line): `Instant reply` — under 5s measured · `Full transcript` — every message, every model output · `Score 0–100` — 8-factor rubric, explainable · `Evidence quotes` — facts tied to the exact words · `Hot / Warm / Nurture` — bands decide ping vs digest vs sequence · `One-click unlock` — 1 credit, dispute refunds in 3 days.

**FAQ** — native `<details>` accordions, chevron rotates 250ms: `Is this cold-calling?` — `No. We text invited leads and reply to inbound. Cold outbound blasts are off by policy.` · `What if I get a bad lead?` — `Dispute it — 5 reasons, credit refunded in 3 days.` · `Do my leads get shared?` — `Never. An unlocked lead is yours alone.` · `What about opt-outs?` — `Reply STOP removes the number for good, immediately, everywhere.` · `Which states?` — `Live in 13 states — the AI runs on your Twilio number, so any US number works.` · `What's the catch?` — `One: we charge per unlock at $26.60–$29.80. That's it.`

**CTA band**: `See plans` (btn-primary lg → /pricing.html).

## 3.4 `contact.html`
H1 `Talk to us.` + sub `Contractor questions, enterprise setups, or a homeowner roof emergency — we route both.` **Route chooser** (2 radio-cards): `I'm a contractor — sell me leads` (chips: `pricing · API · multi-location`) vs `I'm a homeowner — I need my roof fixed` (link-card → /consumer.html + arrow-right). **Form**: `Name` · `Company` · `Work email` · `Phone (optional)` · `Message` (textarea 4 rows) · `Send message` (btn-primary). Success swaps to ✓ + `Message sent — we reply within one business day.` Error banner: `Couldn't send — try again or email hello@t2bengine.com.` **Disclosure** 11px: `By submitting you agree to receive texts. Msg & data rates may apply. Reply STOP to opt out. Frequency varies with your activity.`

## 3.5 `consumer.html` — homeowner landing (NEW)
Trust-first, no jargon. Mini-nav: logo + `Contact` (outline sm) + `Report a problem` (outline sm mailto) — no pricing links. **Trust bar**: `Licensed & insured roofers in your area` (shield) · mono `Lic. #TX-XXXXXX` · `★ 4.8 (326 reviews)` (star glyph, not emoji). **Hero**: h1 `Your roof is leaking. A roofer will text you back in under 5 minutes.` (emerald span on `under 5 minutes`) + `No callbacks. No spam calls. This is a real licensed contractor in your area.` + `Get My Estimate` (btn-primary lg) scrolls to form.

**3-step form** (card max 560px, `#estimate-form`): progress dots (done=emerald filled, current=emerald outlined, future=outline-variant) + `Step 1 of 3` mono. One step visible; `Back` (btn-outline) / `Continue` (btn-primary) / final `Send my request` (btn-primary lg full).
- Step 1 `What's going on?` — 4 radio option cards (2×2): `Active leak` (warning icon) · `Storm damage` (zap) · `Old / missing shingles` (4-square grid motif) · `Just getting quotes` (search). Selected: emerald border + `rgba(65,229,117,0.06)` bg.
- Step 2 `Your roof` — `Roof size` select: `Not sure / Under 1,000 sq ft / 1,000–2,000 / 2,000–3,000 / 3,000+` · `Roof age`: `Not sure / 0–5 yrs / 5–10 / 10–20 / 20+` · `Attach a photo (optional)`: dropzone (dashed border, radius 12px, 96px tall, camera icon, `Tap to add a photo — helps us check the damage`) → 96px thumbnail + `Remove`. Client-side downscale to ≤1000px.
- Step 3 `How do we reach you?` — `Full name` · `Phone` (auto-format `(555) 123-4567` while typing) · `ZIP` (5 digits). Pre-checked: `Send me a text about this. Msg & data rates may apply. Reply STOP to opt out.`

**Transparency card** (always visible): `What happens next: a small AI texts you 2–3 quick questions, then a licensed roofer confirms a window. No calls. No bots pretending to be humans.` + `badge-emerald: No obligation`. **Mock chat preview** (right col ≥1024px): the landing thread again, caption `This is what a real reply looks like.` **Insurance callout** (copper-tinted): `Planning an insurance claim? Ask about the documentation checklist when the roofer texts back — inspectors love a timestamped photo set.`

**Submit success**: ✓ 56px + h2 `Sent. A roofer will text you within 5 minutes.` + sub `If you need help faster, call +1 (555) 123-4567.` + mono emerald 12px `AI reply dispatched in 3.8s · transcript saved` — md rendered from the response's `ai_reply_ms`, never hardcoded (mock returns 3800). Error: `Couldn't send — check your phone number and try again.` + `Try again`.

## 3.6 `privacy.html`
Single column max 720px: h1 `Privacy & Data Rights`. `What we collect` — `Your phone, message content, and anything you type into our forms. Lead records: the phone, address, and conversation you had with the AI.` · `How we use it` — `To answer you, qualify the job, and hand your contact to a licensed contractor you request. We never sell phone numbers.` · `Your rights` — 3 rows: `View my data` (outline sm → phone lookup → masked table: `Phone +1 ••• ••• 4567 · Zip 787•• · Active conversations 1 · Records since 2026-01-12`) · `Delete my data` (danger sm → confirm `Delete permanently? This removes your conversation history and contact info from our systems within 30 days.` + `Yes, delete`) · `Opt me out of all texts` (danger sm → `You will not receive further texts to your number.` + `Opt me out`). · `Retention` — `Conversation records are kept 18 months, then rolled up to anonymous aggregates. Payment records are kept for tax purposes.` · `Contact` — `hello@t2bengine.com`.

## 3.7 `sms-optin.html`
4 cards (2×2 ≥768px): `What you'll get` — `Estimate updates, scheduling confirmations, replies to your questions, and occasional offers from the contractor you contacted.` · `How often` — `Only while you have an open conversation: typically 0–3 texts per week. Nothing when there's no conversation.` · `Msg & data rates may apply` — `Standard carrier rates apply. You can opt out at any time.` · `Reply STOP to opt out` — `Send STOP to any text to be removed immediately — no more messages, ever. Reply HELP for help.` Bottom: `You're in control — silence is always a reply away.` + `Go back` (btn-secondary).

## 3.8 `auth/index.html`
Card centered, max 420px. **Step 1 — identify**: h2 `Sign in to T2B` / `Create your account` (toggle at bottom switches mode) · `Email` · `Password` (show/hide toggle) · `Sign in` or `Create account — 5 free credits` (btn-primary full) · mono 12px `Continue with ← email verification only` (NO third-party auth buttons) · inline errors per field · banner `Sign-in failed — check your email and password.` **Step 2 — OTP**: sub `We texted a 6-digit code to +1 (555) 123-4567.` + 6 boxes 56×68 (`--font-mono` 24px, `inputmode="numeric"`, `autocomplete="one-time-code"` on the first, `aria-label="Digit N of 6"`): auto-advance on input, backspace-from-empty moves back, paste fills all; focus box = emerald border + glow. `Send code again in 30s` (disabled mono countdown, 1s ticks) → `Resend code` (btn-outline sm). `Verify` (btn-primary full, loading `Verifying…`). Error: boxes error-bordered + `Wrong or expired code — try again` + 300ms horizontal shake (3 iterations; off under reduced-motion). Success → /app/ + toast `Verified — welcome!` **Footer line** 11px: `By continuing you agree to receive texts. Msg & data rates may apply. Reply STOP to opt out.` + privacy link.

## 3.9 `404.html`
Branded: h1 `404 — this page moved on.` + `Back home` (btn-primary).

---

# SECTION 4 — PORTAL (`/app/index.html`)

**Onboarding strip** (until all 6 done): 38px bar, container-high bg, 6 segments — icon + 12px label: `Account` `Verified` `Credits` `First unlock` `Test text` `Hot lead`. Done = emerald filled check; current = copper pulsing dot; pending = outline dot. Separators 1px. Fades out 250ms when complete. `GET /api/steps`.

## 4.1 Dashboard tab (default)
First load: 5 skeleton cards; failure: error block + `Try again`. **KPI strip** (1-col mobile / 2-col ≥768 / 5-col ≥1200): label 12px uppercase mono slate → 28px display value + delta badge (`▲ 12%` emerald / `▼ 4%` copper) + 64×24 sparkline (emerald 1.5px) + 12px sub: 1 `Leads in (30d)` — sub `▲ 12% vs prior 30d` · 2 `Unlocked leads` (card-highlight — north star) — sub `Unlock rate 8.2%` · 3 `Median first reply` — `4:32`, color-coded (emerald ≤5:00, copper 5–10, error >10), sub `p90 9:10` · 4 `Cost / unlocked lead` — `$1.02` (emerald; error-red above $1.50), sub `Margin vs $26.60: 96%` · 5 `Credits left` — `4`, sub `≈ 12 days at current pace` + `Top up` (btn-secondary sm → opens Top-up).

**Funnel card**: `30-day funnel` — 8 steps `Sourcing → Outreach → First reply → Qualified → TG upgrade → Buy intent → Payment → Unlocked`: each node mono 13px label + count 20px + conversion 12px (emerald ≥60%, copper 40–60, error <40) + 32px connector bar. Footnote mono 11px: `41 leads in · unlock rate 8.2% · last 30 days`. Mobile: vertical list.

**Sequence table** (data-table wrapper, existing table styles): `Step` (mono S0–S5, `Re-engage`) · `Leads` · `Step conv %` (with 6px bar cell) · `p50 latency` (mono) · `Cost/lead` (mono) · `Δ vs last month` (emerald `+2pp` / slate `±0` / copper `−1pp`). Best row: 2px emerald left border.

**Spend vs leads** canvas (400×220): weekly bars (msg spend = primary 60% opacity, LLM spend = tertiary 60% opacity) + emerald line = unlocked leads (right axis) + dashed error line at $1.50 labeled `cost/lead threshold`; legend chips; tooltip on hover. Annotation: `Margin 96% — cost per unlocked lead $1.02 vs $26.60 realized`.

**Retention** (only if `retention.total > 4`): `Repurchasing next month 61%` · `3-month cohort 38%` · `6-month 22%` · `Churn 5.6%/mo`.

## 4.2 Pipeline tab
**Toolbar** (sticky under navbar, blurred 85% bg, 12px padding): search (form-input 300px, search icon in, 300ms debounce) · sort select (`Score` default / `Newest` / `Highest engagement`) · filter chips `All` `Hot 70+` `Warm 45–69` `Nurture <45` `Needs review` (copper when active) · right count mono 12px `18 leads`.

**Lead grid**: `repeat(auto-fill, minmax(320px, 1fr))`, 16px gap. Each card (30px radius on hover only if clickable — default radius 12px; hot = emerald left border + hot tint; `needs_review` = copper `Verify` badge; unread = 8px emerald dot top-left):
- Row 1: badges `[HOT]` / `[Needs review]` / `[Flagged]` (slate + warning icon, when `injected:1`) / `[Escalated]` (copper, when `routing:'t1'`) + right mono 11px `12 min ago`
- Row 2: main line 15px, ellipsized: `2,400 sq ft roof · leak now`
- Row 3: score bar + `Score 78` mono emerald + band name 12px (`Hot`)
- Row 4: fact chips `12 yr (85%)` · `~$10–25k` · `weeks`
- Row 5: mono 11px `SMS → Telegram · 6 msgs` + right chips: sequence (`S2 · next in 4h`, copper, when set) · media (camera icon, slate, when `has_media`) · `Enriched` slate badge (when `enriched:1`)
- Row 6: `Unlock ▸ $29.80` (btn-primary sm) — unlocked: `badge-emerald: ✓ Unlocked` + `View` (btn-secondary sm); disputed: dimmed `Disputed` badge, no action.
Sorting/filtering client-side (mock) or server params (real). J/K move card focus, Enter opens, Esc closes. **Empty after filters**: `No leads match` + `Clear filters`. **Truly empty**: `Run outreach or import a CSV to see leads here.` + `Import CSV` (btn-outline). **Sandbox notice**: with `?mock=1` or failed fetch — `badge-copper: Sandbox data` fixed bottom-left + one toast `Running on sandbox data — connect the backend for real numbers.`

## 4.3 Thread detail (drawer)
≥1024px: right drawer, min(640px, 92vw), backdrop per modal. Below: full-screen sheet from bottom (translateY 100%→0, 250ms), 44×4px drag handle, close × 44px. Header: back arrow (44px, `aria-label="Back to pipeline"`) + status/band/review badges + right `Export` (outline sm, download icon → .txt Blob) · `Dispute` (btn-danger sm). Two panes ≥1024px (left 58% conversation, right 42% summary); mobile: conversation, then `<details>` `Lead summary` (open default).

**Conversation** (`role="log"`): bubbles per §1 rules; AI meta `✓ replied in 3s · deepseek-v4-flash · conf 0.92`; media bubbles per §1; quick-reply chips after the LAST AI bubble: `Book inspection` · `Price estimate` · `Insurance claim?` · `Follow up in 3 days` — clicking fills the composer, never auto-sends. Composer (sticky bottom, safe-area inset): input + `Send` (btn-primary sm); Enter sends, Shift+Enter newline; optimistic bubble with skeleton, replaced 200ms later by the real reply (mock canned reply: `Got it — checking with a licensed roofer in your area for a window this week.`). Left of input: attach button (44px, camera icon, `aria-label="Attach a photo or voice note"`) — real: multipart POST `/api/leads/<id>/media`; mock: inserts homeowner media bubble `photo_024.jpg · gemini-3.1-flash-lite · 1.1s` after 1.2s, then the AI meta reply `✓ replied in 6s · saw photo · gemini-3.1-flash-lite` (`target:`).

**Banners** (target-state): injection — when any message has `injected:1`, full-width banner above conversation, error border, warning icon: `Suspected prompt injection in this conversation — the AI ignored the instruction and flagged the text.` + `Review` (outline sm → raw mode). Escalation — `routing:'t1'`: banner `Handoff pending — this one is yours now` + `Mark handled` (btn-primary sm) + `Back to AI` (btn-outline sm); `t2` shows `badge-slate: Escalated` only.

**Summary pane**: `Facts` chips (with confidences, `~` copper under 70%) · `Score breakdown` rows — `Project size 15/20 — "whole roof 2400"` (mono numbers + 13px body + 12px slate italic evidence in quotes) + footer mono 11px `computed 14:05 · rubric v2 · score_version` · `Sequence` row when set: mono 12px `S2 · re-engage · next step in 4h` + `badge-emerald: paused — homeowner replied` (stop-on-reply) or `badge-slate: awaiting window` (quiet hours); complete: `badge-emerald: sequence complete` · `Timeline` mono 11px: `first contact 14:02 · last reply 14:11 · source: SMS invite · channel: Telegram` · **Contact block**: locked — lock icon + `+1 ••• ••• ••••` mono 16px + masked address + `Unlock ▸ $29.80` (btn-primary) → unlock modal. Unlocked — full contact + `Call` (tel:) · `SMS` (sms:) · `Copy` (clipboard, toast `Phone copied`) · **Action row**: `Hot` · `Archive` · `Delete` (btn-outline sm; `Delete this lead permanently?` + `Delete` btn-danger).

**Raw transcript mode** (auto for `needs_review:1`, or clicking the `Verify` badge): whole conversation pane in `--font-mono` 13px; evidence substrings emerald-underlined in AI bubbles; slots with empty evidence get copper `⚠ no evidence` inline; top banner: `Human review — check the highlighted quotes against the transcript.` + `Mark verified` (btn-primary sm → badge clears + toast `Marked verified`) + `Not a lead` (btn-outline sm → status `Lost`).

## 4.4 Unlock modal — 7 states (one dialog, aria-labelledby its heading, × closes except D)
- **A Locked** (default): fact chips + `Score 78 · Hot` + mono 12px `1 credit · $29.80 at Starter rates` + `Unlock for 1 credit` (btn-primary full) / `Cancel` (btn-outline full)
- **B Confirm**: `Your balance: 5 credits → 4 after this unlock` (mono 14px, balance box container-high) + `Confirm unlock` (btn-primary full) / `Cancel`
- **C Insufficient**: `You're out of credits. Holds are kept for 48h while you top up.` + `Top up now` (btn-primary full → top-up modal) / `Back`
- **D Processing**: 40px spinner + `Unlocking…` + mono 12px `This takes under a second.` — no closes, no Escape, backdrop inert
- **E Success**: 56px emerald ✓ (scale 0.5→1 spring 200ms, min 400ms visible) + `Lead unlocked` + revealed contact (`Call`/`SMS`/`Copy`) + `View contact` (btn-primary full, closes + scrolls to contact) / `Done` (btn-outline full)
- **F Error**: `Something went wrong unlocking. No credit was charged.` + `Try again` / `Cancel`
- **G Already unlocked**: `Already unlocked — view contact` + `View contact` (btn-primary full)

After E: card flips to `✓ Unlocked` + toast `1 credit used · 4 left`.

## 4.5 Top-up modal
From credits chip / KPI card / state C. Two compact pack rows: `Starter — 5 credits · $149 · $29.80/credit` + `Buy Starter` (btn-secondary sm) · `Pro — 15 credits · $399 · $26.60/credit · Save 11%` (badge-slate) + `Buy Pro` (btn-primary sm). Buy → `Redirecting to secure checkout…` (spinner, no close) → PaymentLink in a NEW tab → `Awaiting payment…` (spinner + mono 12px `Stripe confirms in seconds — credits land the moment the webhook hits.`) + poll `/api/config` every 3s (`target:` webhook fulfillment) → credits up = `Credits added ✓ +5` + `Your balance: 9 credits` + `Done` (btn-primary) (mock: 1.6s → toast `+5 credits added`). 90s without change: `Still waiting?` + `Finish later` (btn-outline sm) — never stuck in a spinner. Footer mono 12px: `Credits never expire · 1 credit = 1 unlocked lead`.

## 4.6 Dispute flow
Inline expansion (not a modal): `Why are you disputing this lead?` — chips/radio: `Bad contact info` · `Not my lead / wrong area` · `Already had this customer` · `Unresponsive` · `Other` + `Details (optional)` textarea + `Submit dispute` (btn-danger) / `Cancel`. Success: card → dimmed `Disputed` + toast `Refunded 1 credit`. Error banner: `Couldn't submit — try again.`

## 4.7 Settings (accordions)
1 `Account` — email (readonly) · `Change password` (outline sm → 3 fields) · `Change phone` (re-verify via OTP flow) · `Sign out everywhere` (danger sm + confirm).
2 `Notifications` — toggles `Instant ping on Hot leads` (ON) · `Daily digest — Mon 8am` (ON) · `Weekly report — Sun` (ON) · channel chips `Telegram` (selected) `SMS` `Email` (min 1) · changes → toast `Saved`.
3 `Quiet hours` — static info card (compliance, no toggle): shield icon + `We never text leads outside 9am–8pm in their local time zone. Sunday texts start at noon (Texas SB 140). Not configurable — it's how we stay compliant.`
4 `Data & privacy` — the three privacy.html actions; after opt-out: permanent copper banner in portal `You are opted out. No more texts to +1 ••• ••• 4567.` + `Undo` (outline sm, 24h only).
5 `Billing & credits` (`target:` from `/api/billing`) — current pack chip (`Starter · 5 credits · $149`) + ledger table `Date` (mono) · `Event` · `Δ credits` (`−1` copper, `+15` emerald, refund `+1` emerald) · `$` (mono), sample rows: `2026-08-28 · Buy Pro Pack · +15 · −$399` · `2026-08-30 · Unlock L-1042 · −1 · $29.80` · `2026-09-01 · Dispute refund L-1011 · +1 · $0` · `2026-09-02 · Bonus — first unlock · +1 · $0` + `Credits never expire. Disputes refund credits, not cash.` + `Download CSV` (outline sm).
6 `Danger zone` — `Deactivate account` (danger sm → `Deactivate? Your credits and leads will be deleted after 30 days.` + `Yes, deactivate`).

---

# SECTION 5 — GLOBAL BEHAVIORS (all pages)

Loading/empty/error per §1 components — async regions render matching skeletons first, never blank, never a full-page spinner. Offline: toast `You're offline — changes will fail.` / `Back online.` + auto-retry last fetch. 401 → redirect `/auth/?next=<current>` + toast `Session expired — sign in again.` 402 → open unlock modal state C. Mock mode: `?mock=1` or fetch failure → sandbox badge + one toast. Keyboard: J/K/Enter/Esc in pipeline; Enter submits forms; Esc closes modals except processing/redirect; focus never trapped outside an open modal. Clipboard: `navigator.clipboard` + `Copy failed` fallback. A11y: visible `:focus-visible` on all interactive elements; 44px targets on mobile; icon buttons get `aria-label`; every input a visible label; toasts and appended chat are `aria-live`; modal focus trap and focus restore. Motion: only fast/normal token durations; reduced-motion zeroes everything and disables pulse/spin/shake.

---

# SECTION 6 — API CONTRACT (this IS the target backend)

`assets/api.js` exposes `api.get/post/put/del` returning parsed JSON; on `!ok` throw `{code, message}`; on network error OR `?mock=1` return the mock map. The dead demo endpoints (hardcoded KPI cards, fake counters) are not in this contract — never code them.

| Endpoint | Returns (key fields) |
|---|---|
| `GET /api/config` | `unlock_price: 29.80`, `packs[]` (starter 5/$149/$29.80, pro 15/$399/$26.60), `free_credits: 5`, `first_unlock_free: 1`, `variant: 'A'` (fallback experiment), `quiet_hours: '09:00–20:00 local'` |
| `GET /api/experiments?key=` | `{key, variant, enrolled}` (SQLite-served, `target:`) |
| `GET /api/metrics` | `leads_in` + delta, `unlocked`, `unlock_rate`, `reply_p50/p90` (seconds), `cost_per_unlock`, `margin_pct`, `credits`, `credits_days`, `spark[]`, `funnel[]` (label/n/pct ×8 — Sourcing, Outreach, First reply, Qualified, TG upgrade, Buy intent, Payment, Unlocked), `sequences[]` (S0–S5 + Re-engage: leads, conv, p50, cost, delta — note S0 keeps from 100), `spend[]` (week, msg, llm, unlocked), `retention{repurchase, m3, m6, churn, total}` |
| `GET /api/leads` | `leads[]` — each: `id`, `score`, `band` (hot/warm/nurture), `status` (new/qualified/unlocked/lost/disputed), `is_unlocked`, `needs_review`, `injected`, `routing` ('t0'|'t1'|'t2'), `enriched`, `sequence` ('S2' | null), `has_media`, `is_sample`, `unread`, `recency_min`, `facts` (one-line), `facts_chips[]` {label, conf}, `channel`, `msg_count`, `quality_score`. Mock covers: 2 hot unread, 2 hot read (one `needs_review`), 1 unlocked, 1 disputed, 1 warm, 1 nurture, 1 sample, 2 new, 1 injected+media, 1 `routing:'t1'`, 1 in `S2`, 1 enriched. |
| `GET /api/leads/<id>` | plus `score_json` {factors[] {signal, points, max, evidence}, computed, rubric: 'v2'}, `slots` {sqft/roof_age/leak_now/budget_band/timeline each {value, conf}}, `thread[]` {dir, body, ms, tier: 'deepseek-v4-flash' | 'gemini-3.1-flash-lite', conf} plus media entries {media: {type, name, via, note}} and `injected:1` flags, `contact` {locked, phone, address, email}, `timeline` {first, last, source, channel} |
| `POST /api/leads/<id>/unlock` | `{ok, credits_left, contact}` — errors: 409 `ALREADY_UNLOCKED` (→ state G), 402 `CREDITS_EXHAUSTED` (→ state C) |
| `POST /api/leads/<id>/dispute` | `{reason, note}` → `{ok, refunded: 1}` |
| `POST /api/leads/<id>/action` | `{action: hot|archive|delete}` → `{ok}` |
| `POST /api/leads/<id>/verify` · `/media` | `{ok}` · multipart upload, returns media entry |
| `GET /api/billing` | `{pack, balance, transactions[] {date, event, delta, usd}}` |
| `POST /api/buy/credits` | `{pack}` → `{ok, url}` (Stripe PaymentLink, new tab) |
| `POST /api/auth/request-otp` · `/verify-otp` | `{phone}` → `{ok, resend_in: 30}` · `{code}` → `{ok}` or `{error: {code: 'BAD_CODE'}}` |
| `POST /api/consumer/estimate` | `{ok, ai_reply_ms}` (target: the AI replies in <5s) |
| `GET /api/steps` | `steps[] {id, done}` × 6 (account, verified, credits, unlock, text, hot) |
| `POST /api/contact` · `/privacy/lookup` · `/privacy/delete` · `/auth/optout` | `{ok}` · masked record · `{ok}` · `{ok}` |

Mock must include a canned AI reply, a mocked consumer submission, and enough lead variety that every badge/filter/state in §4 is reachable by clicking.

---

# SECTION 7 — FILES, ORDER, ACCEPTANCE

Deliver in this order: `assets/styles.css` (tokens + all §1 components), `assets/api.js` (three-mode client + mock map), `assets/logo.svg` (abstract chevron-rows mark, emerald, no text), `index.html`, `how-it-works.html`, `pricing.html`, `contact.html`, `consumer.html`, `privacy.html`, `sms-optin.html`, `404.html`, `auth/index.html`, `app/index.html`, `assets/charts.js`. Reuse the `?mock=1` convention; every page above must render complete with no backend.

Acceptance checklist (verify before handback):
1. Every page renders fully with no backend; zero console errors in any state.
2. Zero human/photo imagery, zero emoji in UI, zero image files in the deliverable.
3. Unlock modal: walk A→B→D→E in mock; force C (credits 0), F (throw), G (unlocked lead) — all 7 states render.
4. Pipeline: sort, filter, search, J/K/Enter/Esc, unread dots, hot/review/flagged/escalated badges.
5. Thread: evidence-highlight mode on the `needs_review` lead, quick-chips fill composer, optimistic bubble → canned reply, media bubble flow.
6. Injection banner, escalation banner, sequence chip (`S2 · paused — homeowner replied`), Billing ledger, Top-up `Awaiting payment…` → `Credits added ✓` — each verified in mock.
7. Modals trap focus, focus-visible everywhere, inputs labeled.
8. 390px viewport: no horizontal page scroll; drawer builds as bottom sheet; toolbar/strip usable.
9. Pricing: two packs; ROI math correct (leads × winrate × job value, live); variant B from param XOR attribute XOR experiments API.
10. Every quoted copy string appears verbatim.
11. Portal numbers payload-driven — no hardcoded KPIs (the old 18 / 78.5 / $145k / 24 figures appear nowhere in the build).
12. `styles.css` carries the §1 tokens exactly (token names and values above are final — the integration diffs them against `frontend/assets/styles.css`).
