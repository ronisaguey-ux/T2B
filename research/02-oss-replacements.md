# T2B — Open-Source Replacements for Paid Stack (Research #3 of 10)

Date: 2026-09-02 · Scope: replace/expand the paid parts of T2B (Flask 3.1 + SQLite; Twilio SMS; Telegram bot; OpenRouter LLM; Stripe; Apollo + Findymail enrichment; Calendly; vanilla-JS frontend).

All facts below were checked today via GitHub repo search and web search. Repo grounding: `roofing-lead-bot/config.py` (OPENROUTER_API_KEY, STRIPE_SECRET_KEY, TWILIO_ACCOUNT_SID/AUTH_TOKEN/MESSAGING_SID, APOLLO_API_KEY, FINDYMAIL_API_KEY, CALENDLY_BASE_URL), `src/core/clients.py` (OpenRouter Bearer + Apollo X-Api-Key headers), `lead_enrichment.py` (Findymail `api.findymail.com/v1/search` behind a circuit breaker), `src/channels/sms.py` (twilio.request_validator + twilio.rest), `app.py`/`closing.py` (Calendly booking LINK only — no Calendly API call), `scripts/t2b_alert.sh` + `scripts/t2b_backup.sh` (the only monitoring today).

---

## 0. Estimated current spend at low traffic (~1,000 leads/mo) — the baseline the math below uses

| Paid service | What it costs | Est. T2B usage / mo | Est. $ / mo |
|---|---|---|---|
| OpenRouter | token pricing + 5.5% credit fee (min $0.80) | ~4–8M tokens for screening + filtering | $1–8 |
| Twilio SMS | ~$0.0083–0.01 per US msg (inbound too) + carrier fees; 10DLC registration one-time | ~3–6k messages (completion/conversation mix) | $25–60 |
| Apollo | credits/free quota; paid tiers from ~$49/mo for API access | person/company lookups | $0–49 |
| Findymail | per-verified-email credits (~$0.02+ each) | ~300–1,000 emails | $8–25 |
| Calendly | Free = 1 event type; Standard ~$10–12/seat/mo | 1 event type, low volume | $0–12 |
| Stripe | 2.9% + 30¢ per card transaction | pay-per-lead checkouts | ~$2–15 (fees, unavoidable with cards) |
| **Total recurring** | | | **~$40–165/mo** |

**Key insight up front:** at this traffic, the LLM bill is already only $1–8/mo. The money is in Twilio volume, enrichment credits, and subscriptions — not inference. The migration plan below is weighted accordingly.

---

## 1. Master matrix (paid service | OSS alternative | repo | license | cost to run | effort | verdict)

