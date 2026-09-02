# T2B ENGINE — FOLLOW-UP: FIX, COMPLETE & ASSEMBLE (v2)

You already generated these screens for T2B Engine: **T2B Engine Landing**, **T2B Engine Pricing**, **T2B Engine Get Estimate**, **T2B Portal Dashboard**, **T2B Portal Pipeline**, plus the logo and the abstract-geometric avatar, and the `Technical Industrial Engine` design-token document. That's a good start — keep the visual language you built (dark Material-style surfaces, the Space Grotesk/Inter/JetBrains Mono system, the unit-based spacing, the component classes). **Do not restart the design.** Now fix the below, generate everything that's missing, and assemble all of it into one complete, working, multi-page site.

The original spec is `design_prompt.md` (the file you received). Everything below overrides or adds to it. Where this document and the original spec disagree, **this document wins**. The Hard Bans still apply in full: no image generation of any kind, no humans/stock/AI people, no emoji, no invented colors, copy is final, dark theme only.

---

## PART A — PRICING MODEL: replace the one-time packs entirely

You built the pricing page with the OLD model ($149 / $399 packs). Delete it. **New model:**

- 1 credit = 1 unlocked lead (the unlock mechanic stays).
- **Free trial: 7 days, 3 credits, no card required.** Nothing charges at the end — the account just stops unlocking until a plan is picked.
- **Starter — $5/mo — 3 credits** ($1.67 per lead) · **Growth — $15/mo — 10 credits** ($1.50 per lead, **Most popular**) · **Pro — $50/mo — 40 credits** ($1.25 per lead).
- Every plan includes ALL AI features (instant replies, qualification with evidence, scoring, sequences, dispute credit). Plan credits reset monthly, no rollover. Upgrades instant, downgrades at renewal, cancel anytime.

**Banned strings anywhere in the output:** `29.80` · `$149` · `$399` · `26.60` · `Starter Pack` · `Pro Pack` · `Claim Starter` · `credits never expire` · `Top up` (button label). Grep at the end.

**Pricing page** (replace the pack cards): H1 `Simple monthly plans. Zero-risk trial.` Sub: `All plans include the same AI: instant replies, qualification with evidence, scoring, and sequences. The only difference is how many leads you can unlock.` Badge: `1 week free trial — no card required` (emerald). Then, in order:
1. **Trial card** (emerald-highlight, full width): `badge-emerald: Free trial` · h2 `Try everything free for 7 days.` · body `Every plan feature, 3 free credits, no card required. When the week ends nothing charges — your plan simply stops until you pick one.` · CTA `Start free trial` (primary, large).
2. **Three plan cards** (3-col ≥1024px, stack on mobile; center = highlighted + `badge-emerald: Most popular`): each has plan name, `$5`/`$15`/`$50` in 48px display font + `/ month`, emerald mono `3 credits/mo · $1.67 per lead` (etc.), ✓ list (`Every AI feature included` · `N unlocked leads / month` · `Instant SMS + Telegram reply` · `3-day dispute credit`; Pro adds `Priority hot-lead alerts`), CTA `Choose $5/mo` / `Choose $15/mo` / `Choose $50/mo`.
3. Mono 12px under cards: `Credits reset each month. Upgrade instantly, downgrade at renewal. Cancel anytime — no contracts, no platform fees.`
4. **Comparison strip** — first column (T2B Engine): `From $5/mo — as low as $1.25 per lead` · `Exclusive — the lead is yours` · `AI reply <5s + full transcript` · `Dispute credit in 3 days`. Angi/Thumbtack columns stay as built.
5. **ROI calculator** — add a `Plan` select (Trial/Starter/Growth/Pro). `Your cost` = plan price (/mo); Trial shows `$0 — free for 7 days (3 credits)`; if `Leads / month` exceeds the plan's credits add note `This plan covers N leads/mo — pick the next tier up, or contact us for bulk.` Formula and styling unchanged.
6. **A/B** — keep your variant mechanism (URL param → data-variant → API). Variant B now changes ONE line: trial body becomes `Try everything free for 14 days.`

**Landing page** — swap these strings: hero sub `Plans from $5/mo — first week free, no card required. Reply STOP anytime.` · trust band 4th stat `from $5/mo` / `plans — first week free` · final CTA button `Start your free week` · locked-lead strip button `Unlock ▸ 1 credit` (delete `$29.80`).

---

## PART B — COPY AUDIT: restore the spec copy verbatim

