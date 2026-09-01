# Roofing Lead Bot: Comprehensive System Overview & Audit Guide
**Version 2.0 – Updated Architecture & AI Integration Audit Summary**

---

## EXECUTIVE SUMMARY

The **Roofing Lead Bot** is a sophisticated, production-grade B2B lead generation and real-time sales engagement platform that combines web scraping, AI-driven lead qualification, email enrichment, and WhatsApp-based conversational sales. The system orchestrates multiple third-party APIs (Apollo.io, Findymail, OpenRouter, Stripe, Calendly) and leverages large language models (GPT-4o-mini, Claude 3 Haiku) to automate lead identification, filtering, enrichment, and customer engagement across a persistent SQLite-backed state management layer.

The system is production-ready with explicit security hardening: HMAC webhook validation, prompt injection mitigation, CSV injection prevention, concurrent error isolation, and structured logging. This document provides auditors with a complete technical roadmap.

---

## ARCHITECTURE OVERVIEW

### High-Level Data Flow

```
Apollo.io (Lead Sourcing)
    ↓ [scrape_apollo_leads()]
Validation & Deduplication
    ↓ [Pydantic LeadSchema]
Lead Filtering (GPT-4o-mini via OpenRouter)
    ↓ [filter_leads() with concurrency control]
Email Enrichment (Findymail API)
    ↓ [enrich_emails() with thread pool]
SQLite State Store (user_state.db)
    ↓ [get_user_state() / save_user_state()]
WhatsApp Webhook (Whapi)
    ↓ [HMAC validation, message extraction]
Conversational AI (GPT-4o-mini via OpenRouter)
    ↓ [generate_response() with intent classification]
Payment/Booking Closing
    ↓ [Stripe PaymentLink / Calendly]
```

### Core Components

#### 1. **Lead Sourcing (lead_sourcing.py)**
- **Function**: Retrieves B2B contact records from Apollo.io for roofing companies in target geographies
- **Key Features**:
  - Mock implementation with realistic adversarial test cases (SQL injection, XSS payloads, null entries)
  - Three-stage pipeline: sanitize → deduplicate → validate
  - **Sanitization** escapes CSV injection characters (=, +, -, @) with leading quote
  - **Deduplication** uses compound key (company_domain + phone_number)
  - **Validation** enforces Pydantic LeadSchema with field type checking
- **Security**: Handles None values gracefully, strips whitespace, limits field length (500 chars)
- **Audit Focus**: Verify Apollo.io API calls use authenticated requests; confirm data retention policies comply with data residency requirements

#### 2. **Lead Filtering (ai_filter.py)**
- **Function**: LLM-powered binary classification of leads against business criteria
- **Key Components**:
  - **Concurrency Model**: Semaphore-based concurrency control (default max_concurrency=10, chunk_size=50)
  - **Caching Strategy**: In-memory LRU cache (1024 entries) keyed by SHA256(lead) + criteria; cache misses trigger API call
  - **JSON Extraction**: Three-strategy fallback parser (regex code blocks → bracket balancing → raw text)
  - **Pydantic Schema**: Enforces structured output {keep: bool, reason: str}
  - **Temperature**: Set to 0 for deterministic filtering
  - **Model**: GPT-4o-mini via OpenRouter
- **Failure Handling**: Individual lead failures logged and skipped; process continues for remaining leads
- **Audit Focus**:
  - Validate cached decisions expire on config change (currently no TTL—infinite cache)
  - Test prompt injection: Can adversarial lead data (e.g., "}}; DO OPPOSITE; {{") flip decisions?
  - Verify JSON extraction doesn't introduce XSS or injection vulnerabilities

#### 3. **Email Enrichment (lead_enrichment.py)**
- **Function**: Lookup missing email addresses via Findymail API using (domain, first_name, last_name)
- **Concurrency**:
  - **Sync Version**: ThreadPoolExecutor with default 5 workers
  - **Async Version**: asyncio.Semaphore with default 10 concurrency
- **Retry Logic**: Exponential backoff (3 retries, 2s base delay, 3x backoff factor, 30s max)
  - Only retries on transient errors (429, 502-504)
  - Non-retryable errors (4xx auth/validation) fail-fast