| Paid service | OSS alternative (primary) | Repo | License | Cost to run | Effort (days) | Verdict |
|---|---|---|---|---|---|---|
| **OpenRouter (LLM)** | Ollama + Llama 3.2 3B (Q4, CPU-OK) as first-pass filter | `ollama/ollama`, model: Meta `llama3.2:3b` | Ollama MIT; Llama 3.2 = Llama Community License (commercial OK) | $0 (server you already run; needs ~4 GB RAM, ~25–45 tok/s on CPU) | 2–3 | **HYBRID — replace ~70–80% of calls now; keep OpenRouter fallback** |
| OpenRouter (LLM) | Ollama + Qwen3-8B (structured JSON mode, multilingual) | `ollama/ollama` + Alibaba `qwen3:8b` | Apache-2.0 | $0 marginal + 6–8 GB VRAM (RTX 3060/4060) if you want speed; CPU is slow at 8B | 3 | HYBRID — upgrade from 3B only if a GPU already exists |
| OpenRouter (LLM) | vLLM + gpt-oss-20b (MoE, best classifier at this size) | `vllm-project/vllm`, model: OpenAI `gpt-oss-20b` | Apache-2.0 | 14–16 GB VRAM (RTX 4080/rented ~$0.30–0.70/hr = $200–500/mo equivalent) | 3–4 | NOT YET — only at ~10x current traffic; cheaper to keep paying |
| OpenRouter (LLM) | llama.cpp | `ggml-org/llama.cpp` | MIT | $0; no-frills binary, no daemon | 2–3 | Alternative to Ollama on very small boxes |
| **Twilio SMS** | Telegram-first routing (already built; enforce harder) | `python-telegram-bot/python-telegram-bot`, `LonamiWebs/Telethon` | LGPL-3 / MIT-ish | $0 (Bot API free) | 1 | **KEEP Twilio — no realistic free US SMS path; win by moving volume off it** |
| Twilio SMS | PlaySMS (+ Kannel/Jasmin/gammu underneath) | `playsms/playsms` | GPL-3.0 | $0 software + US SIM card modem, or still-paid SMPP aggregator | 10+ (hardware, SMS law, deliverability) | **DO NOT** — US reality: PlaySMS is a UI layer; transport still costs money or a SIM farm |
| Twilio SMS | Kannel / smstools / Jasmin | `pruiz/kannel` / `unixsms/smstools` / `jasminsms/jasmin` | GPL-2.0 / GPL-2.0 / AGPL-3.0 | $0 software; same transport problem | 10+ | **DO NOT** — same verdict as PlaySMS |
| Twilio SMS | WhatsApp via unofficial bot (free-ish channel) | `pedroslopez/whatsapp-web.js`, `tulir/whatsmeow` | Apache-2.0 / GPL-3.0 | $0 (unofficial; policy-breach + ban risk) | 2–3 | OPTIONAL only where Telegram already lost the user — high risk |
| **Apollo / Findymail (enrichment)** | python-email-validator + dnspython MX/SMTP probe + permutation scoring | `JoshData/python-email-validator` | MIT | $0 | 2–3 | **REPLACE the per-credit calls for low-value leads; keep Apollo credits for top-value only (HYBRID)** |
| Apollo / Findymail | MailFinder (OSINT name→email, pattern-based) | `mishakorzik/MailFinder` | verify license before use | $0 | 2 | Research-grade; port the pattern logic rather than adopting wholesale |
| Apollo / Findymail | validate-email-bulk (self-host verifier, Redis) | `skulltech/validate-email-bulk` | MIT (verify) | $0 | 2 | Secondary — big-project, some enterprise-flavored glue |
| **Calendly** | cal.diy / running cal.com self-hosted | `calcom/cal.diy` (formerly `calcom/cal.com`) | MIT (relicensed Apr 2026) | $0 software | 5–10 dev + mail/permissions | **DO NOT migrate yet — cal.com went closed-source Apr 2026; only a "personal/non-production" fork remains, key features were deleted not gated** |
| Calendly | nakupenda (small MongoDB+Node OSS scheduler) | `hakunamadata/nakupenda` | MIT | $0 + Mongo | 3–4 | HYBRID — only if you want true self-host; Calendly free tier is fine today |
| Calendly | Easy!Appointments (PHP/MySQL, mature) | `alextselegidis/easyappointments` | GPL-3.0 | $0 + MySQL | 4–5 | Backlash alternative — good if a human admin panel matters |
| **Stripe** | BTCPay Server (0% fees) | `BTCPayServer/btcpayserver` + `btcpayserver/btcpayserver-doc` | MIT | $0 (+ $10+/mo to run, or ~$10/mo shared host) | 4–6 | **KEEP Stripe as primary** (cards are what roofing buyers expect). Add BTCPay as an optional no-fee channel if any customer wants it — not a replacement |
| Stripe | LNbits (Lightning pay-per-lead micro) | `lnbits/lnbits` | MIT | $0 + LN node, or ~$3–5/mo on a community server | 4–6 | NOT NOW — crypto adoption on roofing leads ≈ 0% |
| **Analytics (if any paid/GA)** | Umami (privacy-first, goal events) | `umami-software/umami` | MIT | $0; 1 container + Postgres; ~500 MB RAM idle | 0.5–1 | **ADD/REPLACE — best fit for a Flask+vanilla app** |
| Analytics | PostHog (OSS core) | `PostHog/posthog` | MIT (core) | Heavy: needs ClickHouse+Postgres+Redis+Kafka; multi-GB RAM | 3–4 | SKIP at T2B scale — overpowered |
| Analytics | Plausible Community Edition | `plausible/analytics` (CE) | AGPL-3.0 (open core) | 3 containers (incl. ClickHouse), ~5x Umami RAM | 2–3 | NEARLY SKIP — AGPL + CE feature gaps (no Web Vitals / email reports in CE); Umami is simpler |
| **Monitoring/alerting** | Uptime Kuma (HTTP checks + keyword) | `louislam/uptime-kuma` | MIT | $0; one 70 MB Node container | 0.5 | **ADD — replace/augment scripts-only alerting** |
| Monitoring | healthchecks.io self-hosted (ping-style: perfect for `t2b_backup.sh`) | `healthchecks/healthchecks` | BSD-3 | $0; Docker one-liner | 0.5 | **ADD — best free "backup ran" alerting that exists** |
| Monitoring | Netdata (host metrics) | `netdata/netdata` | GPL-3.0 historically / Apache-2.0-style relicense 2025 — check LICENSE at install | $0 | 0.5 | ADD if you ever care about box health beyond HTTP 200 |
| Monitoring | Prometheus + Alertmanager (Python app metrics) | `prometheus/prometheus`, `prometheus/alertmanager` | Apache-2.0 | $0; heaviest of the options | 3–4 | DEFER — only when app-level metrics (`prometheus-flask-exporter`) are really needed |
| **Frontend** | htmx (18 kb, 0BSD, no build) | `bigskysoftware/htmx` | 0BSD | $0 | 0.5–1 | **ADOPT — biggest UX-per-line buy available** |
| Frontend | Alpine.js (7 kb, MIT, no build) | `alpinejs/alpine` | MIT | $0 | 0.5 | ADOPT for small interactions where htmx doesn't fit |
| Frontend | Pico.css (one-file semantic, MIT) | `picocss/pico` | MIT | $0 | 0.5 | ADOPT if you want a fresh look without a build step |
| Frontend | Chart.js (no-build canvas charts) | `chartjs/Chart.js` | MIT | $0 | 0.5 | ADOPT for the lead dashboard if you want easy pie/bar charts |
| Frontend | TradingView lightweight-charts (tiny time-series, Apache-2.0) | `tradingview/lightweight-charts` | Apache-2.0 | $0 | 0.5–1 | ADOPT for volume-over-time area charts on the contractor portal |
| Lead-capture chat widget | Chatwoot (full omnichannel inbox) | `chatwoot/chatwoot` | MIT | Heavy: Ruby on Rails + Postgres + Redis + Sidekiq; ~2–4 GB RAM | 5–7 | DEFER — only when a human handoff inbox is a real requirement |
| Lead-capture chat widget | Tiledesk (LLM-enabled widget) | `Tiledesk/tiledesk` | check per-repo (mostly permissive) | Docker Compose + Node/Java; scale unknown for this class | 4–6 | SKIP for now — your in-house bot already covers capture |
| Lead-capture chat widget | Roll your own htmx widget (SSE + partials) | — | — | $0 | 1–2 | PREFERRED — 3 lines of HTML + one route, fully inside the existing stack |

