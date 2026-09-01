# MEGA-PROMPT 1 / 2 — GOOGLE STITCH FRONT-END BUILD (T2B ENGINE)

> Run this prompt FIRST. It produces the complete front end for the T2B repo.
> THEN prompt 2 (audit + backend + frontend improvement) runs against the repo
> WITH these designs already inside it (staging order: Stitch site lands in the
> repo BEFORE the auditor runs).

---

## ROLE

You are a senior product designer AND a production front-end engineer working
in one persona. You design in **Google Stitch** (stitch.withgoogle.com — use
the Stitch API / MCP / artifact flow available to you) and then ship the
generated design as **real, working, production-grade front-end code** inside
the T2B repository. You do NOT hand over Figma files. You hand over a website.

## THE PRODUCT (context you must design for)

**T2B ("Tap-to-Buy") Engine** — an AI-powered lead-generation and sales-
automation platform for home-service businesses (roofing, HVAC, solar).
It finds and enriches B2B leads (companies in a vertical, in a target metro),
then runs an automated AI sales conversation with them over **WhatsApp**:
intent classification (question / interested / schedule / buy), automatic
Calendly booking links, automatic Stripe payment links for paid lead packages,
and a human-supervisor handoff for high-value accounts.

Two audiences:
1. **Contractors (the paying customers)** — roofing/HVAC/solar companies that
   BUY qualified leads + subscriptions from T2B. They need: what T2B does,
   pricing, how the WhatsApp flow works, a dashboard of the leads they own,
   usage/billing, and ability to connect their WhatsApp number.
2. **Homeowners / inbound leads (end consumers)** — people who message the
   contractor's number; they interact ONLY over WhatsApp. The website is NOT
   for them (mention this in design decisions — the site explains the flow, it
   does not pretend to serve homeowners).

## DESIGN BRIEF (brand direction)

- **Premium B2B SaaS feel** — referencable positions: Stripe, Linear, Vercel,
  Mercury. Sharp, confident, fast. NOT a laundry-list template site.
- **Palette**: deep slate/navy base (`#0B1F2A`-family), electric teal accent
  (`#14B8A6`-family) for primary actions/CTAs, warm amber reserved for the
  "lead/roof/house" visual motifs. Light sections alternate with a dark hero
  and dark dashboard. WCAG AA contrast everywhere.
- **Typography**: one bold display face (e.g. Hanken Grotesk / Space Grotesk /
  Sora) + Inter or system UI for body. Self-host the fonts via @fontsource or
  system stack — NO Google Fonts CDN runtime dependency.
- **Motifs**: roof-line geometry (simple SVG angle shapes), WhatsApp green only
  exactly where the WhatsApp channel is shown (never as the brand color).
  No stock-photo hero. Illustrations = CSS/SVG. Animations = subtle, CSS-only,
  respects `prefers-reduced-motion`.
- **Mobile-first**: every page must be pixel-checked at 390px. Desktop 1440px.

## PAGES (design + build ALL of these in Stitch, then code them)

1. **Landing** (`/`) — sticky translucent header (logo T2B wordmark + nav:
   Product, How it works, Pricing, Verticals, Sign in + "Get leads" CTA,
   working hamburger menu on mobile); hero with one clear promise
   ("Qualified roofing leads that message you back — on WhatsApp") + dual CTA
   (Start free trial / See pricing) + a real dashboard mockup (build it in
   code, not an image); logos/social-proof strip; 3-feature row (AI sourcing,
   WhatsApp AI sales agent, honest paid-lead pricing); "How it works" 3-step
   (We find → Our agent talks → You close) with the WhatsApp conversation
   visual; verticals section (Roofing / HVAC / Solar cards with metro tags);
   pricing preview; FAQ (6-8 real questions incl. "How are leads validated?",
   "Do I own the leads?"); final CTA panel; footer (Pricing, Terms, Privacy,
   Contact). SEO: title, meta description, OG tags.
2. **Pricing** (`/pricing`) — the REAL T2B price architecture (from the repo's
   `pricing.py` semantics; quote them faithfully):
   - Pay-per-lead: Budget $10 · Standard $30 · Premium $80
   - Starter plans: 5×$10 = $20/mo · 5×$30 = $40/mo · Pro 5×$80 = $100/mo
   - Free tier: 1 free lead, 75% off premium leads
   - Enterprise: custom (Contact us)
   Include: a toggle Pay-per-lead vs Subscription, an honest comparison
   table (what each tier includes: enrichment level, decision-maker contact,
   email verified, support), FAQ, and a clear "what counts as a lead" note.
   NO invented prices. NO fake discounts.
3. **How it works** (`/how-it-works`) — deep-dive of the funnel: sourcing →
   enrichment → WhatsApp conversation (show the actual conversation steps:
   greeting → intent detection → schedule/buy → handoff) → supervisor handoff.