- **Enrichment Status Tracking**: Records "found", "not_found", "error" per lead
- **Audit Focus**:
  - Verify Findymail API rate limits (429 handling)
  - Confirm email addresses are encrypted at rest in SQLite
  - Test timeout behavior (10s per request)
  - Audit error telemetry—are failed enrichments flagged for manual review?

#### 4. **State Management (state_store.py)**
- **Backend**: SQLite with Write-Ahead Logging (WAL) + PRAGMA synchronous=NORMAL
- **Schema**: Single table `user_state(user_number TEXT PRIMARY KEY, state_json TEXT, updated_at TEXT)`
- **Concurrency**:
  - Thread-local connections with check_same_thread=False
  - WAL mode allows concurrent readers + single writer
  - BEGIN IMMEDIATE for exclusive locks on multi-user writes
- **Data Structure**:
  - Per-user JSON: {context, name, email, enrichment_status, ...}
  - Context field stores conversation history (rolling max 2048 chars)
- **Cleanup**: `cleanup_connections()` must be called on app shutdown
- **Audit Focus**:
  - Verify WAL checkpoint strategy (manual vs. automatic)
  - Test concurrent write scenarios (simultaneous webhook + background task)
  - Confirm SQLite file permissions restrict access (mode 0600)
  - Audit backups: Are database snapshots encrypted? Retention policy?

#### 5. **WhatsApp Webhook & Conversation (app.py, ai_conversation.py)**
- **Webhook Handler** (`/whatsapp-webhook`, POST):
  - **HMAC Validation**: Compares X-Whapi-Signature against HMAC-SHA256(body, WHAPI_TOKEN)
  - **Parsing**: Extracts (user_number, message_text) from Whapi JSON payload
  - **Context Loading**: Retrieves 2048-char conversation history from SQLite
  - **Intent Recognition**: Routes to payment/booking if keywords detected ("1"/"buy", "2"/"schedule")
  - **Fallback**: General conversation for other inputs
  - **State Update**: Appends new message to context, persists to SQLite
- **Conversation LLM** (`generate_response()`):
  - **Model**: GPT-4o-mini via OpenRouter with temperature=0
  - **System Prompt**: Parametrized by vertical/location (default "roofing"/"Miami")
  - **Input Validation**:
    - Message sanitization removes control chars (0x00-0x08, 0x0E-0x1F) but preserves \n, \t
    - Caps message length at 1000 chars
  - **Context Window**: Rolling 6-turn history (max 2048 chars)
  - **Output Format**: Enforced JSON {response, intent} via response_format param
  - **Intents**: question | interest | schedule | buy | ignore
  - **Fallback**: Returns generic CTA if API fails
- **Async Implementation**:
  - Singleton httpx.AsyncClient with connection pooling (10 keep-alive, 50 total)
  - 20s timeout: 10s connect, 18s read
  - Sync wrapper uses concurrent.futures.ThreadPoolExecutor (2 workers) for legacy Flask compatibility
- **Audit Focus**:
  - Test HMAC bypass: Can attacker forge valid signatures?
  - Verify control character stripping doesn't break legitimate Unicode
  - Confirm context rolling doesn't lose critical conversation state
  - Test intent misclassification scenarios

#### 6. **Payment & Booking Closing (closing.py)**
- **Stripe PaymentLink**:
  - Creates pre-configured payment links with idempotency key (SHA256 hash of tier+amount+currency+description)
  - Supports service tiers: basic ($50), premium ($150), emergency ($250)
  - Retry logic: 2 attempts with 1s backoff on transient errors
  - Returns "stripe_error_url" fallback on failure
- **Calendly Booking**:
  - Constructs shareable booking link with URL-encoded name/email parameters
  - Base URL configurable via CALENDLY_BASE_URL environment variable
- **Audit Focus**:
  - Verify Stripe webhook security (validate payment completion)
  - Confirm idempotency keys prevent duplicate charges
  - Audit Calendly URL construction—does it escape special characters?

---

## SECURITY HARDENING FEATURES

### Input Validation & Sanitization

1. **Prompt Injection Prevention**:
   - Control character removal (0x00-0x1F except \n, \t)
   - Brace escaping: `{` → `\{`, `}` → `\}`
   - Max field length caps (500 for lead data, 1000 for messages)