---

## 2. Deep dives

### 2.1 LLM inference (OpenRouter → local)

- **What's there now:** `ai_filter.py` / `ai_conversation.py` call OpenRouter (Bearer key in `config.py`), with a circuit breaker already handling failures.
- **The economics:** at 4–8M tokens/mo, even the cheapest real model (gpt-oss-20b on OpenRouter: **$0.029 in / $0.14 out** per 1M) costs **under $5/mo**. DeepSeek-tier costs $0.20–0.27 in / $0.80 out — still trivial at this volume. **Eliminating OpenRouter now saves ~$1–8/mo, not a strategy.**
- **Local tiers (maturity verified today):**
  - `ollama/ollama` (MIT, 100k+ stars, single binary, OpenAI-compatible endpoint — your httpx client can point straight at `http://localhost:11434/v1` by swapping the `base_url` in `clients.py`, ~2 hours of work). Runs CPU-only fine.
  - `llama.cpp` (MIT) for ultra-small boxes; `vllm-project/vllm` (Apache-2.0, ~50k+ stars) only if a GPU appears.
- **Model choice (grounded):**
  - **Llama 3.2 3B Q4_K_M** — ~2 GB weights / ~3–3.5 GB total RAM; CPU 25–45 tok/s. Adequate for pass-1 classification (roofing/solar/HVAC fit, urgency, spam) — the classic "small gap to 8B on classification" case. **Free-tier default.**
  - **Qwen3-8B (Apache-2.0)** — JSON-mode structured output (ready-made for your intent-extraction schema), much better multilingual, needs 6–8 GB VRAM or slow CPU. Take only if a GPU already exists.
  - **gpt-oss-20b (Apache-2.0, MoE, 3.6B active)** — best of this class (IFBench 65.1% vs 28.6% for Qwen3-8B), but hard 14–16 GB VRAM. Renting that GPU costs more than the entire OpenRouter bill at current traffic — **postpone consciously, revisit at ~10x volume.**