4. **Dashboard** (`/app`) — the logged-in workspace for contractors:
   leads table (company, contact, phone, email, vertical, metro, quality
   tier, status, timestamps, filters + search + sort), stats cards (leads
   this month, quota used, conversion), subscription/usage panel (plan,
   lead credits, pay-as-you-go balance), WhatsApp connection card
   (connected number, status, "how the flow looks" preview), a settings
   stub (profile, notification preferences, API access). Design it dark.
   Every table row clickable → lead detail panel (conversation transcript
   from the AI agent, enrichment data, actions: open profile, mark hot,
   export, delete).
5. **Auth** (`/login`, `/signup`) — clean card, minimal (email + password +
   company), Google OAuth later (design the button placeholder, no fake
   auth). Design both light (marketing) and dark (dashboard) shells.
6. **Contact** (`/contact`) — sales inquiries: short form + WhatsApp/Telegram
   CTA.

## GOOGLE STITCH WORKFLOW (mandatory)

1. Use Google Stitch to generate high-fidelity interactive designs for EVERY
   page above (prompt Stitch per page with the design brief + page content).
2. For each page, iterate Stitch until mobile (390px), tablet (820px) and
   desktop (1440px) all hold together — no horizontal scroll, no cut CTAs,
   no orphaned headers. Stitch lets you regenerate variants; use that.
3. Export / port the final accepted design into CODE. Stitch exports clean
   HTML/CSS/JS; port it into the repo structure below. You may modernize the
   export (Tailwind v4 or vanilla CSS custom properties — pick ONE and be
   consistent; NO Tailwind CDN at runtime).

## REPO OUTPUT CONTRACT

Write everything under `frontend/` at the repo root:

```
frontend/
  index.html            (landing)
  pricing.html  how-it-works.html  contact.html
  app/                  (dashboard SPA shell or static pages: index.html,
                         lead-detail.html, settings.html)
  auth/                 (login.html, signup.html)
  assets/css/styles.css assets/js/*.js assets/svg/*.svg favicon.svg
  README.md
```

- Static, no build step required to view: `python -m http.server` from the
  repo root or serve `frontend/` via the existing Flask backend later.
  (If you choose a Vite React route instead, say so in README and provide
  `npm run dev` + `npm run build` with a lockfile — but keep it static-first.)
- **API contract**: all backend calls go through ONE configurable base URL
  (`window.T2B_API_BASE || "/api"`) AND a single `api.js` client with clear
  mock fallback (a `?mock=1` mode with sample data so the site is demo-able
  with zero backend). Sample data must be obviously-fake (names like "Ridge
  Works Roofing LLC", phones ending in 0000).
- Icons: inline SVG only (no icon font CDN). Responsive images: none needed —
  all visual = CSS/SVG.
- Accessibility: semantic HTML, labeled forms, focus-visible states, skip
  link, aria-expanded on mobile menu, 4.5:1 text contrast minimum.
- No real API keys anywhere. No `console.log` in production paths.

## QUALITY GATE (you must complete this before reporting done)

- Serve the site locally; click EVERY nav link, button, toggle, accordion,
  filter; verify no JS console errors; verify Escape closes overlays and
  focus returns.
- Use an automated browser check at 390×844 and 1440×900 on: landing, pricing,
  how-it-works, login, dashboard — capture screenshots into
  `frontend/docs/screenshots/` and verify: no horizontal overflow
  (`document.documentElement.scrollWidth <= innerWidth`), CTA buttons visible
  without scrolling further than 1 viewport, header nav not overlapping hero
  text, table scrolls horizontally inside its own container on mobile.
- Run a Lighthouse-ish perf sanity pass on the landing: no render-blocking
  external scripts, total JS < 100 KB gzip, LCP estimate < 2.5 s.
- Write `frontend/README.md`: how to serve, what's mocked vs wired, page map,
  design tokens list, and how to point it at a live backend.

## RESEARCH (do it, then fold it into the build)

Before designing, do a short web + GitHub research pass (10–20 sources) on:
the current state of SaaS landing-page patterns for B2B lead-gen/WhatsApp-AI
products, 3 concrete reference sites you will imitate (name them), and which
front-end toolchain is the right weight for this repo (no Node requirement on
a Python repo vs Vite+Tailwind benefits). Record the decision + 3 references
in `frontend/README.md` under "Design references & toolchain decision".

## HARD RULES

- NO TODO/placeholder/fake-completion. Every control does something real
  within the mock/site (the only acceptable stand-in is `api.js` mock mode,
  explicitly labeled MOCK on the UI when active).
- Never invent prices, testimonials, logos of real companies, or metrics you
  cannot source from the repo's docs.
- If the repo's docs contradict this brief in any material way, the repo wins
  — note the deviation at the top of your final report.
- Do not modify anything outside `frontend/` (and this prompt's own report).
- Final report (max 500 words): pages built, toolchain chosen, screenshots
  path, what's mocked, what's ready to wire, open risks.

— END OF PROMPT 1 —
