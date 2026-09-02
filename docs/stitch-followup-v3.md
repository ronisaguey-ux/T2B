# T2B ENGINE — FINAL ROUND: FIX THE VIOLATIONS & ASSEMBLE THE APP (v3)

This is the LAST round. You did well on round 2 — the pricing rewrite, the token pinning, the new pages (auth, contact, estimate, how-it-works, legal, landing, pricing, dashboard, pipeline), and the verbatim copy are all confirmed good. **Do not redesign anything, do not touch: the pricing model, the design tokens, the copy, the layouts, the dark theme.** Everything below is either (a) a spec violation you left standing, or (b) work you never delivered. Fix it all, then run the acceptance checks and paste your grep outputs.

The spec (design_prompt.md) RULE 0 line 1 is not optional: *"no frameworks, no build step, no npm, no content from any external CDN. Everything local."* Your current pages violate it on every screen.

---

## 1. STACK VIOLATIONS — fix in ALL `_v2` pages (verified, file by file)

I extracted your bundle and grepped it. Every single `_v2` page still contains all three violations:

| File | cdn.tailwindcss.com | Material Symbols font | lh3.googleapis image(s) |
|---|---|---|---|
| t2b_engine_landing_v2 | YES | YES | 3 |
| t2b_engine_pricing_v2 | YES | YES | 2 |
| t2b_engine_estimate_v2 | YES | YES | 2 |
| t2b_engine_how_it_works_v2 | YES | YES | 2 |
| t2b_engine_auth_v2 | YES | YES | 0 (font only) |
| t2b_engine_contact_v2 | YES | YES | 3 |
| t2b_engine_legal_v2 | YES | YES | 2 |
| t2b_portal_dashboard_v2 | YES | YES | 1 |
| t2b_portal_pipeline_v2 | YES | YES | 1 |

Fix, in this order:

1. **Delete the `<script src="https://cdn.tailwindcss.com">` tag from every page.** Your pages use Tailwind utility classes. Compile them: for each page, take every class you used and emit the exact CSS rules those classes generate, into ONE file `assets/styles.css` (plus your existing custom classes like `text-headline-h1`, `bg-surface-container-lowest` — merge them all into styles.css, organized with comments `/* ---- t2b_engine_landing ---- */` per page section). Then every page replaces the CDN tag with a single `<link rel="stylesheet" href="assets/styles.css">`. If a rule is used by more than one page, define it once. The pages must render identically with the CDN removed — that's the test.
2. **Delete the `Material Symbols Outlined` stylesheet link and every `<span class="material-symbols-outlined">` use.** Replace each icon with an inline `<svg>` (24×24 viewBox, stroke 1.5–2, `fill="none"`, `stroke="currentColor"`, `aria-hidden="true"`). Allowed icon set only: check, x, lock, unlock, phone, message-circle, clock, calendar, chart-line, bar-chart, arrow-right, arrow-left, search, settings, shield, mail, file, trash, refresh, plus, minus, chevron-down, home, download, copy, warning-triangle, star, credit-card, zap, users, map-pin, camera, play, send.
3. **Delete every `https://lh3.googleusercontent.com/aida-public/...` `<img>` tag** (I counted 15 across your pages — the avatar and logo hosted URLs). Replace:
   - The **logo** (hero, navbar, footer) with the inline SVG mark you designed: abstract 3-row chevron/shingle mark in emerald `#41e575` on a rounded dark square + `T2B` wordmark in Space Grotesk 700. Also write it as `assets/logo.svg`.
   - The **profile avatar** with initials-in-circle: `<span class="avatar">MC</span>` — 40px circle, `background: var(--color-surface-container-highest)`, 1px outline `var(--color-outline-variant)`, 14px/600 initials, `text-transform: uppercase`.
4. **Result: zero `https://` references in every page except the Google Fonts stylesheet** (fonts.googleapis.com/gstatic for Inter/Space Grotesk/JetBrains Mono — keep those). Everything else — CSS, JS, images — must be local files in `assets/`.