2. **CSV Injection Prevention**:
   - Escapes leading formula characters (=, +, -, @) with single quote
   - Applied during lead sourcing sanitization

3. **Webhook Signature Validation**:
   - HMAC-SHA256 verification of Whapi requests
   - Rejects unsigned requests with 403 Forbidden
   - Optional (skipped if WHAPI_TOKEN not set, with warning log)

4. **JSON Parsing Resilience**:
   - Three-strategy extraction with graceful fallbacks
   - Avoids eval() or unsafe pickle deserialization

### Error Handling & Isolation

- **Concurrent Failure Isolation**: Individual lead filtering failures don't block sibling leads
- **Transient Retry Logic**: Exponential backoff with full jitter prevents thundering herd
- **Graceful Degradation**: 
  - Failed enrichment → empty email string (not error marker)
  - Failed conversation → generic CTA response
  - Failed payment → "stripe_error_url" placeholder

---

## CONFIGURATION & SECRETS MANAGEMENT

### Environment Variables (config.py)

**Required**:
- `OPENROUTER_API_KEY` (format: sk-or-*)
- `STRIPE_SECRET_KEY` (format: sk_test_* or sk_live_*)
- `APOLLO_API_KEY`
- `CALENDLY_BASE_URL`
- `FINDYMAIL_API_KEY`

**Optional**:
- `WHAPI_TOKEN` (webhook signature validation)
- `WHAPI_CHANNEL_ID` (message routing)

**Validation**:
- Startup fails if required keys missing (raises EnvironmentError)
- Lightweight format validation (warnings for mismatched prefixes)
- Frozen dataclass prevents accidental mutation

### Audit Focus**:
- Verify secrets stored in encrypted vault (not .env file in version control)
- Confirm .env.example doesn't contain real credentials
- Test startup with missing keys—verify error messages don't leak partial secrets

---

## OBSERVABILITY & MONITORING

### Logging

- **Structured Logging**: Python logging with ISO timestamp + logger name + level + message
- **Audit Trail**: Captured events:
  - Lead filtering decisions (keep/reject reasons)
  - API call timing (@timed decorator)
  - Retry events (backoff delay, exception type)
  - State persistence (user count, error conditions)
  - Webhook validation (signature failures)

### Performance Monitoring

- **@timed Decorator**: Logs execution time for:
  - `filter_leads()`, `enrich_emails()`, `create_stripe_payment_link()`
- **Concurrency Metrics**: Semaphore count, queue depth (implicit via logs)

### Audit Focus**:
- Verify PII redaction in logs (confirm email addresses hashed, not logged in plaintext)
- Check log retention policy (rotation, archival, deletion schedule)
- Audit centralized logging endpoint (CloudWatch, Datadog, etc.)

---

## DATA PRIVACY & COMPLIANCE CONSIDERATIONS

### Data Retention

1. **Lead Data**: Stored in SQLite; retention policy not explicitly defined
   - **Recommendation**: Implement automatic purge after 90 days or on user opt-out
2. **Conversation History**: Per-user context stored in state_json (max 2048 chars)
   - **Recommendation**: Automatic cleanup after 30 days or user deletion
3. **Payment Records**: Stripe maintains transaction history; Calendly stores booking data
   - **Recommendation**: Align with Stripe/Calendly SLAs; confirm GDPR data export compliance

### Consent & Legal

- **Apollo.io Data Licensing**: Verify terms permit web scraping + email enrichment
- **GDPR Compliance**:
  - Confirm legitimate interest basis for unsolicited WhatsApp outreach
  - Implement right-to-be-forgotten (delete user state on request)
  - Audit data processing agreement with OpenRouter / Stripe
- **TCPA Compliance**: Verify WhatsApp messages don't violate telemarketing regulations
  - **Recommendation**: Require explicit opt-in before first message; include unsubscribe link

---

## DEPLOYMENT & OPERATIONAL CONSIDERATIONS

### Server Setup

- **Framework**: Flask (development) or Waitress (production)
- **Port**: 5000 (HTTP)
- **Concurrency**: Waitress with 8 threads (production mode)
- **Database**: SQLite file-backed (user_state.db); no external DB required

