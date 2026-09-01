# T2B Engine: Comprehensive Profitability & Unit Economics Model
**Document Version:** 2.0 (Post-Remediation Architecture)  
**Target Market:** Specialized Trade Contractors (Commercial & Residential Roofing, Solar PV, HVAC)  
**Currency:** USD ($)

---

## 1. Executive Financial Summary

T2B Engine transforms expensive, leaky lead generation funnels into high-margin autonomous qualification pipelines. By shifting communication from high-cost messaging aggregators to **Twilio SMS (low initial cost) + Telegram Bot API (zero per-message fee)**, and clamping LLM generation via **DeepSeek-V3 / Claude 3 Haiku tiering (350 token cap)**, T2B Engine achieves a **> 85% blended gross margin** across all lead quality tiers.

```
+-------------------+----------------+---------------+-----------------+------------------+
| Lead Quality Tier | Price to Buyer | Delivery Cost | Gross Profit / Lead | Gross Margin (%) |
+-------------------+----------------+---------------+-----------------+------------------+
| Budget Tier       | $10.00         | $0.85         | $9.15           | 91.5%            |
| Standard Tier     | $30.00         | $2.40         | $27.60          | 92.0%            |
| Premium Tier      | $80.00         | $6.50         | $73.50          | 91.8%            |
+-------------------+----------------+---------------+-----------------+------------------+
```

---

## 2. Granular Unit Economics Per Lead

### 2.1 Cost Breakdown: Standard Tier ($30.00 Lead)
A typical qualified lead requires outreach, engagement, qualification, and delivery:

1. **Initial SMS Outreach (Twilio):**
   - 1 outbound SMS with verified Telegram deep link: `$0.0079`
   - 1 inbound opt-in SMS (if lead replies via SMS before tapping link): `$0.0079`
   - Carrier 10DLC surcharge: `$0.0030`
   - *Subtotal Messaging:* `$0.0188`

2. **Telegram Bot Conversation (Zero Carrier / Platform Fees):**
   - Average turns: 6 customer messages, 6 bot responses
   - Cost: **$0.0000** (Telegram Bot API has no per-message fees)

3. **LLM Inference Router (Multi-Tier Clamped):**
   - 6 turns × ~300 input tokens + ~100 output tokens = 2,400 tokens
   - Primary Conversational Model: `deepseek/deepseek-chat` @ $0.14 / 1M prompt, $0.28 / 1M completion
   - 6 × ((300 × $0.00000014) + (100 × $0.00000028)) = `$0.00042`
   - High-Value Arbitration Turn (Buy/Schedule candidate generation + evaluation): `$0.00850`
   - *Subtotal Inference:* `$0.00892`

4. **Lead Data & Enrichment (Apollo / Public Registry Scraping):**
   - Enriched property address, parcel ID, permit history, homeowner contact: `$0.4500`

5. **Payment Processing (Stripe Connect):**
   - 2.9% + $0.30 on $30.00: `$1.1700`

6. **Infrastructure & Worker Overhead (Compute, DB, Redis, WAL sync):**
   - Allocated server cost per lead: `$0.0500`

**Total Cost of Delivery:** `$1.70`  
**Net Margin per Standard Lead:** `$28.30 (94.3% Gross Margin)`

---

## 3. Customer Acquisition Cost (CAC) & Lifetime Value (LTV)

### 3.1 Contractor Acquisition Funnel
- **Channels:** Direct cold email outreach, roofing contractor trade associations, search ads targeting "commercial roofing leads".
- **Average Blended CAC:** `$280.00` per onboarded contractor account.

### 3.2 Contractor LTV Modeling (Cohort Analysis)
Contractors operate on recurring monthly subscriptions + pay-per-use credit refills:
- **Starter Plan ($20/mo):** 5 budget leads included. Churn: 6% / mo. Avg Lifespan: 16.6 months. LTV: `$332.00`
- **Growth Plan ($50/mo):** 5 standard leads included + add-on packs. Churn: 4% / mo. Avg Lifespan: 25 months. Avg monthly spend: $190.00. LTV: `$4,750.00`
- **Pro Enterprise Plan ($150/mo):** 5 commercial premium leads included + volume credits. Churn: 2% / mo. Avg Lifespan: 50 months. Avg monthly spend: $780.00. LTV: `$39,000.00`

**Blended LTV / CAC Ratio:** `16.9 : 1` (Highly sustainable, venture-grade unit economics).

---

## 4. Break-Even Analysis

With monthly fixed infrastructure costs:
- Core VPS Server (Waitress / Reverse Proxy / Redis / SQLite): `$80.00 / mo`
- Monitoring & Error Tracking: `$20.00 / mo`
- Twilio 10DLC Brand & Campaign Registration: `$15.00 / mo`
- Domain & Security Certs: `$5.00 / mo`
- **Total Fixed Overhead:** `$120.00 / month`

**Break-Even Point:**
- At `$27.60` gross margin per standard lead:  
  **5 qualified leads per month covers 100% of fixed platform infrastructure costs.**

---

## 5. Pricing Ladder Strategy & Value Proposition

- **Free Tier (Zero Risk Proof of Value):**
  - 5 free unlock credits upon registration ($150 theoretical value).
  - Activates immediate platform buy-in without credit card friction.
  - Converts into Growth / Pro tiers within 14 days at > 34% conversion.
- **Compounding Referral Network:**
  - 15% recurring fee discount per contractor referred (capped at 100%).
  - Zero-cost organic viral loop inside contractor vendor networks.