## 2. THE SHARED APP LAYER — you never delivered it (the biggest miss)

Your output has **no `assets/` directory at all**, and the spec's first line requires: *"the site must be fully usable with no backend: all data flows through `assets/api.js` in three modes — `?mock=1` (default), real (same-origin `/api/...`), fallback-to-mock on network error."* Build:

1. **`assets/api.js`** — one exported function `api(path, options)` that:
   - reads `?mock=1` (default ON) or `?mock=0` from the URL,
   - in mock mode returns from an internal map of the spec's endpoints — `GET /api/config` (`plans[]` starter/growth/pro + `trial {days:7, credits:3, card_required:false}`), `GET /api/metrics`, `GET /api/leads`, `GET /api/leads/<id>` (`thread`, `score_json`, `contact`, `facts[]`), `GET /api/billing` (two variants you can toggle: `in_trial: true, days_left: 4, credits_left: 3, plan: null` and `plan: growth, credits_left: 4, renews_on: 2026-09-28`), `POST /api/billing/change-plan`, `GET /api/steps`, `GET /api/experiments`,
   - real mode fetches the same-origin path with `credentials: 'same-origin'`,
   - falls back to mock on network error or 5xx (never a broken UI — skeletons + empty states are the fallback),
   - plus `api.applyExperiment(key, el)` for the pricing A/B (URL param → `data-variant` → `/api/experiments`, first match wins).
2. **Wire the pages to it.** Portal pages must render every number from `api(...)` payloads — no hardcoded KPIs, funnel counts, credit balances, or lead scores in the HTML. Public pages: the ROI calculator, the estimate submit flow (`{ai_reply_ms: 3800}` → the success line), the auth OTP flow (`POST /api/auth/verify` mock), the contact form, the pricing plan picker. Add realistic mock latency (300–900ms).
3. **`assets/app.js`** — shared behavior: nav active state, modal open/close (Esc, backdrop, focus trap), toast helper, form validation, `disclosure="allow"` shared utils. No per-page copy-paste of the same 200-line helpers.
4. **`assets/charts.js`** — sparkline + bar + funnel renderers used by the dashboard.

## 3. NAVIGATION — current internal links: 1 in the entire project

Every page currently has **zero** links to the other pages (contact has 1). Wire it, on every public page:
- **Navbar:** `T2B` logo (→ `/`) · `Pricing` (→ `/pricing.html`) · `How it works` (→ `/how-it-works.html`) · `Get an estimate` (→ `/consumer.html`) · `Contact` (→ `/contact.html`) · `Sign in` button (→ `/auth/`) — sticky, hamburger ≤768px, active link emerald.
- **Footer column 1:** `Home · Pricing · How it works · Get an estimate · Contact` — **column 2:** `Privacy · Terms · SMS opt-out` (→ `/sms-optin.html`) · `Sign in` — plus the compliance line.
- **Portal shell** (see §4) — tabs + sign out.
- Legal page links back out to /home /privacy actions.

## 4. PORTAL — it's still two static mockups, not an app

Your `t2b_portal_dashboard_v2` is one `h1 "Performance Overview"` screen and `t2b_portal_pipeline_v2` is 15KB with no thread view, no unlock modal, no dispute, no sequence chips, no settings. Build the real portal (same visual language as the two screens you have):

