# Open Source Alternative & API Lean Architecture Research
**Document Version:** 1.0  
**Core Directive:** Cap external paid third-party SaaS APIs to ≤ 4 providers; evaluate self-hostable OSS replacements.

---

## 1. Approved External Paid API Envelope (Strictly ≤ 4 Providers)

To maximize reliability, operational simplicity, and gross margins while minimizing third-party vendor lock-in, T2B Engine standardizes on exactly four production external services:

1. **Twilio:** Outbound SMS initiation, 10DLC compliance, and Twilio Verify OTP fallback.
2. **Telegram Bot API:** High-throughput 2-way conversational messaging (Free tier / zero per-message charges).
3. **OpenRouter:** Unified gateway to cost-effective foundational models (DeepSeek-V3, Claude 3 Haiku, Gemini Flash).
4. **Stripe:** Connect, Checkout payment links, customer billing, and webhooks.

*Note: Legacy Whapi / WhatsApp aggregator APIs, proprietary enrichment scrapers, and extraneous middleware have been completely eradicated from the codebase.*

---

## 2. Decision Matrix: Proprietary APIs vs OSS / Self-Hostable Alternatives

| System Component | Current Proprietary API | OSS / Self-Hostable Alternative | Evaluation & Trade-offs | Recommendation |
|------------------|-------------------------|---------------------------------|-------------------------|----------------|
| **LLM Inference** | OpenRouter (DeepSeek / Anthropic) | **vLLM / Ollama** running DeepSeek-R1-Distill-Qwen or Llama-3.1-8B | Self-hosting requires dedicated GPU instances ($350+/mo for an A10G/L4). OpenRouter token pricing for DeepSeek is $0.14/1M tokens ($0.00042 per lead). | **Stay with OpenRouter** until monthly volume exceeds 25,000 leads. |
| **Messaging Handoff**| Legacy WhatsApp / Whapi ($60/mo + bans) | **Telegram Bot API** (Official Bot API / MTProto) | Whapi carried massive account ban risks, non-standard webhooks, and recurring fees. Telegram Bot API provides official webhooks, unlimited messages, zero per-turn fees, and rich inline keyboards. | **Standardized on Telegram Bot API** (Native, zero recurring cost). |
| **SMS Gateway** | Twilio Messaging | **Kannel / Telnyx / Gammu** | Telnyx offers marginally cheaper SMS ($0.004 vs $0.0079), but Twilio has superior 10DLC carrier deliverability and global verification redundancy. | **Retain Twilio** as the sole verified carrier SMS provider. |
| **Database & Cache** | Managed Aurora / Redis Cloud | **SQLite 3 (WAL mode) — Embedded Store** | SQLite with WAL mode, busy timeout (5000ms), and automated checkpoints handles > 2,000 queries/sec with zero cloud hosting bills. Redis was dropped to enforce the single state-store directive and eliminate daemon overhead. | **Unified SQLite WAL persistent store** (100% OSS, zero daemon overhead). |
| **Task Queue & Scheduler** | Celery + RabbitMQ SaaS | **APScheduler / ThreadPoolExecutor / SQLite Outbound Table** | Avoids heavy daemon dependencies and message broker operational overhead. ThreadPoolExecutor + DB state provides complete transactional reliability. | **In-process SQLite outbound table + threadpool** (100% OSS). |
| **Auth & Sessions** | Auth0 / Clerk ($0.02+/MAU) | **argon2-cffi + itsdangerous** signed cookies | Auth0 introduces external latency, vendor lock-in, and monthly active user penalties. Argon2id + signed session tokens provide cryptographically robust OWASP compliance locally. | **Zero-cost local cryptography** (100% OSS). |
| **Lead Enrichment** | Apollo / Findymail ($99+/mo) | **OSS Local Scrapers + Public Property Appraiser DBs** | County GIS and building permit databases (e.g. Miami-Dade, Broward, Palm Beach) provide free open data APIs. | **Transition to local County GIS parsers** as volume scales. |

---

## 3. Migration Roadmap to Zero-SaaS Footprint

When monthly recurring lead qualification exceeds 50,000 conversations:
1. **Self-Host vLLM:** Deploy an 8B quantized model (e.g. `Llama-3.1-8B-Instruct-AWQ`) on a single rented GPU instance ($180/mo RunPod/Lambda), reducing inference costs from $0.008/lead to $0.0005/lead.
2. **County Public Records Automation:** Ingest municipal property tax and permit filings directly via Python BeautifulSoup / Polars ETL jobs, completely eliminating lead data vendor licenses.
