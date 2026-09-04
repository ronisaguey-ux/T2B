# T2B Engine: Plain-English Product Explainer for Owner
**Document ID:** `T2B-EXPLAINER-FOR-OWNER-2026-09-04`  
**Target Audience:** Product Owner (Non-technical executive review)  
**Product:** T2B Engine (Trade-to-Business Autonomous Roofing Lead Qualification Platform)  

---

## 1. What is T2B Engine? (The 30-Second Summary)
Roofing and exterior remodeling contractors spend thousands of dollars on advertising (Facebook, Google, local flyers). When a homeowner fills out a form or texts their phone number asking for an estimate, standard contractors take hours or days to call them back. By then, the homeowner has called a competitor or lost interest.

**T2B Engine solves this completely.**
It is an autonomous AI agent built specifically for trade contractors. When an inbound inquiry arrives, T2B texts the homeowner in **under 5 seconds**, has a natural text conversation to qualify their roof problem (pitch, material, leaks, budget, timeline, insurance claim), scores the lead using a strict **100-point formula**, and hands the contractor a pre-qualified, sales-ready homeowner ready to sign a contract.

---

## 2. End-to-End Workflow: From Homeowner Inquiry to Contractor Payment

```
[Homeowner Inquiry] (Web form, Facebook Ad, or Inbound SMS)
       │
       ▼ (Responds in < 5 seconds)
[AI Conversation Engine] (DeepSeek V4 Flash Vision model converses via Twilio SMS)
       │
       ▼ (Gathers project scope: roof type, leak urgency, budget, homeowner status)
[Lead Enrichment & Verification] (Validates address, property records, TCPA compliance)
       │
       ▼
[Deterministic 100-Point Scoring]
       ├── Hot (80–100): Urgent leak, insurance approved, ready to buy (< 7 days)
       ├── Warm (50–79): Planning replacement in 1–3 months
       └── Nurture (0–49): General inquiry, automated follow-up sequence
       │
       ▼
[Contractor Portal Dashboard] (Contractor sees lead summary, score, and key facts)
       │ (Homeowner phone and full street address remain masked)
       ▼
[1-Click Credit Unlock] (Contractor clicks "Unlock Lead" -> consumes 1 credit)
       │
       ▼
[Instant Handoff] (Unmasks homeowner's phone, email, and address + one-click call/SMS)
```

1. **Sourcing / Ingest:** The homeowner reaches out via your website form or texts a Twilio phone number.
2. **Sub-5-Second Outreach:** The system immediately sends a welcoming, professional SMS: *"Hi John, this is Sarah with Summit Roofing. I see you're looking for an estimate on your roof. Are you noticing any active leaks or storm damage?"*
3. **Conversational Qualification:** The AI exchanges 3 to 6 text messages with the homeowner, extracting key facts:
   - What kind of roof? (Asphalt shingle, tile, metal, flat)
   - Do you own the home? (Renter inquiries are automatically filtered out)
   - When do you need the work done? (Emergency/Immediate vs. Next month)
   - Is an insurance claim filed?
4. **Scoring:** The system grades the lead on a 100-point scale:
   - **🔥 Hot (Score 80–100):** Ready for an estimate right now.
   - **⚡ Warm (Score 50–79):** High interest, needs quote in 30–60 days.
   - **🌱 Nurture (Score 0–49):** Casual inquiry or future project.
5. **Contractor Unlock:** In the contractor portal, the contractor sees the lead's qualification score and conversation summary, but the phone number and street address are masked (e.g. `(305) ***-4829`, `4218 ****** Rd`).
6. **1-Click Unlock & Handoff:** The contractor clicks "Unlock Lead (1 Credit)". The system deducts 1 credit from their balance and instantly reveals the homeowner's full phone number and address, allowing them to call immediately and close the job.

---

## 3. Where Does T2B Run & How is it Built?

- **Backend (`roofing-lead-bot/`):**
  - Built with Python (Flask + Waitress production server).
  - Fast, lightweight, and rock-solid. Runs locally or on any cloud server without complex infrastructure.
  - Database: A single, persistent SQLite database with Write-Ahead Logging (`user_state.db`). This means zero external database setup (no PostgreSQL or Redis required).
  - SMS & Channels: Integrated directly with **Twilio** for carrier-grade SMS delivery and **Telegram Bot API** for instant contractor notifications.
  - Model Choice: Strictly powered by **DeepSeek V4 Flash Vision** per your standing architectural rule. Fast, accurate, and highly cost-effective (fractions of a cent per conversation).