1. **Shell** — navbar: `Pipeline · Dashboard · Settings` tabs (emerald underline on active) + **credits chip** (pill: status dot + `4 credits` + chevron-down → opens plan modal) + `Sign out`. Under it: **onboarding strip** (6 steps: Account ✓ / Verified ✓ / Credits ✓ / First unlock ● / Test text ○ / Hot lead ○ — emerald checks, copper pulsing current, slate upcoming) and, when `/api/billing` says `in_trial`, the copper **trial banner** (`badge-copper: TRIAL` · `4 days left · 3 credits` · `Upgrade to keep unlocking` btn-primary sm · 12px `No card · no charge when it ends`).
2. **Dashboard** — 5 KPI cards rendering from `/api/metrics` (`Leads in (30d)` / `Unlocked leads` card-highlight / `Median first reply` color-coded / `Cost / unlocked lead` emerald ≤$1.50 / `Credits left` + `renews Sep 28 · 10 credits` + `Change plan`) · funnel card (8 stages with counts + conversion %) · sequence table (S0–S5 + Re-engage) · spend-vs-leads chart (weekly bars, emerald line, dashed $1.50 threshold) · retention row. Skeletons on load, error block + `Try again` on failure.
3. **Pipeline** — toolbar (search, sort, filter chips `All / Hot 70+ / Warm 45–69 / Nurture <45 / Needs review`, count) · lead cards with **all** badges (`HOT` emerald, `Needs review` copper, `Flagged`, `Escalated`, `Enriched`) · 10-segment score bar · fact chips · sequence chip (`S2 · next in 4h`) · media chip (photo/voice/video) · `Unlock ▸ 1 credit` / `✓ Unlocked` / `Disputed` · empty + error states · keyboard nav (J/K/Enter/Esc).
4. **Thread drawer** (click a card): ≥1024px split (58% conversation / 42% summary), bottom sheet on mobile. Conversation: homeowner right / AI left bubbles, meta lines (`✓ replied in 3s · deepseek-v4-flash · conf 0.92`), media bubbles (photo ≤160px, voice note with play + progress, video ≤160px), quick-reply chips (`Book inspection` / `Price estimate` / `Insurance claim?` / `Follow up in 3 days`) that fill the composer, composer (send + attach camera) with optimistic bubble → reply. Summary: fact chips with confidence, score breakdown with evidence quotes (`Project size 15/20 — "whole roof 2400"`), sequence row with stop-on-reply badge, contact block (locked: `+1 ••• ••• ••••` + unlock; unlocked: full contact + `Call` / `SMS` / `Copy` → toast `Phone copied`), action row (`Hot` / `Archive` / `Delete` with confirm). Banner variants: injection (`Suspected prompt injection in this conversation — the AI ignored the instruction and flagged the text.` + `Review`) and escalation (`Handoff pending — this one is yours now` + `Mark handled` / `Back to AI`). Raw transcript mode for `needs_review` leads (mono 13px, evidence underlined, `⚠ no evidence`, `Mark verified` / `Not a lead`).
5. **Unlock modal — 7 states, all reachable in mock**: Locked (fact chips + `1 credit · your plan gives you 3/mo` + `Unlock for 1 credit` + `Cancel`) → Confirm (balance box `Your balance: 4 credits → 3 after this unlock`) → Insufficient (`You're out of credits for this month.` + mono `Pick a bigger plan — or credits reset on <renew date>.` + `Upgrade plan` → plan modal) → Processing (spinner, no close) → Success (✓ + revealed contact + `View contact` / `Done`) → Error (`Something went wrong unlocking. No credit was charged.` + `Try again`) → Already unlocked. Esc/backdrop close everywhere except Processing.
6. **Plan modal** (credits chip / KPI / Settings / state C): current plan card + 3 rows (`Starter — $5/mo · 3 credits` / `Growth — $15/mo · 10 credits · Most popular` / `Pro — $50/mo · 40 credits`) + `Switch to this plan` → `Opening checkout…` → `Awaiting confirmation…` (poll every 3s) → `Plan updated ✓`; 90s fallback `Still waiting?` + `Finish later`; mock: 1.6s → toast `Plan updated to Growth` + KPI/banner update.
7. **Dispute** — inline expansion, 5 reason chips + details + `Submit dispute` → dimmed `Disputed` + toast `Refunded 1 credit`.
8. **Settings** — accordions: Account / Notifications (toggles + channel chips) / Quiet hours (static compliance card `09:00–20:00 local`) / Data & privacy (3 action rows + confirm modals + optout banner) / **Plan & billing** (plan chip + ledger `Date · Event · Δ credits · $` rows `Trial started +3 $0` / `Unlock L-1042 −1 —` / `Plan change to Growth +10 −$15` / `Renewal +10 −$15` + `Change plan` / `Manage in Stripe` / `Download CSV`) / Danger zone (deactivate + confirm).

