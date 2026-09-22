# LAYOUT — the map of this repository

**Read this first.** It exists so an audit or a new contributor does not have to
reconstruct the terrain by guessing at filenames.

Repo: `https://github.com/ronisaguey-ux/T2B` · branch `main` (single branch)

---

## 1. What this is

T2B Engine — an autonomous lead qualification and sales-engagement engine for
trade contractors (roofing, solar, HVAC). It ingests property/permit leads,
qualifies them over SMS (Twilio) and Telegram, and sells unlocked contact data
to contractors through a portal.

**Stack, verified against the code — not the README:**

| | |
|---|---|
| HTTP framework | **Flask**, served by **Waitress** (`app.py:37`, `main.py:22`) |
| Python | 3.12 (`Dockerfile`, CI) |
| Database | **SQLite + WAL**, single embedded file, multi-tenant (`state_store.py`) |
| Auth | Argon2id passwords, `itsdangerous` signed session cookies (`security/`) |
| Frontend | **Zero-build** static HTML/CSS/JS — no bundler, no framework |
| LLM | OpenRouter / DeepSeek, tiered router (`src/llm/router.py`) |
| Default port | **5000** (`main.py:28`, `Dockerfile`, `docker-compose.yml`) |

---

## 2. Top level

```
t2b/
├── README.md                  entry point + architecture + API reference
├── LAYOUT.md                  this file — the map
├── EXPLAINER-FOR-OWNER.md     plain-English product/business explanation
├── capabilities.md            feature inventory, traced to code
├── .env.example               CANONICAL config template  ← copy to .env
├── .env                       live secrets — gitignored, root only
├── .gitignore                 secrets, runtime state, caches
├── Dockerfile                 Python 3.12-slim, non-root, healthcheck
├── docker-compose.yml         single service, 5000:5000
├── frontend/                  zero-build static UI (see §5)
├── roofing-lead-bot/          THE APPLICATION (see §3)
├── verify/                    owner acceptance scripts (see §6)
├── docs/                      documentation (see §4)
├── research/                  market / OSS / audit research (see §4)
├── plans/                     remediation plans, JSON
├── scripts/                   ops scripts (backup, alert)
└── .github/workflows/ci.yml   CI: ruff + secret-scan gate + pytest + verify/*
```

### Files that are runtime state, NOT source

| Path | What it is |
|---|---|
| `roofing-lead-bot/user_state.db` | **THE APPLICATION DATABASE.** Real data: contractor accounts, leads, outbound messages, audit log. Gitignored. Never delete casually. |
| `user_state.db` (root) | A stale earlier copy (1 row/table). Superseded by the one above. Kept as-is — do not assume it is current. |
| `roofing-lead-bot/backups/*.db` | Timestamped DB snapshots from `scripts/t2b_backup.sh`. Gitignored. |
| `roofing-lead-bot/data/geocode_cache.json` | Runtime geocode cache. Regenerable. |
| `roofing-lead-bot/.venv/` | Dependencies (~333 MB). Regenerable from `requirements.txt`. Gitignored. |

---

## 3. `roofing-lead-bot/` — the application

Modules sit **flat at this level** (not in `src/`), which is deliberate and load
bearing: moving them breaks imports and the running app.

### Entry points
- **`app.py`** (33 KB) — the Flask app: security headers, all `/webhooks/*`
  handlers, static file serving, app factory. The biggest single file.
- **`main.py`** — CLI: `serve | migrate | seed | import-csv`.
  Run migrations and seeds through here, not by hand.

### Core domain (flat modules)
`state_store.py` (50 KB, the DB engine) · `pipeline.py` (source→filter→deliver)
· `lead_sourcing.py` · `lead_enrichment.py` · `overture_source.py` · `geocode.py`
· `ai_filter.py` / `ai_conversation.py` (LLM-facing) · `closing.py` · `pricing.py`
· `delivery.py` · `free_tier.py` · `rate_limiter.py` · `circuit_breaker.py`
· `monitor.py` · `referral.py` · `subscriptions.py` · `disposable_domains.py`
· `name_normalize.py` · `validator.py` · `config.py` (settings + fail-fast)
· `error_handler.py` · `migrate_state.py`

### Sub-packages
- **`api/`** — REST blueprints: `auth, billing, consent, contact, leads, metrics,
  plans, settings, subscription, usage`
- **`security/`** — `passwords` (Argon2id), `sessions`, `otp`, `csrf`
- **`src/channels/`** — SMS + Telegram adapters behind `ChannelAdapter`
- **`src/core/`** — shared HTTP clients, central orchestrator
- **`src/llm/`** — tiered router + prompt clamps
- **`verticals/`** — per-industry heuristics: `roofing`, `solar`, `hvac`
- **`tests/`** — 39 files, 241 test functions, plus `tests/evals/` and `tests/perf/`
- **`research/`** — this app's own research corpus (see §4)