You paraphrased the copy. The quoted strings in `design_prompt.md` are final marketing copy — replace your paraphrases with these, exactly:
- H1: `Turn Inbound Inquiries Into` + emerald `Signed Roofing Contracts` + ` — Automatically.`
- Problem strip h2: `Roofing leads die in the first 5 minutes.` (not "The analog roofing funnel is broken") — cards: `5-minute rule` / `Shared leads are junk` / `Missed texts are lost money` with their bodies from the spec's section 3.1.
- Steps heading: `The AI does the first 5 minutes. You do the close.` — steps `01 · Lead texts you` / `02 · AI qualifies it` / `03 · You unlock the good ones` (not "Lead Texts You / AI Qualifies It / Unlock & Close").
- **Missing from your landing — add, in this order:** eyebrow badge `● AI estimator replies in under 5 seconds — live now`, the trust band (4 stats), the **Live funnel card** (7 rows with the exact messages and `+2s / +3s / +2s / +4s / +1s / +1s / +0s` latencies, header `Autonomous SMS → Telegram Conversion Engine`, footer `badge-emerald: Live demo`), the **demo thread** card (the 4 exact messages + reply chips + fact chips + `Score 78` + score bar + locked-contact strip + caption `Sample data. Every number here is what a real conversation produces.`), social proof line, and the final CTA band (`Run your first conversation tonight.`).
- Do one final line-by-line pass over every heading, button, and body string against the spec. Any deviation = fix it. This applies to ALL pages, including the portal.

---

## PART C — STACK FIXES (hard requirements)

1. **Remove `https://cdn.tailwindcss.com` from every page** — no runtime CDNs, the spec bans them. Convert all pages to plain CSS using your existing token system (`technical_industrial_engine` tokens + component classes), output as ONE shared `assets/styles.css` (no per-page inline copies beyond a single `<style>` if strictly needed). Keep the build identical visually.
2. **Remove the `Material Symbols Outlined` font** — replace every icon with inline SVG (24px viewBox, stroke 1.5–2, `currentColor`, `aria-hidden="true"`). Allowed set: check, x, lock, unlock, phone, message-circle, clock, calendar, chart-line, bar-chart, arrow-right, arrow-left, search, settings, shield, mail, file, trash, refresh, plus, minus, chevron-down, home, download, copy, warning-triangle, star, credit-card, zap, users, map-pin, camera, play, send.
3. **The logo and avatar `https://lh3.googleusercontent.com/aida-public/...` URLs must go** — those are hosted images that will break. Replace the logo with an inline SVG mark (abstract 3-row chevron/shingle mark, emerald `#41e575` on a rounded dark square) + "T2B" wordmark in Space Grotesk 700. Replace the profile avatar with initials-in-circle (e.g. `MC`) — surface-container-highest circle, 1px outline, 14px/600 initials — keep the abstract-geometric avatar only as a fallback data-URI if you must keep an image at all, but no externally hosted images anywhere.
4. **Pin the token drift:** your design doc drifted from the spec's palette — set `primary: #b5c9d8`, `secondary: #41e575`, `tertiary: #e3c0a4` (your `#d1e5f4` / `#3de273` / `#ffdcc1` are off; containers and surface shades stay as-is).
5. **Interactivity:** replace the 2 `innerHTML` usages in the estimate page with safe DOM building (`createElement`/`textContent`). No inline `onclick` — delegated listeners with `data-action`/`data-id` attributes only.

---

## PART D — GENERATE THE MISSING PAGES (same design language)