- **Recommended routing:** pass-1 (cost screening: should we even engage?) always local → $0. Pass-2 (conversation / closing) local-or-paid on a holdout: run offline A/B on ~100 labeled transcripts and keep paid only for the slice where a 3B model measurably fails. Fallback circuit breaker already exists — point it at OpenRouter.
- **Verdict: HYBRID.** Local for qualification now (real savings at $0 marginal), OpenRouter stays for complex/compliance-sensitive replies. Do not buy a GPU for this.

### 2.2 SMS (Twilio → OSS gateway)

- **The blunt fact:** the classic OSS stack — **PlaySMS** (GPL-3.0, ~762 stars, PHP, web UI/messaging/billing) on top of **Kannel** (GPL-2.0, transports: SMPP, CIMD, AT modem), **smstools**, **Jasmin** (AGPL-3.0) — gives you a web front-end and a routing engine, but **not free transport in the US**: the underlying path is (a) a GSM modem with a US SIM (hardware, SIM restrictions, per-message carrier cost, 10DLC/TCPA compliance risk, deliverability nightmare) or (b) an SMPP connection to a paid aggregator, at which point you've rebuilt Twilio and paid for it; or (c) the PlaySMS tutorial's own dummy SMSCs, which only deliver to themselves — the official docs' working demo is literally loopback.
- **One-time + compliance frictions:** US 10DLC/A2P registration, TCPA opt-in management, carrier filters (STIR/SHAKEN, opt-out handling). Twilio is precisely the vendor that turns those four pages of regulations into a webhook; reinventing it is a week of engineering plus a lawyer-sounding week of risk.
- **What actually saves money:** your README already implements the killer move — "seamlessly upgrades conversations to Telegram (zero per-message fees)". Enforce it (auto-upgrade after 1–2 SMS touchpoints), keep SMS purely as the reach channel. That halves-or-better the Twilio bill with ~1 day of work. Optional free-ish channels, both with real risk: unofficial WhatsApp bots (`pedroslopez/whatsapp-web.js` Apache-2.0 / `tulir/whatsmeow` GPL-3.0) — free but unlicensed and ban-prone, use behind a test flag only.
- **Verdict: KEEP Twilio.** Reduce volume, don't replace the gateway. Revisit SMPP only if you ever hit 100k+ SMS/mo.

### 2.3 Email enrichment (Apollo / Findymail → OSS)

- **What's there now:** sync + async Findymail calls to `api.findymail.com/v1/search` with circuit breakers, Apollo lookups by API key. Findymail is charged per verified email; Apollo's paid tiers revolve around API access (~$49/mo+).
- **Free/OSS pieces (all $0 to run):**
  - `python-email-validator` (MIT, active, the reference library) — RFC-syntax + SMTP-timeout / MX-availability validation. 10x cheaper than any per-credit check and eliminates obvious garbage.
  - `dnspython` (ISC) + `smtplib` — verify MX records and dial-then-RSET the target server for live mailbox verification at ~0 cost; rate-ceilinged politely (this is the standard self-hosted approach).
  - **Pattern/permutation scoring** — for a domain, generate first.last / f.last patterns, confirm which pattern exists from 1–2 public signals (company "About/Team" pages, GitHub org, Google search, `mishakorzik/MailFinder` is exactly this OSINT name→email pattern tool; treat its code as a reference implementation, check its license before vendoring), then mark the pattern and skip per-credit calls for every other contact at that domain.
  - Apollo's own free credit quota remains a legitimate $0 source for a small allowance of high-value lookups.
- **Verdict: HYBRID.** Replace the *per-credit* spend with local verify+pattern pipeline for the long tail; keep Apollo credits (or free tier) only for top-value leads. Est. savings $8–25/mo at 1k-lead scale and it removes the biggest *per-unit* marginal cost line — the one cost that scales linearly with success.