`verticals` also appears as a **symlink at the repo root** pointing here, so
root-relative references resolve. It is tracked as a symlink; that is intentional.

---

## 4. Documentation and research — three places, know which is which

| Path | Holds | Authoritative for |
|---|---|---|
| `docs/` | `RUNBOOK.md`, `PROFITABILITY_MODEL.md`, `OSS_RESEARCH.md`, `IMPROVEMENT_ROADMAP.md`, `INTEGRATION_HANDOFF.md`, `UMAMI_SETUP.md`, `design.md`, `design-prompt.md` | operating the system, unit economics |
| `docs/design/` | `stitch-v1..v4/` — four generations of Stitch design exports, each with its `NOTES.md`. **v4 is the richest and latest.** | UI design source of truth |
| `research/` | `00-market-comps` … `09-analytics-monitoring` (market, OSS, security, compliance, economics, perf) + `s3-t*-*.json` (a 10-track audit sweep) | why decisions were made; prior findings |
| `roofing-lead-bot/research/` | `b1..b10-*.json`, `g1..g7-*.json`, `s1..s8-*.json`, `CONTEXT.md`, `SCRAPING_CONTEXT.md` | the app's own deep-dive corpus |
| `plans/` | `plan-v3-hardening-and-realization.json`, `remediation_execution_plan.json` | what was planned and what shipped |

**A prior audit already exists.** Before reporting a finding, grep `research/`
and `docs/` — several issues are already documented, and some are already fixed.
Re-reporting a closed issue wastes the audit.

---

## 5. `frontend/` — zero-build static UI

No bundler, no npm, no build step. `python3 -m http.server 3000 --directory frontend`
serves it; `?mock=1` runs it with no backend.

`index.html` (landing) · `pricing.html` · `how-it-works.html` · `contact.html`
· `consumer.html` · `chat.html` · `404.html` · `app/index.html` (contractor
dashboard — pipeline, paywall modal, meters) · `auth/index.html` (login,
register, SMS OTP) · `portal.html` · `design-audit.md`
· `assets/` — `api.js` (API client + mock mode), `styles.css`, `logo.svg`, `js/`, `fonts/`

---

## 6. `verify/` — owner acceptance scripts

`verify_1_2.py`, `verify_3.py`, `verify_4_5.py`, `verify_6_7.py`, `verify_8_9.py`,
`verify_10.py`. CI runs every one and fails the build on any non-zero exit. They
assert product behaviour, not unit internals — treat them as the owner's own
definition of "working".

---

## 7. Running it

```bash
cd roofing-lead-bot
.venv/bin/python -m pytest tests -v          # full suite
.venv/bin/python main.py serve --port 5001   # 5000 is taken by Helpotron on this box

cd .. && for f in verify/verify_*.py; do python3 "$f" || exit 1; done
```

Configuration: copy `.env.example` → `.env` **at the repo root** and fill it in.
`roofing-lead-bot/.env.example` is only a stub pointing here — the loader is
`env_file=(".env", "../.env")` (`config.py:34`) and the root is where the live
file actually is.

---

## 8. Known stale documentation — verify before believing

These were true once and are not now. They are listed rather than silently
patched so an audit can confirm the fix:

- `README.md` §2 says the LLM fallback is `deepseek/deepseek-v4-flash-vision-exp`
  — **retired alias**. The router (`src/llm/router.py`) uses `deepseek-chat` and
  `deepseek-v4.1-flash`.
- `README.md` §3 says the suite is "29 pytest tests" — it is **39 files / 241 tests**.
- `README.md` §4 and `roofing-lead-bot/.env.example` told you to put `.env` inside
  `roofing-lead-bot/`; the live file is at the root and always has been.
- `.env.example` lists nine keys no module reads (`COST_MODEL`, the three
  `STRIPE_*_PRICE_ID`s, `T2B_DAILY_LLM_BUDGET`, `T2B_ESCALATION_RATE_LIMIT`, both
  `UMAMI_*`, `TWILIO_ACCOUNT_ID`). They are marked in that file — either wire them
  up or delete them.

---

## 9. Conventions that will bite you

- **Files are often mode `444`/`555`** (read-only) by owner convention. `chmod u+w`
  to edit, then restore the mode. Git only tracks the exec bit, so this produces no
  spurious diff.
- **Do not add a second `.env`** in `roofing-lead-bot/`. It is first in the loader's
  tuple and would silently override the root one.
- **`state_store.py` owns the schema.** Migrations go through `main.py migrate`;
  hand-editing the DB will diverge it from the schema version table.
- **The DB is a persistent file, not a fixture.** Tests that assert on exact global
  row counts are fragile — use unique identifiers per run.