1. **`how-it-works.html`** — h1 `Set up in 5 minutes. Close more in your first week.` + the 6 steps (Register / Verify your phone / See 3 sample leads / Unlock your first lead — free / Test notification / First hot lead) with the spec's copy, the `What the AI asks` card (Q1–Q4 with the 4 questions and why-notes), `What you get per lead` (6 tiles: Instant reply / Full transcript / Score 0–100 / Evidence quotes / Hot-Warm-Nurture / One-click unlock), FAQ accordion (6 questions with the spec answers + the two new ones: `What if I run out of credits?` → `Upgrade to the next plan instantly — or wait; credits reset at your next billing month.` · `Do unused credits roll over?` → `No — credits reset monthly. That's what keeps it at $5/mo.`), CTA `See plans`.
2. **`contact.html`** — h1 `Talk to us.` + route chooser (`I'm a contractor — sell me leads` with chips `pricing · API · multi-location` vs `I'm a homeowner — I need my roof fixed` linking to consumer.html) + form (Name/Company/Work email/Phone optional/Message + `Send message`) + success/error states + 11px disclosure line (spec's exact wording).
3. **`privacy.html`** — single column article: What we collect / How we use it / Your rights (3 rows with button + confirm modal copy per spec) / Retention / Contact.
4. **`sms-optin.html`** — 4 cards per spec (`What you'll get` / `How often` / `Msg & data rates may apply` / `Reply STOP to opt out`) + `You're in control — silence is always a reply away.` + `Go back`.
5. **`404.html`** — h1 `404 — this page moved on.` + `Back home`.
6. **`auth/index.html`** — email+password card (mode toggle `Sign in to T2B` / `Create your account`, button `Sign in` / `Start your 1-week free trial`, no third-party auth buttons) → OTP step: `We texted a 6-digit code to +1 (555) 123-4567.`, six 56×68 mono boxes (auto-advance, backspace-back, paste-fills, emerald focus), `Send code again in 30s` countdown → `Resend code`, `Verify / Verifying…`, error shake + `Wrong or expired code — try again`, success toast `Verified — welcome!` + `Trial started — 3 credits loaded`.
7. **`consumer.html`** — your `Get Estimate` page becomes this file. Then fix it to spec: add the trust bar (`Licensed & insured roofers in your area` / mono `Lic. #TX-XXXXXX` / `★ 4.8 (326 reviews)`), make the form 3 steps (options → roof size/age/photo dropzone → name/phone/ZIP with the exact fields and the pre-checked consent line), always-visible transparency card, insurance-claim callout, submit success with the emerald mono line `AI reply dispatched in 3.8s · transcript saved` (rendered from `{ai_reply_ms}`, mock 3800), and the mock replay of the demo thread. Progress dots per spec.

---

## PART E — PORTAL: ASSEMBLE THE REAL APP (your two screens are only a start)

Keep your dashboard + pipeline visual style; wire them into a real portal with shared shell. Build:

1. **Shell** — portal navbar: tabs `Pipeline · Dashboard · Settings` (active = emerald underline), right side **credits chip** (pill: status dot + `4 credits` + chevron) + `Sign out`. Below the navbar: **onboarding strip** (6 steps: Account/Verified/Credits/First unlock/Test text/Hot lead — emerald check done, copper pulsing dot current) and, while `/api/billing` says `in_trial: true`, a copper **trial banner** (`badge-copper: TRIAL` + `4 days left · 3 credits` + `Upgrade to keep unlocking` + `No card · no charge when it ends`).
2. **Dashboard** — the 5 KPI cards from your build must render from the API (`Leads in (30d)` / `Unlocked leads` / `Median first reply` / `Cost / unlocked lead` / `Credits left` with sub `renews Sep 28 · 10 credits` + `Change plan` button), then **funnel card** (8 steps Sourcing → Outreach → First reply → Qualified → TG upgrade → Buy intent → Payment → Unlocked with counts + conversion %), **sequence table** (S0–S5 + Re-engage: Leads / Step conv % / p50 latency / Cost/lead / Δ vs last month), **spend vs leads chart** (weekly bars msg+LLM, emerald line = unlocks, dashed threshold at $1.50), **retention** row. Every number from the payload — replace anything hardcoded.
3. **Pipeline** — toolbar (search + sort + filter chips `All / Hot 70+ / Warm 45–69 / Nurture <45 / Needs review` + count), lead cards with all badges (`HOT`, `Needs review`, `Flagged`, `Escalated`, `Enriched`), score bar, fact chips, sequence chip (`S2 · next in 4h`), media chip, `Unlock ▸ 1 credit` / `✓ Unlocked` / `Disputed`, empty and error states, J/K/Enter/Esc keys.
4. **Thread drawer** — opens from a card; ≥1024px side drawer (left 58% conversation / right 42% summary), mobile bottom sheet. Conversation: bubbles per spec (homeowner right, AI left, meta lines `✓ replied in 3s · deepseek-v4-flash · conf 0.92`), media bubbles (photo ≤160px, voice note with play + progress, video), quick-reply chips that fill the composer (`Book inspection` / `Price estimate` / `Insurance claim?` / `Follow up in 3 days`), composer with send + attach (camera icon) and optimistic bubble → reply. Summary: fact chips with confidence, score breakdown with evidence quotes (`Project size 15/20 — "whole roof 2400"`), sequence row (`S2 · re-engage · next step in 4h` + `badge-emerald: paused — homeowner replied`), contact block (locked: `+1 ••• ••• ••••` + unlock button; unlocked: phone/address + Call/SMS/Copy), action row (Hot/Archive/Delete). Banner variants: injection (`Suspected prompt injection in this conversation — the AI ignored the instruction and flagged the text.` + `Review`) and escalation (`Handoff pending — this one is yours now` + `Mark handled`/`Back to AI`). Raw transcript mode for `needs_review` leads (mono 13px, evidence underlined, `⚠ no evidence`, `Mark verified` / `Not a lead`).
5. **Unlock modal — 7 states**: Locked (fact chips + `1 credit · your plan gives you 3/mo` + `Unlock for 1 credit`) → Confirm (balance box `Your balance: 4 credits → 3 after this unlock`) → Insufficient (`You're out of credits for this month.` + `Pick a bigger plan — or credits reset on <renew date>.` + `Upgrade plan`) → Processing (spinner, no close) → Success (✓, revealed contact, `View contact`/`Done`) → Error (`Something went wrong unlocking. No credit was charged.` + `Try again`) → Already unlocked. All close/backdrop rules per spec (no closes during processing).
6. **Plan modal** (replaces "top-up"): current plan card + 3 rows (`Starter — $5/mo · 3 credits` / `Growth — $15/mo · 10 credits · Most popular` / `Pro — $50/mo · 40 credits`) + `Switch to this plan` → `Opening checkout…` → new tab → `Awaiting confirmation…` (poll every 3s) → `Plan updated ✓`; 90s fallback `Still waiting?` + `Finish later`. Mock: 1.6s → toast `Plan updated to Growth`.
7. **Dispute** — inline expansion, 5 reason chips + details + `Submit dispute` → dimmed `Disputed` + toast `Refunded 1 credit`.
8. **Settings** — accordions per spec: Account / Notifications (toggles + channel chips) / Quiet hours (static compliance card) / Data & privacy (3 actions + optout banner) / `Plan & billing` (plan chip + ledger `Date · Event · Δ credits · $` with rows `Trial started +3 $0` / `Unlock L-1042 −1 —` / `Plan change to Growth +10 −$15` / `Renewal +10 −$15` + `Change plan` / `Manage in Stripe` / `Download CSV`) / Danger zone (deactivate + confirm).

