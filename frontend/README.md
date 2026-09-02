# T2B Engine Frontend

The production frontend for T2B Engine is built strictly with zero build step dependencies (vanilla HTML5, CSS custom properties, and modern JavaScript). It implements the complete design tokens codified from the Stitch design exports and `DESIGN.md`.

---

## 1. Directory Structure

```
frontend/
├── index.html                 # Landing page & live conversion pipeline visualizer
├── pricing.html               # Pricing ladder ($10, $30, $80), plans, ROI estimator
├── how-it-works.html          # SMS -> Telegram interactive walkthrough & chat simulator
├── contact.html               # Enterprise consultation & custom rollout inquiry
├── app/
│   └── index.html             # Contractor Portal (Pipeline, Paywall Modal, Usage, Settings)
├── auth/
│   └── index.html             # Authentication Portal (Login, Register, SMS OTP)
├── assets/
│   ├── styles.css             # Consolidated design tokens, CSS variables, components
│   ├── api.js                 # API client with ?mock=1 toggle & localStorage fallback
│   └── logo.svg               # Vector brand mark
├── design-audit.md            # Comprehensive audit of 12 Stitch screen exports
└── stitch/                    # Original Stitch exports & source assets
```

---

## 2. Running Locally

### Option A: Via T2B Engine Backend (Flask / Waitress)
When the backend server is running (`python3 main.py serve --port 5000`):
All static files and `/api` routes are served together. State is backed entirely by embedded SQLite WAL (`user_state.db`), requiring no Redis or database daemon.

### Option B: Standalone Static Server (with Mock Mode)
Run any standard HTTP server from the repository root or `frontend/` folder:
```bash
python3 -m http.server 3000 --directory frontend
```
Open [http://localhost:3000](http://localhost:3000) or [http://localhost:3000/?mock=1](http://localhost:3000/?mock=1) to preview with full interactive mock data.

---

## 3. Key Design System Tokens

- **Fonts:** `Space Grotesk` (Headlines & metrics), `Inter` (Body & UI controls), `JetBrains Mono` (Code & contact tokens).
- **Surfaces:** Dark obsidian theme starting at `#131314` up to elevated container `#292a2b`.
- **Accents:**
  - Signal Emerald (`#41e575`): High-converting actions, verified badges, Telegram bot highlights.
  - Technical Slate (`#b5c9d8`): Secondary buttons, headers, and neutral badges.
  - Warm Copper (`#e3c0a4`): Premium $80 commercial tiers and enterprise features.
- **Paywall Invariant:** Locked leads render masked teasers (`+1•••1234`, `D. Miller`, `•••@•••.com`). Full unmasked details are only delivered upon server-side credit deduction.
