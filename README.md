# T2B
lead gen algp

AI-powered lead generation & sales automation platform (Python/Flask). Automates the full
lifecycle of B2B lead sourcing, enrichment, qualification, outreach, conversation, and
closing — targeting home-service contractors (roofing, HVAC, solar) via WhatsApp
(Whapi.cloud), with Stripe payments, Calendly scheduling, Apollo.io lead data, Findymail
email enrichment, and OpenRouter LLM inference.

> Legacy restore (2026-09-01): this folder was never on a repo; archived from
> `tomer_algorithm_local`. Secrets live ONLY in `.env` (gitignored); `.env.example`
> documents the required variables.

## Layout

- **`roofing-lead-bot/`** — the application. Flask webhook server + pipeline modules
  (`ai_conversation`, `ai_filter`, `lead_sourcing`, `lead_enrichment`, `closing`,
  `state_store`, `subscriptions` …). `src/` holds the layered core (api / config /
  core / llm / modules), `verticals/` holds per-industry validation (roofing, hvac,
  solar). `venv/`, caches and local state (`.env`, `*.db`, `user_state.json*`) are
  gitignored — install with `pip install -r requirements.txt`.
- **`docs/`** — the full audit & planning corpus from 6/26–6/30 (Kimi / DeepSeek /
  Gemini / Claude audits, 10-step implementation plan, expansion & monetization
  strategy, AI audit summaries).
- **`verify/`** — the per-step verification scripts (`verify_1_2.py` … `verify_10.py`).
  (FRED/FMP + alt data), kept alongside as it lived in the same archive.
- **`README_T2B.md`** — the original long-form readme (architecture deep-dive).

## Quick start

```bash
cd roofing-lead-bot
python -m venv venv && source venv/bin/activate   # or venv\Scripts\activate on Windows
pip install -r requirements.txt
cp .env.example .env          # then fill in real keys
python main.py                # or uvicorn app:app
```