### 2.4 Scheduling (Calendly → cal.com / OSS)

- ⚠️ **Big change found:** cal.com (AGPL-3.0 for ~5 years) **went closed-source in April 2026.** The public repo was rebranded to `calcom/cal.diy`, relicensed **MIT**, and explicitly scoped to **personal / non-production use**; teams/orgs, SSO/SAML, workflows, routing forms, insights, and API v1 were **deleted from the fork, not license-gated** — and v4.x was the last AGPL release. Self-hosting a production-grade cal.com is now effectively a commercial-license matter. The "free forever" replacement you were thinking of no longer exists.
- **What T2B actually uses:** only `get_calendly_booking_link()` — i.e., T2B sends a URL in conversation; it doesn't use Calendly's API at all. That means **Calendly's free plan (1 event type) likely already covers you** — first action: check whether a seat is actually paid.
- **If self-hosting is wanted anyway:** `hakunamadata/nakupenda` (MIT, small Node+MongoDB scheduler, purpose-built as a Calendly alternative) is the lightest sane option; `alextselegidis/easyappointments` (GPL-3.0, PHP/MySQL, mature, has admin panel) if you ever want human-managed booking. Both need hosting + OAuth setup with Google/Microsoft for calendar writes; you'd still point T2B at `https://my-host/book/...` (link-only usage keeps integration trivial).
- **Verdict: KEEP paid for now** (or drop to free tier — the real saving). Revisit nakupenda only on a "zero Calendly spend" goal.

### 2.5 Analytics (Umami / Plausible / PostHog)

- **Umami** (MIT, ~75k stars, single container + Postgres; ~500 MB idle): the correct size for T2B. Small `<script defer src=...>` snippet, no cookies; has event/goals, so you can track form fills → "lead captured" → "qualified" funnels with zero third-party cost.
- **Plausible CE** (AGPL-3.0, open core): CE is a documented **subset** (no Web Vitals, no email reports, no OAuth in CE) and needs ClickHouse + Postgres — ~5x Umami's idle footprint. License works for you, but it's more machinery than T2B needs. (Sources below.)
- **PostHog OSS**: MIT core but a multi-service stack — skip unless session replay/feature flags eventually matter (you already have a Telegram bot for that kind of loop; you don't need PostHog's weight).
- **Verdict: Umami, self-hosted, now.** If nothing is paid today, this is an ADD — free upgrade in visibility, ~0.5 day.

### 2.6 Monitoring/alerting (for the Flask app + backup)

- **Uptime Kuma** (MIT, one Docker container, Node): 20-minute setup; monitor `/health` (already defined in the Dockerfile), Telegram alerts via the bot that the owner already reads; keyword checks catch "200 OK but wrong body".
- **healthchecks.io** (BSD-3, one Docker container): the canonical "the backup cron ran" monitor. T2B already has `scripts/t2b_backup.sh` — one `curl` to a healthchecks ping URL on success + stale-disabled alert populates real backup alerting for $0 and ~5 minutes. This matches the existing `t2b_alert.sh` intent without the hand-rolled fragility.
- **Netdata** (historically GPL-3.0; the 2025 relicensing made most of the tree Apache-2.0-based under the "Netdata Open Source License" — check the LICENSE at install time): only if you care about CPU/RAM/Disk inside the box.
- **Prometheus + Alertmanager + prometheus-flask-exporter**: real app metrics; the right third step, not the first — skip at T2B scale.
- **Verdict: ADD Uptime Kuma + healthchecks now (0.5–1 day total).**

### 2.7 Payments (Stripe / BTCPay / LNbits)

- **Stripe is the pragmatic answer and stays.** True OSS means holding your own wallet (BTCPay Server, MIT, 0% fees — first-class self-host, ~4–6 days incl. Tor/onion/Lightning nuance; LNbits, MIT, fine for Lightning micro-payments) — but a card gateway can't be "OSS'd": you'll pay 2.9% + 30¢ to *someone*, and for roofing contractors paying $50–300/lead, the card rails **are** the demand curve. Stripe gives you webhook-secured fulfillment with a 30-minute integration you already did.
- **Realistic play:** keep Stripe; the *product* move is pay-per-lead *pricing* (that's already T2B's model — Stripe payment links from `closing.py`), not a different processor. Revisit BTCPay only if you ever hit high volumes with a crypto-aware niche or want a 0%-fee callout as a sales angle.
- **Verdict: KEEP Stripe.** BTCPay = future optional add-on channel, never a replacement.

