# T2B ENGINE — FINAL FINAL ROUND: EXPORT THE ASSETS & PARITY-FIX THE REST (v4)

Round 3 got the direction right. Two of your pages are what the whole product must be:
- **`t2b_engine_landing_v2_2`** — clean stack: no Tailwind CDN, no Material Symbols font, pure CSS, nav links to the final file names (`index.html` / `pricing.html` / `how-it-works.html` / `consumer.html` / `contact.html` / `privacy.html` / `sms-optin.html` / `auth/index.html`).
- **`t2b_portal_dashboard_v2_2`** — clean stack, real funnel data, credits + unlock + trial states.
- **`assets_api.js`** — the shared API layer with the CORRECT new pricing model in mock (`plans[]` starter $5/3, growth $15/10 popular, pro $50/40, `per_lead` 1.67/1.50/1.25, `trial {days:7, credits:3, card_required:false}`), plus `/api/billing` (trial variant), `/api/metrics` (funnel with count + %) and `/api/leads`.

Keep those three as the canon. Everything else below is what's still missing — one pass, then it's done.

**The one sentence that explains round 3's gap:** your `landing_v2_2` and `dashboard_v2_2` pages link `assets/styles.css` and `assets/api.js`, but the ZIP you delivered contains **no `assets/` folder** — only a flat `assets_api.js` at the root. The files your pages reference were never exported. Export them, create the 2 pages you only linked, fix the remaining violations, delete everything else.

---

## 1. EXPORT `assets/` (the files your pages already reference)

1. **`assets/styles.css`** — the compiled stylesheet your `landing_v2_2` and `dashboard_v2_2` pages already `<link>` to. Export the full contents you generated (all page styles, components, tokens, and the compiled utility classes those pages use). If the two pages need different rule sets, merge them into the one file with `/* ---- page ---- */` comment sections. The pages must render **exactly identically** to the screens you already produced when the folder exists.
2. **`assets/api.js`** — take `assets_api.js`, move it into the `assets/` folder, and fix: delete the `unlock_price: 29.80` line from the `/api/config` mock (that string is banned and the value is obsolete — config now carries only `plans[]`, `trial`, `variant`). Add the rest of the contract the portal will need, as mocks only: `GET /api/leads` (6–8 leads covering every badge: HOT / Needs review / Flagged / Escalated / Enriched, plus one disputed and one already-unlocked), `GET /api/leads/<id>` (thread with homeowner + AI messages including one media message, `score_json` with evidence quotes, `contact` locked/unlocked, `facts[]` with confidence), `POST /api/billing/change-plan`, `GET /api/steps`, `GET /api/experiments`, `POST /api/auth/verify`. Add a second `/api/billing` variant togglable by a comment or URL param (`in_trial: false`, plan growth, `credits_left: 4`, `renews_on: '2026-09-28'`) so both states are demonstrable. Keep the three modes (`?mock=1` default, real same-origin, fallback-to-mock on network error) — those are correct as written.
3. **`assets/logo.svg`** — the chevron-rows mark, emerald `#41e575` on rounded dark square. (The `<img>` hosted-URL logo goes away — see §2.)
4. **`assets/app.js`** — small shared file: mobile-hamburger toggle, modal open/close helpers (Esc, backdrop, focus trap), toast helper, `data-action` delegated click handler. No page-specific logic.

## 2. PARITY PASS — fix these on EVERY remaining page (pricing, how-it-works, estimate, auth, contact, legal, pipeline + the two new pages)