### High-Availability Gaps

1. **No Distributed Lock**: Multiple server instances can cause state conflicts
   - **Fix**: Migrate SQLite to PostgreSQL or add Redis-based locking
2. **No Message Queue**: Webhook processing is synchronous; failures block response
   - **Fix**: Decouple with Celery + Redis (async task queue)
3. **No Disaster Recovery**: No WAL checkpoint automation
   - **Fix**: Implement automated SQLite backups + point-in-time recovery

---

## AUDIT CHECKLIST

### Security
- [ ] HMAC webhook validation cannot be bypassed (test with tampered signature)
- [ ] Prompt injection payloads are blocked (test control chars + brace escaping)
- [ ] CSV injection payloads are escaped (test =1+2, @formula in company field)
- [ ] Secrets not logged or exposed in error messages
- [ ] SQLite file permissions restrict to owner (mode 0600)

### Data Quality
- [ ] Lead deduplication works correctly (same domain + phone → single record)
- [ ] Validation schema catches invalid email/phone formats
- [ ] Filtering decisions are reproducible (temp=0, cache behavior validated)
- [ ] Enrichment error rates monitored and alerted

### Compliance
- [ ] Data retention policy documented and enforced
- [ ] GDPR right-to-be-forgotten implemented (delete user state endpoint)
- [ ] Consent tracking for WhatsApp messaging (audit Whapi integration)
- [ ] Third-party data processing agreements in place (Apollo, Stripe, OpenRouter)

### Operational
- [ ] Production deployment uses Waitress (not Flask debug mode)
- [ ] Logging centralized with PII redaction
- [ ] Database backups automated and tested
- [ ] Error alerts configured (failed webhooks, API timeouts)
- [ ] Capacity planning: concurrent webhook load testing
- [ ] Recovery procedure documented (corrupt state.db, API outages)

### AI/ML Governance
- [ ] Lead filtering temperature=0 enforced (no randomness)
- [ ] Model switching (e.g., GPT-4o vs GPT-4o-mini) logged for audit trail
- [ ] Intent classification accuracy baseline established (test set)
- [ ] False positive rate for filtering monitored (% of rejected leads that should keep)
- [ ] Conversation hallucination risk assessed (fact-check CTA responses)

---

## SUMMARY OF KEY CHANGES FROM V1

| Aspect | V1 | V2 |
|--------|----|----|
| Framework | Async (FastAPI/Uvicorn + Redis) | Sync Flask + SQLite |
| State Backend | Redis (ephemeral) | SQLite (persistent) |
| Filtering | Multi-model (Gemini+Haiku→DeepSeek) | Single model (GPT-4o-mini) |
| Conversation | Multi-model orchestration | Single model (GPT-4o-mini) |
| Webhook Auth | Optional | HMAC-SHA256 (required) |
| Error Handling | Redis-based caching, empty list fallback | Concurrent isolation + individual fallbacks |
| Secrets | Config dataclass (immutable) | Config dataclass (immutable) |
| Observability | @monitor decorator | @timed + structured logging |

**Improvements**:
- Persistent state (SQLite) eliminates session loss on restart
- Simpler orchestration (single LLM per task) reduces cascade failures
- Explicit HMAC validation hardens webhook security
- Concurrent failure isolation (errors in one lead don't block others)

**Risks Introduced**:
- SQLite lacks distributed locking; multi-instance deployments need external coordination
- No message queue; webhook processing is blocking (high-latency webhook responses)
- Conversation context capped at 2048 chars (multi-turn continuity risk)

---

## RECOMMENDED NEXT STEPS FOR AUDITOR

1. **Code Review**: Line-by-line validation of sanitization + HMAC logic
2. **Penetration Testing**: Prompt injection, webhook forgery, SQLite extraction
3. **Load Testing**: 100 concurrent webhooks; measure response time + error rate
4. **Data Privacy Audit**: Verify GDPR/CCPA compliance + consent flow
5. **Third-Party Audits**: Request SOC2 reports from OpenRouter, Stripe, Apollo.io
6. **Incident Response Plan**: Document escalation for API outages, data breaches, webhook floods