### 2.8 Frontend & lead-capture widgets (no-build vanilla stack)

- Current front-end is pure vanilla (`frontend/assets/styles.css` + `api.js` + static HTML). Cheap additions that keep the no-build property:
  - **htmx** (0BSD, ~18 kb, drop in one `<script>`): partial-page updates for the lead tables, refresh-buttons, polling status of enrichment/bot runs. One file, no npm.
  - **Alpine.js** (MIT, ~7 kb): local widgets/toggles (drawers, tabs, filter chips).
  - **Pico.css** (MIT, one CSS file, semantic HTML): instant visual modernizing without a design system.
  - **Charts:** Chart.js (MIT) for pies/bars; **TradingView lightweight-charts** (Apache-2.0, ~45 kb) for the lead-volume-over-time area charts — better fit for a time-series dashboard, and it stays tiny.
- **Lead-capture chat widget:** you already have an in-house conversational bot (the biggest "widget" there is). **Chatwoot** (MIT) is the right tool only when a *human* needs an inbox and you can pay for a 2–4 GB VM; **Tiledesk** is a lighter widget+flow engine but its server stack is fatter than the payoff here. Cheapest true fit: a ~1–2 day htmx + Server-Sent-Events widget reusing the existing `/api` conversation routes — zero new dependencies, zero new licenses.
- **Verdict: ADOPT incrementally (htmx + lightweight-charts + optionally Pico/Alpine). Nothing here costs money.**

---

## 3. Recommended phased migration order

**Phase 0 — "Free visibility weekend" (0–2 days, zero risk, zero cost):**
1. Deploy Umami (1 container) + Uptime Kuma (1 container) + healthchecks.io (1 container) in the same `docker-compose.yml` that already builds `Dockerfile`.
2. Point `scripts/t2b_backup.sh` at a healthchecks ping URL and `scripts/t2b_alert.sh` at Uptime Kuma's Telegram notifications.

**Phase 1 — Pay the marginal costs down (1–2 weeks):**
3. Enrichment: drop in `python-email-validator` + MX/SMTP verification + domain-pattern cache in `lead_enrichment.py`; disable Findymail per-credit calls except for high-value leads; rely on Apollo free/credit tier. (Largest per-unit cost elimination; reduces spend that scales with success.)
4. Check and downgrade Calendly to its free tier (1 event type is all `get_calendly_booking_link` needs). If a paid seat exists, that's the cheapest $12/mo you'll ever save.

**Phase 2 — LLM hybrid (2–3 weeks, keep a holdout):**
5. Stand up Ollama with `llama3.2:3b` (CPU OK) or `qwen3:8b` (if GPU exists); add a config switch `LLM_PROVIDER=local|openrouter` in `config.py`; port the `clients.py` httpx calls to the OpenAI-compatible endpoint.
6. Move pass-1 filtering/cost-screening to local; run an offline A/B on ~100 transcripts; keep OpenRouter for everything below a measured accuracy bar. The existing circuit breaker becomes the local→OpenRouter fallback.

**Phase 3 — Channel and scheduling refinement (as needed):**
7. Auto-upgrade conversations to Telegram harder (limit SMS to first 1–2 touchpoints); optional compliant opt-outs. (Twilio stays.)
8. Re-evaluate nakupenda self-host only if a zero-scheduling-cost or data-residency goal ever appears. (cal.com self-host is no longer a legitimate plan — see 2.4.)

**Phase 4 — Frontend polish (ongoing, opportunistic):**
9. htmx for the lead tables + lightweight-charts for the portal dashboard; Pico/Alpine when restyling. Never commit to a build step or a CSS framework you have to maintain.

**Payments:** no phase — Stripe remains. (BTCPay only as a future optional channel.)

---

## 4. Biggest win at low traffic

**Ordered by actual $ saved per month at the current ~1,000-leads scale:**

