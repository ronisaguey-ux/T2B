# Roofing Lead Bot — Codebase Summary

## What It Is

**Roofing Lead Bot** is an AI-powered, multi-vertical lead generation and sales automation platform built in Python. It automates the full lifecycle of B2B lead sourcing, enrichment, qualification, outreach, conversation, and closing — primarily targeting home-service contractors (roofing, HVAC, solar). The system integrates with WhatsApp (via Whapi.cloud), Stripe (payments), Calendly (scheduling), Apollo.io (lead data), Findymail (email enrichment), and OpenRouter (LLM inference via GPT-4o-mini).

## Core Architecture

The application is structured as a Flask web server (`app.py`) that receives WhatsApp webhook messages from Whapi.cloud, processes them through an intent-classification LLM pipeline, manages persistent user state in SQLite (with WAL journaling for concurrent safety), and dispatches outbound messages via a background daemon thread.

### Main Pipeline (source → sale)

1. **Lead Sourcing** (`lead_sourcing.py`) — Reads leads from CSV or Apollo mock data, sanitizes against CSV injection attacks, deduplicates by company domain + phone, and validates against a Pydantic `LeadSchema`.

2. **Email Enrichment** (`lead_enrichment.py`) — Fills missing email addresses via Findymail's API, with both synchronous (`ThreadPoolExecutor`) and asynchronous (`asyncio.Semaphore`) implementations, retry decorators, and timing metrics.

3. **AI Filtering** (`ai_filter.py`) — Uses OpenRouter (GPT-4o-mini) to classify each lead as keep/discard against configurable criteria. Features TTL-based caching (1-hour), structured Pydantic output, concurrency control, chunked batch processing, and three-tier JSON extraction fallback.

4. **WhatsApp Outreach** (`whatsapp_messaging.py`, `start_outreach.py`) — Sends messages via Whapi.cloud API with an HTTPX client singleton, retry/backoff, and a background drain worker that polls the SQLite `outbound_messages` queue and retries failed deliveries up to 5 times. Strict allow-listing prevents cold outreach to non-sandbox numbers.

5. **Conversational AI** (`app.py` + `ai_conversation.py`) — Webhook endpoint validates HMAC signatures, enforces per-user token-bucket rate limiting (10 burst, 1 token/s), loads persistent conversation context from SQLite, and calls the LLM for intent classification (`buy`, `schedule`, `question`, `interest`, `ignore`). Supports a rolling 6-turn conversation window capped at 2048 characters.

6. **Closing** (`closing.py`) — Generates Stripe payment links with idempotency keys and product tiers (basic/premium/emergency). Provides Calendly booking links with pre-filled name/email.

7. **Supervisor Handoff** (`supervisor_handoff.py`) — Discovery session flow for high-intent leads, collecting structured field data via an LLM-driven conversation.

### Infrastructure & Cross-Cutting

- **State Store** (`state_store.py`) — SQLite backend with WAL journaling, per-thread connections (thread-safe via `threading.local()`), `BEGIN IMMEDIATE` write locking, and a background WAL checkpoint thread every 5 minutes. Includes multi-tenant schema expansion with `tenant`, `lead`, `subscription`, `referral`, and `audit_log` tables.

- **Error Handling** (`error_handler.py`) — Generic `retry_with_backoff` decorator with decorrelated jitter, configurable max retries (default 3), and retryable exception types (ConnectionError, TimeoutError).

- **Circuit Breaker** (`circuit_breaker.py`) — Monitors OpenRouter failure count; after exceeding a threshold, the system falls back to a static reply rather than making API calls.

- **Rate Limiter** (`rate_limiter.py`) — Token bucket implementation with configurable capacity and fill rate, used per-user in the webhook handler.

- **Monitoring** (`monitor.py`) — Timing decorator (`@timed`) that logs execution duration; trace ID management for request correlation.

- **Validator** (`validator.py`) — Pydantic `LeadSchema` with phone-number regex validation.

- **Pricing Engine** (`pricing.py`) — Defines 6 subscription tiers (Free, Pay-Per-Use, Starter 5×$10, Starter 5×$30, Pro 5×$80, Enterprise) and 3 lead-quality levels (Budget/$10, Standard/$30, Premium/$80) with dataclass-driven pricing logic.

- **Subscription Management** (`subscriptions.py`) — Creates/reads subscriptions via SQLite, tracks monthly lead usage against limits, and logs purchase audit trails.

- **Free Tier** (`free_tier.py`) — Grants one initial free lead per tenant.

- **Referral System** (`referral.py`) — Discount codes with configurable percentages tracked in the `referral` table.

- **Vertical Configs** (`verticals/`) — Abstract `VerticalConfig` base with concrete implementations for roofing, HVAC, and solar. Each defines validation keywords, lead-scoring heuristics, and LLM filter prompts tailored to the vertical.

- **Configuration** (`config.py`) — An immutable frozen-dataclass `APIKeys` loaded from environment with strict validation (fail-fast on missing required keys, format warnings for Stripe/OpenRouter keys). 5 required + 2 optional environment variables.

## Current State & Audit Context

The codebase is functionally complete but has been thoroughly audited (the `Kimi_tomer_audit_6_26.md` identified ~24 bugs and findings). A set of planning documents (`AUDIT_FEEDBACK_&_ROADMAP.md`, `AUDIT_TRANSFORMATION_PROMPT.md`, `10_STEP_IMPLEMENTATION_PLAN_SAMPLE.md`) outlines a 10-step remediation roadmap covering: config & dependency hardening (Step 1), webhook HMAC security (Step 2), JSON-to-SQLite state migration (Step 3), client pooling (Step 4), error handling improvements (Step 5), testing infrastructure (Step 6), observability (Step 7), async batch operations (Step 8), singleton patterns (Step 9), and response caching (Step 10). The estimated full remediation effort is ~25–30 hours.

## Key Technical Highlights

| Aspect | Detail |
|--------|--------|
| **Runtime** | Python 3.10+, Flask, Waitress (production), SQLite + WAL |
| **AI Stack** | OpenRouter → GPT-4o-mini, structured JSON output, TTL caching |
| **Messaging** | Whapi.cloud REST API, HMAC-signed webhooks, queued outbound drain worker |
| **Payments** | Stripe Payment Links with idempotency keys |
| **Data Layer** | SQLite with thread-local connections, WAL mode, `BEGIN IMMEDIATE` writes |
| **Multi-tenancy** | Schema expansion for tenant/lead/subscription/referral/audit_log tables |
| **Resilience** | Circuit breaker, exponential backoff with jitter, token-bucket rate limiting |
| **Testing** | Pytest suite (`tests/conftest.py`, `tests/test_state_store.py`) |
| **Verticals** | Roofing (primary), HVAC, Solar — with pluggable configs |