## 5. TWO PAGES STILL MISSING

1. **`sms-optin.html`** — 4 cards: `What you'll get` (instant AI replies, qualified leads, optional daily digest) · `How often` (a few texts per lead — not spam; quiet hours 9am–8pm local) · `Msg & data rates may apply` · `Reply STOP to opt out` (this is honored instantly, forever) + line `You're in control — silence is always a reply away.` + `Go back` link. Link it from the auth page and the footer.
2. **`404.html`** — `404 — this page moved on.` + `Back home` button. Match the design language.

## 6. DELETE THE v1 FILES

Your bundle still contains the round-1 files: `t2b_engine_landing/`, `t2b_engine_pricing/`, `t2b_engine_get_estimate/`, `t2b_portal_dashboard/`, `t2b_portal_pipeline/`, `t2b_engine_logo/screen.png`, `professional_abstract_geometric_avatar.../screen.png`. They carry the banned `$149/$399` model and the hosted images. **Remove them from the project** — only `_v2` pages, `technical_industrial_engine/DESIGN.md`, `assets/`, and the new `sms-optin.html` / `404.html` remain. Rename the `_v2` pages to their final names: `landing → index.html`, `estimate → consumer.html`, `legal → privacy.html`, and drop the `_v2` suffix everywhere.

## 7. PAGE META (per page, unique)

Each page gets its own `<title>` and `<meta name="description">` in the browser tab / search headline style (e.g. `T2B Engine — Turn inquiries into signed roofing contracts.` · `Pricing — $5/mo, 1-week free trial, no card.` · `How it works — set up in 5 minutes.` · `Privacy`, `Contact`, `SMS opt-out`). The CTA above the fold stays above the fold on every page after the `assets/styles.css` swap — verify at 1280px and 390px that the primary CTA is fully visible without scrolling (landing H1+CTA within the first viewport).

## 8. FINAL FILE TREE (deliver exactly this, nothing else)

```
index.html pricing.html how-it-works.html consumer.html contact.html
privacy.html sms-optin.html 404.html auth/index.html app/index.html
assets/styles.css assets/api.js assets/app.js assets/charts.js assets/logo.svg
technical_industrial_engine/DESIGN.md (tokens updated to the pinned palette)
```

`app/index.html` = the portal shell (Pipeline/Dashboard/Settings as client-side tabs, all wired).

## 9. ACCEPTANCE — run these, paste the outputs

1. `grep -rniE "29\.80|\$149|\$399|26\.60|starter pack|pro pack|claim starter|credits never expire" .` → **zero matches** (also zero after deleting v1 files).
2. `grep -r "cdn.tailwindcss.com\|Material Symbols\|lh3.googleusercontent\|aida-public" .` → **zero matches**.
3. `grep -rE "https://" *.html auth app` → only `fonts.googleapis.com` / `fonts.gstatic.com` may appear.
4. `grep -rE "<img" .` → **zero matches**.
5. `grep -rhoE 'href="[^"]*\.html' *.html auth/index.html | sort -u` → every page name appears; open each page and click through.
6. Open `index.html` with `?mock=1` (default): nav works, every page renders, estimate submit → success with `AI reply dispatched in 3.8s · transcript saved`, auth → OTP → `Verified — welcome!` + `Trial started — 3 credits loaded`.
7. Open `app/index.html`: trial banner + onboarding strip show; drain credits in the mock → unlock state C → plan modal → upgrade → banner gone, KPI + credits chip updated; pipeline → drawer → all panes; all 7 unlock states reachable.
8. Delete the fake latency helpers' console noise — zero console errors on every page load and on every flow above.
9. Layout: no horizontal scroll at 390px; modals become bottom sheets; all targets ≥44px.
10. **Nothing beyond the above changed** — pricing model, tokens, copy, layouts, and dark theme stay exactly as your round-2 output has them.
