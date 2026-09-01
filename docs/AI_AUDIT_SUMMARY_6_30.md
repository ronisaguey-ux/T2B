# AI Audit Summary: Roofing Lead Bot
**System Overview & Critical Focus Areas**

---

## SYSTEM FUNCTIONALITY

### Core Purpose
The Roofing Lead Bot is an automated B2B lead generation and engagement pipeline designed to identify, enrich, and qualify roofing companies in the Miami, Florida market. It integrates multiple LLM providers and third-party data sources to generate qualified leads for sales outreach via WhatsApp.

### End-to-End Workflow

**1. Lead Sourcing**
- Queries Apollo.io API for business contact data (people, emails, company domains)
- Uses parameterized search to target roofing industry verticals and geographic locations
- Retrieves batch leads with minimal filtering at source level

**2. Lead Filtering (AI-Powered)**
- Employs GPT-4o via OpenAI API to filter sourced leads against business criteria:
  - Must be roofing companies
  - Must operate in Miami, Florida
- Uses resilient JSON extraction with three fallback strategies (regex parsing → bracket balancing → raw text)
- Returns empty list on API failure (conservative fail-safe to prevent data contamination)

**3. Email Enrichment**
- Calls Findymail API to lookup missing email addresses using domain + name combinations
- Implements multi-threaded concurrent processing (max 5 workers) for throughput optimization
- Handles enrichment errors gracefully by preserving existing data

**4. Conversational Engagement**
- Receives inbound WhatsApp messages via Whapi webhook integration
- Maintains conversation history in Redis (86,400-second TTL per user)
- Routes messages through multi-model LLM orchestration:
  - **Candidate Generation**: Calls Gemini 2.0 Flash and Claude 3 Haiku in parallel
  - **Evaluation & Decision**: DeepSeek v4-Flash selects/merges best response
- Returns decision JSON with response text and intent classification
- Sends WhatsApp reply via Whapi outbound API

**5. Monetization & Closing**
- Integrates Stripe Payment Links for payment collection
- Provides Calendly booking stubs for appointment scheduling

### Infrastructure Components
- **Async Framework**: FastAPI + Uvicorn for webhook handling
- **Rate Limiting**: Token bucket algorithm for API throttling
- **Monitoring**: Decorator-based performance timing for bottleneck diagnosis
- **Error Handling**: Retry-with-backoff logic (max 2 retries, 1s base delay)

---

## CRITICAL AUDIT FOCUS AREAS

### 1. **AI Model Decision Quality & Bias**
- **Risk**: Multi-model routing (Gemini + Haiku → DeepSeek) lacks explicit guardrails for factual accuracy
- **Concern**: GPT-4o lead filtering may misclassify businesses (false positives/negatives) due to prompt injection or edge-case ambiguity
- **Audit Focus**:
  - Validate temperature=0 setting in filtering ensures deterministic behavior
  - Test classification accuracy on edge cases (roofers vs. roof contractors vs. construction companies)
  - Document model performance metrics (precision, recall) for regulatory compliance

### 2. **Third-Party API Dependency & Data Handling**
- **Risk**: System relies on Apollo.io, Findymail, OpenAI, OpenRouter, and Stripe APIs—failures cascade unpredictably
- **Concern**: Email enrichment stores "enrichment_error" strings vs. null, complicating downstream filtering
- **Audit Focus**:
  - Verify API contracts and SLA guarantees (timeouts, rate limits, fallback behavior)
  - Audit data flow: Are leads cached? Are API responses logged? Retention policy?
  - Check for data leakage: Confirm PII (emails, names, domains) not logged to monitoring/error traces

### 3. **Prompt Injection & Security**
- **Risk**: Lead data from Apollo.io is injected directly into GPT-4o prompts without sanitization
- **Concern**: Malformed lead data or adversarial input could break JSON extraction or trigger unintended behavior
- **Audit Focus**:
  - Test prompt injection: Can a company name like `"]}; DELETE FROM leads; //"` break filtering?
  - Validate all user inputs (Redis history, WhatsApp messages) are escaped before LLM calls
  - Review token bucket rate limiter logic—does it prevent API abuse?

### 4. **Consent & Privacy Compliance**
- **Risk**: Bot scrapes contact data (names, emails, company domains) from Apollo—unclear if enrichment/outreach complies with GDPR, CCPA
- **Audit Focus**:
  - Confirm Apollo.io data licensing permits scraping + email enrichment
  - Verify WhatsApp messaging has opt-in consent (TCPA compliance for US numbers)
  - Audit Stripe/Calendly integration—are users redirected with proper data handling disclosures?

### 5. **Data Accuracy & Model Hallucination**
- **Risk**: DeepSeek evaluation step may select a candidate response based on formatting rather than correctness
- **Concern**: If Gemini and Haiku produce conflicting intents, DeepSeek "merges" without validation—could produce false leads
- **Audit Focus**:
  - Implement ground truth validation: Sample conversations, verify decisions match human review
  - Audit Redis history—are conversations sanitized before model re-submission?
  - Test cascade failure: What happens if OpenRouter returns malformed JSON?

### 6. **Monitoring, Logging & Auditability**
- **Risk**: Error handling catches exceptions but doesn't guarantee forensic logging for regulatory review
- **Concern**: @timed decorator logs performance but unclear if sensitive data (lead details, conversation content) is logged
- **Audit Focus**:
  - Enforce structured logging with PII redaction
  - Confirm logs capture: API call timestamps, model selection logic, filtering decisions, rejection reasons
  - Verify log retention complies with data residency requirements

---

## SUMMARY OF RISKS (Priority Order)
1. **High**: Unvalidated AI filtering decisions + prompt injection vulnerabilities
2. **High**: Third-party API cascade failures + missing fallback strategies
3. **Medium**: Privacy/consent compliance for lead data + email enrichment
4. **Medium**: Model hallucination in multi-step LLM orchestration
5. **Low**: Rate limiting + performance monitoring adequacy

**Recommendation**: Implement a human-in-the-loop approval step for high-value leads before Stripe/Calendly outreach.