- **Frontend (`frontend/`):**
  - A fast, static single-page application (SPA) styled with custom contractor-grade dark mode (`#131314` industrial slate with electric emerald highlights).
  - No bloated frontend frameworks; loads in milliseconds on contractor phones in the field.

---

## 4. What Does Each File / Module Do?

| File / Folder | What It Does (Plain English) |
|---|---|
| `app.py` | The main engine. Listens for incoming homeowner SMS messages from Twilio, webhook payment alerts from Stripe, and serves the web pages. |
| `worker.py` | The background task runner. Processes incoming text messages in order so no messages are lost even during traffic spikes. |
| `ai_conversation.py` | The conversational brain. Craft the SMS replies using DeepSeek, ensuring the AI asks the right questions to qualify the roof. |
| `lead_enrichment.py` | Checks county property records and public data to verify the homeowner actually owns the house. |
| `state_store.py` | Manages the SQLite database, storing contractor accounts, lead records, text conversations, and credit balances safely. |
| `subscriptions.py` | Manages monthly contractor plans, renewal dates, and credit allocations. |
| `pricing.py` | The financial calculator. Calculates pack costs and ensures contractors are charged accurately. |
| `channels.py` | Handles message routing across Twilio SMS and Telegram. |
| `security/` | Protects contractor logins, hashes passwords securely with Argon2, and handles 6-digit phone verification (OTP). |

---

## 5. What Does Each Screen Do?

1. **Landing Page (`index.html`):** The marketing front door. Explains the speed advantage (sub-5-second replies) and invites contractors to claim 3 free lead unlocks.
2. **Pricing Page (`pricing.html`):** Simple, transparent monthly plans:
   - **Starter ($5/mo):** 3 lead unlocks included.
   - **Growth ($15/mo):** 10 lead unlocks included (most popular).
   - **Pro ($50/mo):** 40 lead unlocks included.
   - **Free Trial:** 7 days, 3 free unlock credits, no credit card required.
3. **How It Works (`how_it_works.html`):** Step-by-step visual diagram of the lead ingestion, AI conversation, scoring, and unlock pipeline.
4. **Consumer Estimator (`consumer.html`):** An interactive chat page that homeowners can visit from Google/Facebook ads to describe their roof issue.
5. **Contact Page (`contact.html`):** A form for commercial contractors seeking custom CRM integrations.
6. **SMS Opt-In Page (`sms_optin.html`):** Legal TCPA compliance page where homeowners explicitly opt in to SMS messaging, protecting you and your contractors from spam regulations.
7. **Sign In & Registration (`auth/index.html`):** Contractor account creation and login, including a 6-digit SMS verification code to verify their mobile phone.
8. **Contractor Portal Dashboard (`app/index.html`):**
   - **Metrics Bar:** Shows total leads received, leads unlocked this month, and available credit balance.
   - **Leads Table:** Categorized by Hot, Warm, and Nurture bands.
   - **Lead Dossier Modal:** Clicking any lead opens the full SMS conversation history, extracted roof parameters, and the 1-click "Unlock Lead (1 Credit)" button.
   - **Dispute Button:** If a homeowner gave a wrong number or is a tenant, the contractor clicks "Dispute Lead" to request an immediate 1-credit refund.

---

## 6. The "Mock-Mode" Caveat (Why We Are Fixing It)
In the prototype phase, the frontend code (`assets/api.js`) had a setting where it defaulted to **Mock Mode** (`?mock=1`). When enabled, it displayed fake, simulated leads rather than connecting to the real backend database. Furthermore, if any real API request failed, the code silently fell back to mock mode without showing an error.

**What we are fixing:**
- The system will run in **Real Mode by default**. Contractors see real leads and real credit balances.
- Mock mode is strictly an opt-in tool for development tests (`?mock=1`).
- If an error occurs, the UI displays a clear, helpful error message rather than silently faking success.

---

## 7. Next Steps & What We Need From You
This document provides the baseline for T2B before we execute the backend register fixes. Please review the pricing structure ($5 for 3 leads, $15 for 10 leads, $50 for 40 leads) and let us know if you approve this single source of truth across all code and documentation.