---

## PART F — ASSEMBLE AS ONE APP + ACCEPTANCE

Produce this file tree (all share `assets/`):
`index.html` · `pricing.html` · `how-it-works.html` · `consumer.html` · `contact.html` · `privacy.html` · `sms-optin.html` · `404.html` · `auth/index.html` · `app/index.html` (portal with Dashboard/Pipeline/Settings as client-side tabs or separate routes) · `assets/styles.css` · `assets/api.js` · `assets/app.js` · `assets/charts.js` · `assets/logo.svg`.

Every page must link to every other page via a working navbar/footer (your current pages have no internal links at all). The portal's data comes from `assets/api.js` with `?mock=1` (default) — wire the mock map with the endpoints from the spec's Section 6 (`/api/config` with `plans[]` + `trial`, `/api/metrics`, `/api/leads`, `/api/leads/<id>` with thread+score_json+contact, `/api/billing` with a trial variant, `/api/billing/change-plan`, `/api/steps`, `/api/experiments`) and enough lead variety that every badge, state, and modal is reachable. No hardcoded numbers in the portal — every KPI/funnel/sequence/credit figure renders from payloads.

**Acceptance — verify before you're done:**
1. Grep the whole project: none of `29.80`, `$149`, `$399`, `26.60`, `Starter Pack`, `Pro Pack`, `credits never expire` (case-insensitive).
2. Grep for `cdn.tailwindcss.com`, `Material Symbols`, `lh3.googleusercontent` — zero matches.
3. Zero image files referenced on any page; zero `<img>` tags remain.
4. Every page from Part D exists; every page reachable from the navbar.
5. Unlock modal: all 7 states reachable in mock (force insufficient by draining credits). Plan modal works and updates the KPI + banner state.
6. Portal numbers change when the mock payload changes (prove it by editing one mock value).
7. Copy matches the spec strings verbatim (Part B pass).
8. No horizontal page scroll at 390px; modals become bottom sheets; all targets ≥44px.
9. Nothing else about the visual design changed — you fixed and extended, not redesigned.