Everything `landing_v2_2` already does, applied to all the rest:
1. **Tailwind CDN → `assets/styles.css`.** Remove `<script src="https://cdn.tailwindcss.com">` from every page, add `<link rel="stylesheet" href="assets/styles.css">`. Any utility class from Tailwind these pages use that styles.css doesn't already cover — add its compiled rule to styles.css (comment with the page name).
2. **Material Symbols → inline SVG.** Remove the `Material+Symbols+Outlined` stylesheet link (note: your round-3 `dashboard_v2_2` still has it — check the URL-encoded link, not just the readable name) and every `<span class="material-symbols-outlined">`. Inline SVG, 24px, stroke 1.5–2, `currentColor`, `aria-hidden="true"`, allowed set only (check, x, lock, unlock, phone, message-circle, clock, calendar, chart-line, bar-chart, arrow-right, arrow-left, search, settings, shield, mail, file, trash, refresh, plus, minus, chevron-down, home, download, copy, warning-triangle, star, credit-card, zap, users, map-pin, camera, play, send).
3. **Hosted images → zero.** Remove ALL `https://lh3.googleusercontent.com/aida/...` `<img>` tags (round-3 URL host is `lh3.googleusercontent.com/aida/`, not `/aida-public/` — grep the whole host). Landing `_v2_2` still has 3; dashboard `_v2_2` still has 1. Replace: logo → `assets/logo.svg` (an `<img src="assets/logo.svg">` is fine, or inline the SVG); profile avatar → initials-in-circle (40px circle, surface-container-highest bg, 1px outline, 14px/600 initials like `MC`, uppercase). **Zero `<img>` tags from any external URL remain; zero avatar-with-a-face anywhere.**
4. **Nav + footer on every page** (match landing_v2_2's exactly, dark sticky navbar, hamburger ≤768px): `T2B` logo → `index.html` · `Pricing` → `pricing.html` · `How it works` → `how-it-works.html` · `Get an estimate` → `consumer.html` · `Contact` → `contact.html` · `Sign in` → `auth/index.html`. Footer: same links + `Privacy` → `privacy.html` · `SMS opt-out` → `sms-optin.html`. Portal pages: the existing shell.
5. **Meta per page** — every page gets a unique `<title>` and `<meta name="description">` (zero pages have one right now). Examples: `T2B Engine — Turn inquiries into signed roofing contracts.` · `Pricing — Monthly plans from $5/mo, 1-week free trial, no card.` · `How it works — Set up in 5 minutes.` · `Privacy` · `Contact` · `SMS opt-out` · `Sign in — T2B Engine` · `Your pipeline — T2B Engine`.

## 3. GENERATE THE 2 PAGES YOU ONLY LINKED (small)

1. **`sms-optin.html`** — 4 cards: `What you'll get` (instant AI replies, qualified leads, optional daily digest) · `How often` (a few texts per lead, quiet hours 9am–8pm local) · `Msg & data rates may apply` · `Reply STOP to opt out` (honored instantly, forever) + line `You're in control — silence is always a reply away.` + `Go back` link. Referenced from auth page + footer.
2. **`404.html`** — `404 — this page moved on.` + `Back home` button. Same design tokens.

## 4. PORTAL — final scope note

`dashboard_v2_2` stays the dashboard. For the pipeline: apply the parity pass to `pipeline_v2`, and enrich the **static** card set (toolbar with search + filter chips `All / Hot 70+ / Warm 45–69 / Nurture <45 / Needs review`; cards with badge, 10-segment score bar, fact chips, sequence chip, media chip, `Unlock ▸ 1 credit` / `✓ Unlocked` / `Disputed`) — and render 3 static unlock-modal states (locked / insufficient with `Upgrade plan` / success) and one trial banner + onboarding strip in the shell, hardcoded from the billing mock values. **Do NOT build the thread drawer, the modal state machines, the plan-change polling, the settings accordions, or the billing ledger as interactive logic** — the integration pass (product team) wires all behavior to the real backend; your job is the visual states, so the integration has design reference for every state it must bind. The pages must still be fully navigable and error-free when opened locally.

## 5. DELETE EVERYTHING ELSE — ship exactly this tree

```
index.html (from landing_v2_2, renamed)            pricing.html (from pricing_v2)
how-it-works.html (from how_it_works_v2)           consumer.html (from estimate_v2)
contact.html (from contact_v2)                     privacy.html (from legal_v2)
sms-optin.html (new)                               404.html (new)
auth/index.html (from auth_v2)                     app/index.html (portal: dashboard_v2_2 + pipeline_v2 as one shell with tabs)
assets/styles.css  assets/api.js  assets/app.js  assets/logo.svg
technical_industrial_engine/DESIGN.md
```

Delete from the project: `t2b_engine_landing/` `t2b_engine_pricing/` `t2b_engine_get_estimate/` `t2b_portal_dashboard/` `t2b_portal_pipeline/` (v1 files — banned pricing lives in them), `t2b_engine_landing_v2/` `t2b_engine_landing_v2_1/` `t2b_engine_pricing_v2/` (superseded duplicates), `t2b_portal_dashboard_v2_1/`, `t2b_engine_auth_v2/` … — keep only the renamed finals above, plus `assets_api.js` (moved + fixed as `assets/api.js`). All `screen.png` files may remain as reference but are not part of the site.

## 6. ACCEPTANCE — run these; **paste the outputs**

1. `grep -rniE "29\.80|\$149|\$399|26\.60|starter pack|pro pack|claim starter|credits never expire" . --include=*.html --include=*.js` → zero.
2. `grep -rE "cdn\.tailwindcss\.com|Material|lh3\.googleusercontent|aida" . --include=*.html` → zero (this catches the URL-encoded Material+Symbols link and the `/aida/` host too).
3. `grep -rE "https://" . --include=*.html` → only `fonts.googleapis.com` / `fonts.gstatic.com`.
4. `grep -rl "<img" . --include=*.html` → zero files (logo is `assets/logo.svg` or inline, avatar is initials).
5. `grep -rhoE '<title>[^<]*' . --include=*.html | sort -u` → one unique title per page, 10 lines.
6. Open `index.html` at 390px and 1280px: nav works to all 8 pages (no dead links), no horizontal scroll, CTA above the fold on the landing page, zero console errors on every page.
7. Open `app/index.html`: pipeline cards show all badge/score/fact/sequence/media variants; 3 unlock-modal states reachable; trial banner + onboarding strip visible; values match `assets/api.js` mocks.
8. Nothing beyond the above changed: pricing model, tokens, copy, dark theme, and the layouts of `landing_v2_2` / `dashboard_v2_2` stay exactly as they are.
