# T2B Engine Frontend v1.0.0

The production frontend for T2B Engine is built strictly with zero build step dependencies (vanilla HTML5, CSS custom properties, and modern ES6 JavaScript). It implements the complete design system codified from Stitch design exports, `frontend/design-audit.md`, and `docs/IMPROVEMENT_ROADMAP.md`.

---

## 1. 10 Production Pages

| Page | URL Path | Description |
|------|----------|-------------|
| `index.html` | `/` or `/index.html` | Landing page with value proposition, conversion funnel visualizer, live demo preview |
| `pricing.html` | `/pricing.html` | Transparent tier ladder ($5 Starter, $15 Growth, $30 Pro) + 7-day trial (3 credits) |
| `login.html` | `/login` or `/login.html` | Contractor authentication (Argon2id + SMS OTP verification) |
| `register.html` | `/register` or `/register.html` | Account registration with password strength & double-submit CSRF |
| `portal.html` | `/portal` or `/app` | Live contractor pipeline: masked leads, 1-click unlock, credit balance, usage stats |
| `chat.html` | `/chat` or `/consumer.html` | Consumer live chat widget simulation (2-door AI conversation routing) |
| `terms.html` | `/terms` or `/terms.html` | Contractor terms of service, acceptable use, billing & dispute policies |
| `privacy.html` | `/privacy` or `/privacy.html` | Data retention policy (90d PII strip, 18mo event rollup), GDPR/CCPA disclosures |
| `sms_optin.html` | `/sms-optin` | Compliant 1:1 TCPA consent page with explicit checkboxes & opt-out keywords |
| `404.html` | `/*` (nonexistent) | Custom themed 404 error page with quick links back to safety |

---

## 2. Assets & Architecture

```
frontend/assets/
├── api.js             # Universal API client (CSRF token propagation, session auth, mock mode)
├── styles.css         # Dark obsidian design tokens (#131314), typography, component styles
├── logo.svg           # High-resolution vector brand mark
├── js/                # Page controllers (portal.js, pricing.js, optin.js, etc.)
└── fonts/             # Self-hosted WOFF2 fonts (no Google Fonts / unpkg CDN dependencies)
    ├── space-grotesk-400.woff2 / 500 / 700
    ├── inter-400.woff2 / 500 / 600 / 700
    └── jetbrains-mono-400.woff2 / 600
```

---

## 3. `api.js` Client Contract

The client automatically manages:
1. **CSRF Protection**: Automatically reads `csrf_token` cookie and injects `X-CSRF-Token` on all mutating `POST`, `PUT`, `DELETE` requests.
2. **Session Authentication**: Manages Bearer tokens and handles `401 Unauthorized` redirects to `/login`.
3. **Mock Mode**: Setting `?mock=1` in the URL or running offline enables interactive mock data mode without backend errors.

Key methods:
- `API.getConfig()`: Loads pricing tiers, trial days, feature flags.
- `API.getLeads(filters)`: Retrieves contractor leads (masked if locked).
- `API.unlockLead(leadId)`: Deducts credits and reveals full contact info.
- `API.disputeLead(leadId, reason)`: Initiates credit refund dispute.
- `API.getMetrics()`: Fetches M1-M12 business and latency analytics.
- `API.getExperiments()`: Fetches active A/B testing variant.

---

## 4. Security & CSP Invariants

- **CSP**: `default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; font-src 'self'; connect-src 'self'; frame-ancestors 'none';`
- **Zero Third-Party CDNs**: No Tailwind CDN, no Google Fonts, no unpkg, no jsDelivr.
- **Paywall Teaser Invariant**: Locked leads NEVER receive unmasked PII.
