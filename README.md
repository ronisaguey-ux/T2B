# T2B Engine — Autonomous Trade Contractor Lead Qualification Platform

[![CI](https://github.com/ronisaguey-ux/T2B/actions/workflows/ci.yml/badge.svg)](https://github.com/ronisaguey-ux/T2B/actions)
[![Python 3.12](https://img.shields.io/badge/python-3.12-blue.svg)](https://www.python.org/)
[![License: BSL 1.1](https://img.shields.io/badge/License-BSL%201.1-blue.svg)](LICENSE)

T2B Engine is a high-margin autonomous qualification and sales engagement engine for commercial and residential trade contractors (Roofing, Solar PV, HVAC). It ingests raw property/permit leads, initiates multi-channel conversational qualification via Twilio SMS, seamlessly upgrades conversations to Telegram (zero per-message fees), and delivers verified, paywall-protected leads into a contractor portal.

---

## 1. System Architecture

```
                                    +-----------------------+
                                    | Property / Permit ETL |
                                    +-----------+-----------+
                                                |
                                                v
+-----------------------+           +-----------+-----------+           +-----------------------+
|  Inbound SMS (Twilio) | --------> |  T2B Conversational   | <-------> | Telegram Bot API (v21)|
|  Signature Verified   |           |    Engine (Flask)     |           | Secret Header Verified|
+-----------------------+           +-----------+-----------+           +-----------------------+
                                                |
                                                v
                                    +-----------+-----------+
                                    |   LLM Router (Multi)  |
                                    | DeepSeek / V4 Flash  |
                                    +-----------+-----------+
                                                |
                                                v
                                    +-----------+-----------+
                                    | SQLite WAL State Store|
                                    |  (Multi-Tenant V2)    |
                                    +-----------+-----------+
                                                |
                                                v
                                    +-----------+-----------+
                                    |  Contractor Portal UI |
                                    |  (/app/ & /api/leads) |
                                    +-----------------------+
```

---

## 2. Core Capabilities

- **Unified Channel Architecture:** Abstract `ChannelAdapter` with concrete implementations for `SmsAdapter` (Twilio with SHA-1 HMAC verification) and `TelegramAdapter` (Telegram Bot API with constant-time secret token validation).
- **Zero-Fee Channel Upgrade:** Generates cryptographically secure Telegram deep links (`https://t.me/<bot>?start=<lead_token>`). When leads tap the link, their conversation channel is atomically upgraded to Telegram, cutting per-turn SMS costs to $0.00.
- **Cost-Optimized LLM Router:** Clamped multi-tier inference routing (`deepseek-chat` primary, `deepseek-v4.1-flash` for higher tiers, at 350-token limits). Multi-candidate arbitration is strictly reserved for high-value deposit/booking turns. See `src/llm/router.py`.
- **Single Embedded State Store:** SQLite 3 with Write-Ahead Logging (`PRAGMA journal_mode=WAL`), busy timeout (5,000ms), and automated background checkpointing. Zero cloud database fees or external daemon requirements.
- **Cryptographic Security Suite:**
  - Password hashing: Argon2id (`argon2-cffi`).
  - Session tokens: Signed timestamped cookies (`itsdangerous`).
  - OTP verification: 5-minute TTL, 5 attempts max, 15-minute lockout.
  - Security headers: CSP, HSTS, `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`.
- **Paywall & Dispute Engine:**
  - Locked leads return masked teasers (`+1•••1234`, `D. Miller`, `•••@•••.com`).
  - `/api/leads/<id>/unlock` executes atomic credit deduction (`UPDATE ... credit_balance - 1 WHERE credit_balance >= 1`) in a single database transaction.
  - `/api/leads/<id>/dispute` auto-refunds credits upon valid dispute flags (wrong number, disconnected, out of service area).
- **Lead Engine (free, keyless, intent-ranked):** the generator sources real businesses from Overture Maps' global Parquet dataset, then overlays **intent signals** — NOAA storm-damage reports and municipal building permits — so a list is ranked by who actually needs a roof, not merely who exists.
  - `python main.py generate-leads "<place>" --limit N [--enrich] [--intent] [--verify]` — sources, optionally reads a contact email off each business's own site, ranks by nearby storm/permit intent, and validates phone line type and email deliverability.
  - `python main.py intent-report "<place>"` — reports the demand signals themselves (storm swaths, roof permits) for canvassing or territory planning.
  - `intent_engine.py` — NOAA SPC daily hail/wind point reports (same-day), NCEI historical storm events, and Socrata municipal roof permits across four mapped portals; one normalized event shape and a deterministic 0–100 intent score.
  - `contact_verify.py` — libphonenumber line-type validation (can the number receive an SMS?) plus DNS MX and an optional SMTP handshake.
  - `dedupe.py` — merges near-duplicate businesses (shared phone/domain, or same ZIP and ≥90% name similarity) so the same company never ships twice.
  - Every source is keyless and free; the only paid dependencies remain Stripe and Twilio.

---

## 3. Directory Layout

```
.
├── roofing-lead-bot/          # Backend Application
│   ├── app.py                 # Flask server, security headers & webhook handlers
│   ├── main.py                # Production CLI (serve, migrate, seed, generate-leads, intent-report, import-csv)
│   ├── config.py              # Pydantic Settings with fail-fast environment validation
│   ├── state_store.py         # Multi-tenant SQLite WAL database engine
│   ├── pricing.py             # Subscription tiers, lead quality & dispute refund logic
│   ├── rate_limiter.py        # Token-bucket rate limiter per tenant/channel
│   ├── free_tier.py           # Tenant budget manager (daily token & SMS limits)
│   ├── delivery.py            # Lead export: CSV, XLSX and Markdown (export_leads)
│   ├── ai_conversation.py     # SMS/chat conversation handling & thread state
│   ├── ai_filter.py           # Lead qualification filter and its report dict
│   ├── judge.py               # Typed lead judgement (keep/reject/review) over a
│   │                          #   local typed-decision model; FAILS OPEN to the LLM
│   │                          #   path on any error. Flag: T2B_JUDGE_ENABLED (off).
│   ├── closing.py             # Booking-link generation & idempotency keys
│   ├── channels.py            # Re-export layer over src/channels adapters
│   ├── api/                   # Modular REST Blueprints:
│   │                          #   /auth /leads /usage /plans  (documented below)
│   │                          #   /subscription /settings /billing /contact /consent
│   │                          #   GET /billing/config also accepts ?variant= (default
│   │                          #   'A'); it is echoed back for A/B plumbing but does
│   │                          #   not currently change the response.
│   ├── security/              # Argon2id, signed sessions, OTP, CSRF middleware
│   ├── src/
│   │   ├── channels/          # Channel adapters (SMS + Telegram)
│   │   ├── core/              # Shared HTTP clients & central orchestrator
│   │   └── llm/               # Tiered LLM router & prompt clamps
│   ├── verticals/             # Multi-industry heuristic engines (roofing, solar, hvac)
│   └── tests/                 # Test suite (39 files, 241 test functions)
├── frontend/                  # Zero-Build Production Frontend
│   ├── index.html             # Landing page & conversion pipeline visualizer
│   ├── pricing.html           # Lead quality pricing ladder & ROI estimator
│   ├── how-it-works.html      # Walkthrough & interactive Telegram chat simulator
│   ├── contact.html           # Enterprise consultation form
│   ├── app/index.html         # Contractor Dashboard (pipeline, paywall modal, meters)
│   ├── auth/index.html        # Authentication portal (login, register, SMS OTP)
│   └── assets/                # CSS custom properties, API client (?mock=1 support), SVG logo
│   │   ├── js/consumer.js     # Public consumer intake wizard: issue selection, progress,
│   │   │                      #   consent capture; posts to /api/leads/intake and picks the
│   │   │                      #   panel from the HTTP status (201 success / 409 duplicate).
│   │   └── js/                # remaining page scripts, one per entry page
├── docs/                      # Architectural & Financial Documentation
│   ├── RUNBOOK.md             # Operating procedures
│   ├── PROFITABILITY_MODEL.md # Unit economics, CAC/LTV, margins per tier
│   ├── OSS_RESEARCH.md        # Open-source alternatives matrix (max 4 paid external APIs)
│   └── design/stitch-v1..v4/  # Four generations of UI design exports (v4 latest)
├── research/                  # Market / OSS / compliance / audit research corpus
├── plans/                     # Remediation and hardening plans
├── verify/                    # Owner acceptance scripts (CI runs all of them)
├── scripts/                   # Ops scripts (backup, alert, purge)
├── LAYOUT.md                  # The map of this repo — read this first
├── .env.example               # CANONICAL config template — copy to .env at the ROOT
├── Dockerfile                 # Multi-stage Python 3.12-slim non-root container
├── docker-compose.yml         # Containerized production stack with healthcheck
└── .github/workflows/ci.yml   # Automated CI test runner
```

---

## 4. Quickstart

### Local Setup
```bash
# 1. Create and activate virtual environment
python3 -m venv .venv && source .venv/bin/activate

# 2. Install dependencies
pip install -r roofing-lead-bot/requirements.txt

# 3. Configure environment (the file belongs at the REPO ROOT)
cp .env.example .env
# Edit .env with your API keys

# 4. Initialize database schema & seed demo contractor
python3 roofing-lead-bot/main.py migrate
python3 roofing-lead-bot/main.py seed

# 5. Start production server (Waitress)
#    NOTE: :5000 is held by Helpotron on this box — use another port locally
#    and add it to ALLOWED_ORIGINS in .env.
python3 roofing-lead-bot/main.py serve --port 5001
```

### Static Frontend Preview (Offline Mock Mode)
```bash
# Serve frontend with zero backend dependencies using built-in mock engine
python3 -m http.server 3000 --directory frontend
# Open http://localhost:3000/?mock=1
```

### Docker Deployment
```bash
docker compose up -d --build
curl -f http://localhost:5000/health
```

---

## 5. Testing & Verification

```bash
# Run pytest test suite
cd roofing-lead-bot && python3 -m pytest tests -v

# Run owner verification scripts
cd .. && for f in verify/verify_*.py; do python3 "$f" || exit 1; done
```

---

## 6. API Reference

| Endpoint | Method | Description |
|---|---|---|
| `/health` | `GET` | Healthcheck & system status |
| `/api/auth/register` | `POST` | Create contractor account (seeds 5 free credits) |
| `/api/auth/login` | `POST` | Authenticate via email/password, returns signed session |
| `/api/auth/request-otp`| `POST` | Dispatch SMS/Email 6-digit verification code |
| `/api/auth/verify-otp` | `POST` | Validate OTP code and authenticate |
| `/api/leads` | `GET` | Retrieve leads (returns masked teasers for locked leads) |
| `/api/leads/<id>` | `GET` | Get lead details (enforces paywall masking) |
| `/api/leads/<id>/unlock`| `POST` | Atomically deduct 1 credit and unlock full contact data |
| `/api/leads/<id>/dispute`| `POST`| Dispute invalid lead and auto-refund 1 credit |
| `/api/usage` | `GET` | Daily token usage & channel meter status |
| `/api/plans` | `GET` | Current subscription tiers and pricing ladder |
| `/webhooks/twilio-sms` | `POST` | Inbound Twilio SMS webhook with signature verification |
| `/webhooks/telegram` | `POST` | Inbound Telegram webhook with secret token header |
| `/webhooks/stripe` | `POST` | Inbound Stripe payment & subscription webhook |

---

## 7. License & Commercial Use

T2B Engine is licensed under the **Business Source License 1.1** ([BSL 1.1](LICENSE)).

- **Evaluation & Non-Production**: Free to use for personal, academic, research, and internal evaluation.
- **Licensing Conversion**: Transitions automatically to the **Apache License, Version 2.0** on **January 1, 2030**.
- **Commercial Inquiries**: Managed hosting or reselling lead generation infrastructure requires a separate agreement from the licensor.

## Our stack

Built inside our own agent stack and recommended alongside it:

- [commit-condom](https://github.com/ronisaguey-ux/commit-condom) — the pre-push gate these commits go through: file and line caps, conventional subjects, secret scan.

This project still runs standalone, but outside that stack you re-wire delivery, model fallback
and the commit gate yourself.