1. **SMS volume reduction via the Telegram upgrade you already built — up to ~$25–40/mo.** Every message you move from Twilio (~$0.009) to the Telegram Bot API ($0) is pure margin; auto-upgrading after 1–2 SMS touchpoints buys the most money per hour of work (≈1 day). Twilio itself stays — see 2.2 for why.
2. **Enrichment: kill per-credit Findymail calls in favor of local MX/SMTP + pattern verification — ~$8–25/mo**, and it's the *only* line here that scales linearly with your success (more leads → more credits → more cost; the OSS pipeline flattens it into $0).
3. **Calendly downgrade to free tier — $10–12/mo** (5-minute check in `config.py`: is a paid seat actually being used? T2B only embeds a link).
4. **OpenRouter: keep paying — $1–8/mo, and buying a GPU today would cost more than ten years of that bill.** The correct move is hybrid (local 3B for pass-1, paid for the hard part), which saves virtually nothing until volume explodes — at which point local becomes the savings.
5. **Stripe stays.** 2.9% + 30¢ on cards is a tax you pay by having customers at all; BTCPay replaces zero card demand.

**Rough bottom line:** Phase 0+1 alone should take the recurring bill from ~$40–165/mo to ~**$10–45/mo**, and every dollar removed from lines 1–3 is a dollar that scales with success — which is exactly the kind of cost T2B should kill first.

---

## 5. Sources

- Plausible licensing/CE: https://plausible.io/blog/open-source-licenses · http://ingest.plausible.io/blog/community-edition (AGPL-3.0 open core; CE feature subset + ClickHouse stack)
- cal.com April 2026 licensing change: https://theagenttimes.com/agents/article/cal-com-goes-closed-source-leaves-stripped-down-cal-diy-for--44ff7214 · https://founderland.ai/articles/calcom-goes-closed-source-launches-mit-licensed-caldiy-fork-mo9swu8a · https://dev.to/jasondevlab/calcom-blamed-ai-hackers-for-going-closed-source-its-own-agpl-history-explains-more-1b17 · https://tymeslot.app/compare/cal-com
- PlaySMS (GPL-3.0, UI layer; loopback demos; Kannel pairing): https://github.com/playsms/playsms · https://playsms.org/2021/01/26/testing-playsms-with-kannel/
- LLM pricing (OpenRouter vs direct; gpt-oss-20b $0.029/$0.14; DeepSeek/Qwen rows): https://pondero.ai/products/llm-api-price-comparator/ · https://cloudprice.net/models/providers/openrouter · https://pricepertoken.com/endpoints/compare/groq-vs-openrouter
- LLM hardware/quality per tier (Qwen3-8B vs gpt-oss-20b vs Llama 3.2 3B; VRAM): https://aiapicost.com/compare/qwen3-8b-instruct-vs-gpt-oss-20b · https://runaihome.com/blog/how-much-vram-llama-models/ · https://computingforgeeks.com/ollama-models-cheat-sheet/
- Repos verified live via GitHub search (stars/activity/description) on 2026-09-02: `ollama/ollama`, `vllm-project/vllm`, `ggml-org/llama.cpp`, `playsms/playsms`, `pruiz/kannel`, `louislam/uptime-kuma`, `healthchecks/healthchecks`, `netdata/netdata`, `umami-software/umami`, `PostHog/posthog`, `plausible/analytics`, `JoshData/python-email-validator`, `skulltech/validate-email-bulk`, `mishakorzik/MailFinder`, `calcom/cal.diy`, `hakunamadata/nakupenda`, `alextselegidis/easyappointments`, `BTCPayServer/btcpayserver`, `lnbits/lnbits`, `chatwoot/chatwoot`, `Tiledesk/tiledesk`, `bigskysoftware/htmx`, `alpinejs/alpine`, `picocss/pico`, `chartjs/Chart.js`, `tradingview/lightweight-charts`, `pedroslopez/whatsapp-web.js`, `python-telegram-bot/python-telegram-bot`.

*Footnotes: all prices are estimates as of Sep 2026 and assume ~1,000 leads/mo; license lines say "verify" where the repo's LICENSE header is ambiguous (MailFinder, validate-email-bulk, Netdata relicense, Tiledesk per-repo). Nothing in this report modifies any repo file.*
