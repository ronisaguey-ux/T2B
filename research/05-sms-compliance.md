# 05 — SMS Compliance for T2B (TCPA / CASL / FCC 2024-25 / Twilio A2P 10DLC / State / CCPA)

Research date: 2026-09-02. This is practical operational guidance, not legal advice. T2B = US lead-gen SaaS that texts homeowners (Twilio SMS) about roofing and sells the leads to contractors.

---

## 1. Plain-Language Rules Summary

### 1.1 TCPA (federal, US) — what applies to a marketing text to a homeowner

- **Marketing texts require "prior express written consent"** to a mobile number dialed by an autodialer (which Twilio-API sending effectively is): the consumer must have agreed in writing (electronic signature is fine — click a checkbox is a signature) to receive marketing texts from the specific sender, with a clear disclosure. Pre-checked boxes, buried language in a privacy policy, or listing "SMS" in Terms do NOT count.
- **"Prior express consent" vs "prior express written consent":** a homeowner who *texts into your number* gives prior express consent to receive texts back (it's a live conversation — a reply is informational/conversational, not marketing), but does NOT give *written consent to marketing text campaigns*. A homeowner who *fills a lead form on a website* gives consent only to the extent the form's disclosure language clearly says what they'll receive ("marketing texts from [Brand]") — a bare phone-number field is NOT consent to marketing texts.
- **The FCC's "one-to-one consent" rule (Dec 2023, due Jan 27 2025) was VACATED** on Jan 24, 2025 by the Eleventh Circuit in *Insurance Marketing Coalition v. FCC* (No. 24-10277), which held the FCC exceeded the statute. So today: no rule limiting consent to one seller, and no "logically and topically associated" requirement — BUT the pre-existing requirement for clear, unmistakable prior express (written) consent for autodialed marketing still stands, and the FCC could redo this via new rulemaking. Do not bank on the "lead generator loophole" staying open — and never buy leads whose consent you cannot prove: **the burden of proof is on the sender, and if a lead vendor's consent was improperly obtained, the caller is still liable.**
- **Any-reasonable-method opt-out (eff. April 11, 2025, 47 CFR § 64.1200(a)(10)):**
  - "STOP", "QUIT", "END", "REVOKE", "OPT OUT", "CANCEL", "UNSUBSCRIBE" are *per se* revocation words — must be honored. Other reasonable language ("take me off your list") also counts.
  - You may NOT designate an exclusive opt-out channel; don't text the consumer asking them to text a different keyword.
  - Honor within as soon as practicable, **max 10 business days**.
  - **Exactly one** confirmation text is allowed, within 5 minutes, no marketing content, no persuasion ("reply YES to keep getting offers" is out). One clarification text is allowed only if the consumer consented to multiple categories.
  - If a "stop" comes during an exempt/informational message, treat it as an opt-out of everything non-emergency (waiver for large orgs' cross-program propagation ran to April 11, 2026 — small senders should just honor globally anyway).
- **Quiet hours (federal):** 47 CFR § 64.1200(c)(1) prohibits *telephone calls* 8am–9pm recipient local time; texts aren't statutorily time-restricted under TCPA, but carriers and courts treat 8am–9pm as the safe window, and Texas (below) makes it a **law for texts**.
- Cheap corollary: a consumer can sue under TCPA ($500 per violation, treble for wilful) — the class-action exposure is why consent documentation matters more than messaging copy.

### 1.2 Texas SB 140 — the new state-level SMS law (eff. Sept 1, 2025)

- Expands the Texas "mini-TCPA" (Bus. & Com. Code) to **text messages**. Applies to anyone sending marketing texts to Texas residents, wherever located.
- **Quiet hours for texts: Mon–Sat 9am–9pm, Sunday noon–9pm** (recipient's local time). This is stricter than federal TCPA.
- Consent-based-only texting businesses were clarified (Nov 2025) as exempt from the new **Chapter 302 registration + $200/yr fee + $10,000 bond** requirement — but all other rules (quiet hours, DNC, liability up to $5,000/violation and consumer DTPA private right of action) still apply. So: **if T2B has real opt-in consent, skip the registration/bond; if T2B texts without consent, it's exposed on all fronts.**

### 1.3 CASL (Canada) — only relevant if texting Canadian numbers

- Every commercial text to a Canadian number needs express consent (unchecked-by-default checkbox or keyword opt-in), sender ID (business name + contact info), and an easy opt-out (English STOP/UNSUBSCRIBE + French ARRET/AIDE bilingual keywords). Implied consent exists but is narrow (2-year purchase / 6-month inquiry). Penalties up to $10M CAD per violation. **T2B's flow is US-only — guard it with a NANP/Canada block or per-number country check; don't accidentally text Canadian numbers.**

### 1.4 Twilio / carrier (A2P 10DLC) — the practical gatekeeper

- **Registration is mandatory** for US business SMS: register a **Brand** (The Campaign Registry via Twilio Trust Hub) + one **Campaign** per use case.
- **"Lead generation"** is a high-scrutiny use case. Carrier review requires the campaign description + message flow to match reality, and the opt-in flow to contain all four elements: (1) message type, (2) frequency, (3) "message and data rates may apply", (4) opt-out instructions ("Reply STOP to unsubscribe") — **at or immediately adjacent to the consent checkbox**, not in the fine print. Reviewers will actually open your opt-in URL.
- Twilio auto-answers STOP/HELP at the Messaging-Service level and blocks re-sends (Error 21610) — a helpful backstop, NOT a compliance system (it doesn't cover your app-side logic, and cold outreach never reaches registration anyway).
- Cold/unsolicited outreach ("I noticed {company} might need roofing help…") is exactly the traffic Twilio bans — per ToS plus TCPA exposure. **T2B's production path must be opt-in-based.**

---

## 2. Required Registrations & Fees (2025)

| Item | What | Cost / time |
|---|---|---|
| Brand registration (TCR via Twilio) | Sole Prop $4.50 / Standard $41.50 vetting + $4.50 (≈$46 total) | one-time, ~1-3 days |
| Campaign vetting | per campaign — **$15**, charged at approval | **3–5 weeks typical approval** (plan ahead) |
| Monthly campaign fee | **marketing/lead-gen campaigns → Standard use case: $10/month**; "Low Volume Mixed" $1.50/mo (≤2,000 segments/day T-Mobile limit); Sole Prop Starter $2/mo | recurring until deactivated |
| Carrier per-message fees | AT&T ~$0.003/SMS, T-Mobile ~$0.003, etc. pass-through | per message |
| Twilio SMS itself | local 10DLC outbound rate ($0.0083) | per message |
| Fallback | Toll-free number + **Toll-Free Verification** (free, harder review) | avoids 10DLC but 20+ days verification, and toll-free blocks re-opt-in words |
| Texas registration | Only if texting Texans WITHOUT consent-based collection: SOS registration + $200/yr + $10,000 bond — **avoid by collecting consent** | avoidable |
| Data-broker registries | California Delete Act register (sale of PI = "data broker" definition) — register with CA Data Broker Registry + annual report | small fee |

**Bottom line to ship US SMS tomorrow: ≈$61 one-time (sole-prop brand + campaign) or ≈$76 (standard brand) + $10/mo per campaign + carrier pass-through.** The 3–5 week approval is the real constraint — register the campaign before the product launches, and make the opt-in page live first since reviewers visit it.

---

## 3. Repo Gap List (file:line) — `t2b` at /home/roni/Roni_workspace/t2b

Current reality: **T2B has zero consent capture, zero opt-out handling, zero quiet-hours, and zero disclosure on outbound messaging.** The SMS flow is cold outreach from an enriched CSV (lead_enrichment.py) via `start_outreach.py`, plus an AI reply loop (app.py). Gaps in order of severity:

| # | Gap | Where (file:line) | Why it matters |
|---|---|---|---|
| G1 | **No STOP/opt-out keyword handler.** Inbound SMS body goes straight to the AI qualifier. A homeowner replying "STOP" gets a sales message back (also violates the "no persuasion in confirmation" rule). | `roofing-lead-bot/app.py:174-202` (webhook → `handle_inbound_message` at :195, reply sent at :200) | TCPA per se keyword violation; primary class-action exposure |
| G2 | **No consent / opt-out state anywhere.** `user_state` table stores only channel_key/channel/user_number/state_json with free-form JSON; `lead` table has no consent column. | `roofing-lead-bot/state_store.py:60-67` (schema), :120-132 (get), :135-158 (save); lead table at :342-353; migrations at :409-414 add only `is_unlocked`/`contractor_id` | Cannot enforce or prove consent; no evidence trail for discovery |
| G3 | **Every outbound send path ignores opt-out status.** `SmsAdapter.send_text` checks only the rate limiter, then sends. | `roofing-lead-bot/src/channels/sms.py:27-54` (no opt-out check before :41-50 send; Twilio 21610 swallowed as generic 'failed' at :52-54) | Sends continue to opted-out numbers until Twilio blocks them; app state never learns of opt-outs |
| G4 | **Cold-outreach script with a fake "STOP" promise.** Template says "(Reply STOP to opt-out)" but nothing handles it; and the whole script is blocked by `ALLOWED_TEST_NUMBERS` (sandbox-only). | `roofing-lead-bot/start_outreach.py:40-43` (template), :34-35 (allowlist gate) | The pattern shown in the template is exactly what Twilio/TCPA prohibit if unblocked; if the allowlist is ever widened → ban + TCPA |
| G5 | **No quiet-hours window anywhere.** No hour-of-day check in sms.py, orchestrator, or any scheduler (grep shows only CSRF TTL at `security/csrf.py:9` and log strings). There is also no production sequence scheduler — the "sequence" is the reply loop + manual script. | everywhere (absence) — add at `src/channels/sms.py:send_text` | Texas SB 140 (eff. Sep 1, 2025): texts Mon–Sat must be 9am–9pm recipient-local, Sunday noon–9pm; federal best practice 8am–9pm |
| G6 | **No disclosure line on any outbound message.** Canned replies: `We're sorry…` fallback and `Thanks for your message. Would you like:\n1. Buy now…`; the invite template has no sender ID or opt-out that works. | `roofing-lead-bot/ai_conversation.py:184, :193` (fallback templates), `start_outreach.py:40-43` | TCR campaign approval requires sample texts with opt-out + brand ID; CASL requires sender ID; every marketing text needs it |
| G7 | **No consent capture UI/flow.** Homeowner contact data enters via CSV; the only web form (`frontend/contact.html:47-74`) is for *contractor* customers (name/company/email — no phone, no SMS consent). No consent checkbox, no privacy policy page in `frontend/` (greps for consent|privacy|opt return nothing). | `frontend/contact.html:47-74`, absence in `frontend/index.html`, `frontend/app/*` | The registration blocker: 10DLC reviewers must see the opt-in page live; TCPA needs written consent per consumer |
| G8 | **OTP messages share the marketing sender.** `security/otp.py:48-50` sends via `send_sms_message` — same number/Messaging Service as marketing. After a STOP, Twilio 21610 will silently block OTPs too (user can't log in). | `roofing-lead-bot/security/otp.py:48-50` | Separate transactional sender/campaign needed (or toll-free) |
| G9 | **No privacy policy, no Do Not Sell path, no deletion/retention.** Full phone/address PII sits in `lead.lead_data` JSON and is sold to contractors (`api/leads.py:79` only masks the teaser view). | `state_store.py:342-353`, `api/leads.py:14-19, :61, :79` | CCPA "sale" of phone/address; data-broker trigger; no request-handling endpoint |
| G10 | **No inbound-phone "from" filtering** — any number that texts the Twilio number gets a full AI sales conversation. No message-language/age/geo checks required by carriers on lead-gen traffic. | `app.py:185-196` | Lets strangers burn the (rate-limited) LLM? minor — but also means no validation that the sender is a consented lead — actually *the* consent gate should live here (see fixes) |

### Minimal implementation to make it compliant

**Fix 1 — STOP/HELP interception (G1+G6).** In `app.py`, before `handle_inbound_message(:195)`:

```python
STOP_WORDS = {"stop", "quit", "end", "revoke", "opt out", "unsubscribe", "cancel"}
HELP_WORDS = {"help"}
body_l = (body or "").strip().lower()
if body_l in STOP_WORDS:
    ud = get_user_state(from_phone, channel="sms")
    ud["sms_optout_at"] = datetime.utcnow().isoformat()
    if ud.get("sms_consent_at"): ud["sms_consent_at"] = None
    save_user_state(from_phone, ud, channel="sms")
    adapter.send_text(from_phone, "You've been unsubscribed. No more messages from us. Reply START to receive them again.")
    return jsonify({"status": "optout"}), 200
if body_l in HELP_WORDS:
    adapter.send_text(from_phone, "Reply STOP to unsubscribe. Msg & data rates may apply. Help: 1-800-XXX-XXXX")
    return jsonify({"status": "help"}), 200
```

(One confirmation text, ≤5 min, no persuasion — exactly the FCC rule. "START" → set `sms_consent_at = now` and clear `sms_optout_at`.)

**Fix 2 — consent columns (G2).** Add to `state_store.py` `_ensure_tenant_tables` migrations (pattern already at :409-414) and a `lead` column:

```sql
ALTER TABLE lead ADD COLUMN consent_at TEXT;      -- ISO8601 when homeowner opted in
ALTER TABLE lead ADD COLUMN consent_source TEXT;  -- 'webform' | 'vendor_csv' | 'inbound_text'
ALTER TABLE lead ADD COLUMN optout_at TEXT;
ALTER TABLE lead ADD COLUMN optout_evidence TEXT; -- exact word/phrase + timestamp
```

Vendor CSV leads: set `consent_source='vendor_csv'` + store vendor cert text/URL or leave `consent_at` NULL and **refuse to text them** (G4's production rule).

**Fix 3 — quiet-hours gate (G5).** Centralize in `src/channels/sms.py:send_text` before :41:

```python
PST = zoneinfo.ZoneInfo(settings.lead_timezone or "America/New_York")  # default; per-tenant tz later
now_local = datetime.now(PST)
if now_local.hour < 9 or now_local.hour >= 21:            # TX-tight: Mon-Sat 9am-9pm
    enqueue or return {"status": "quiet_hours", "retry_after_seconds": 3600}
if now_local.weekday() == 6 and now_local.hour < 12:      # Sunday: noon-9pm
    ...
```

Best: keep `send_text` synchronous, add "quiet_hours" status + enqueue via `enqueue_outbound_message` (`state_store.py:277` already exists!) and drain in a small worker.

**Fix 4 — disclosure (G6).** One helper in `sms.py`, applied to every marketing send:

```python
def marketing_disclosure(body: str) -> str:
    return f"{body}\n\nReply STOP to opt out. Msg & data rates may apply."  # brand name + policy URL too
```

And replace the canned fallbacks in `ai_conversation.py:184/:193` with a template that already ends in the disclosure.

**Fix 5 — opt-out guard at send (G3).** Refuse (or enqueue-and-drop) when `state_json['sms_optout_at']` is set; on Twilio 21610 write the opt-out into state (belt-and-braces mirror of Twilio's platform block):

```python
if "21610" in str(e):  # blocked by Twilio/messaging service opt-out
    mark_optout_local(recipient)
```

**Fix 6 — consent capture page (G7).** Startup-simple: one static `/sms-optin` page (unchecked checkbox, per-message-type/frequency/"Msg & data rates may apply"/"Reply STOP to unsubscribe" wording, privacy + SMS-terms links, timestamp + IP logged into `consent_` columns). Homeowner flows post there with the lead id; embed the same phrasing on any future lead form (checkbox must remain unchecked by default).

**Fix 7 — OTP segregation (G8):** create a non-marketing transactional campaign (or separate toll-free) for OTP/lookup sends, so 21610 after an opt-out never breaks login.

**Fix 8 — CCPA basics (G9):** `GET/DELETE /api/privacy/:phone` endpoints (easy — state is keyed by phone at `state_store.py:60-67`), a "Do Not Sell or Share My Personal Information" link, retention schedule in the policy (e.g., unclosed leads 90 days; closed-job records kept for valid-purpose period; consent/audit records 5 years as TCPA evidence), and purge leads when a contractor purchase dispute closes.

---

## 4. Compliance Checklist the Product Should Ship With

**A. Consent capture (per lead, recorded: time, source, IP/device, exact language shown)**
- [ ] Lead form (or `/sms-optin` page) has its OWN **unchecked-by-default** SMS checkbox, separated from Terms acceptance
- [ ] Checkbox language includes: message type ("recurring marketing texts about [Brand] roofing services"), frequency ("up to X per request / frequency varies"), "Message and data rates may apply", "Reply STOP to unsubscribe", privacy policy + SMS terms links, "not a condition of purchase"
- [ ] Capture stored: `consent_at`, `consent_source`, snapshot of the exact page text (screenshot/URL + hash), IP/timestamp
- [ ] Purchased-lead policy: only text vendor leads with (a) vendor attestation + sample of the vendor's consent record, or (b) refuse. Document the decision per vendor (TCPA burden is on T2B).
- [ ] Inbound-text conversations flagged as `inbound_text` origin — treated as conversational (express consent), never re-used as a marketing-list opt-in.

**B. Opt-out handling (checked on every send path)**
- [ ] Per se keywords ("STOP", "QUIT", "END", "REVOKE", "OPT OUT", "CANCEL", "UNSUBSCRIBE") + natural-language detection ("take me off") intercepted BEFORE the AI responder (`app.py:195`)
- [ ] Exactly one confirmation text (≤5 min, no content beyond confirmation); "ARET"/"AIDE" if CAD numbers ever queue
- [ ] Local suppression flag (`sms_optout_at`) checked in `sm_s.py:send_text`; Twilio 21610 mirrored into state
- [ ] Re-opt-in only via consumer-initiated START/YES (fresh consent record)
- [ ] Suppression propagates to: outreach script, reply loop, contractor-lead dispatch? (opted-out homeowner lead is NOT sold with SMS history; at minimum never re-texted)
- [ ] Audit log of every opt-out (number, word, timestamp, source)

**C. Timing & volume**
- [ ] Quiet hours at send: Mon–Sat 9am–9pm, Sunday noon–9pm — recipient-local (default NA region; per-tenant tz column for real deployments)
- [ ] Per-tenant + per-user rate limits (exists at app.py:44-52, sms.py:29-32 — keep), message-cap counts disclosed in consent copy
- [ ] No sending to numbers on the National Do Not Call Registry / state DNC lists in the marketing campaign (TCPA DNC rules apply to solicitation calls; scrub regardless as defense hygiene) — no inbound-text chat affected

**D. Registration & identity**
- [ ] TCR/Twilio Trust Hub: Brand registered + **one Campaign per use case** (marketing/lead-gen = Standard $10/mo; transactional/notifications separate; OTP separate)
- [ ] Campaign message flow + ≥2-5 sample messages reference the real flow, brand name, and opt-out; URL of live opt-in page supplied; consistent naming across website/samples
- [ ] "Reply STOP" + brand/sender ID on every outbound test message; privacy policy + SMS terms publicly hosted with the CTIA "opt-in data not shared/sold" line
- [ ] Texas: consent-based-only texting (our design) → no SOS registration/bond; still honor TX quiet hours + Texas-specific DNC lists
- [ ] Country guard: block/park Canadian + non-US NANP numbers (CASL regime) unless dual-compliant

**E. Privacy (CCPA/CPRA posture for a tiny SaaS)**
- [ ] Privacy policy: catalog of PI (phone, address, email), retention periods per category, sale/share disclosure, Do-Not-Sell link, SMS-consent no-share statement
- [ ] Access + Delete endpoints (phone-keyed; easy now) and 45-day response clock; verify requests by the phone number itself (POS-CKB)
- [ ] Retention schedule: consent/audit records ≥5 years; raw leads ≤90 days unless matched to closed deal; purged on consumer request
- [ ] Data-broker registration check (CA Delete Act if selling PI for money) — sell only "clean" leads (consented), and scrub phone from contractor-facing teaser beyond masking where possible
- [ ] Intake form (contact.html) is contractor-B2B: still PI post-2022/expiration — narrow the fields you collect (already minimal)

**F. Ongoing**
- [ ] Quarterly re-check of FCC action (the vacated 1:1 rule can return; revocation rule largely effective since Apr 2025) and TX SB 140 clarifications
- [ ] Vendor consent docs re-attested at engagement and annually
- [ ] Keep the mock/test send path (`sms.py:37-39`) guarded so prod never runs on placeholder creds (already keyed off AC_placeholder/test — keep it)

---

## 5. Sources

**TCPA / FCC 2024-25**
- Eleventh Circuit vacatur of 1:1 consent rule (Jan 24, 2025): https://www.kelleydrye.com/viewpoints/blogs/ad-law-access/eleventh-circuit-vacates-tcpa-11-consent-rule ; https://www.mofo.com/resources/insights/250130-eleventh-circuit-vacates-fcc-s-tcpa-one-to-one-consent-rule ; https://www.debevoise.com/insights/publications/2025/01/the-eleventh-circuit-invalidates-tcpa-rules
- Any-reasonable-means opt-out / revocation order (eff. Apr 11, 2025): https://docs.fcc.gov/public/attachments/DA-25-312A1.txt ; https://www.covingtonblogs.com/2024/02/26/fcc-adopts-new-tcpa-consent-revocation-rules/ ; https://www.termsfeed.com/blog/tcpa-2025-any-reasonable-means-opt-out/ ; one-year partial waiver: https://www.hunton.com/privacy-and-cybersecurity-law-blog/burdensome-portion-of-tcpa-rule-delayed-through-april-2026
- Consent standard post-vacatur (including lead-form consent, *Van Elzen*): https://covelaw.com/what-counts-as-prior-express-consent-under-the-tcpa-today/ ; https://advertisinglaw.foxrothschild.com/2026/05/safe-harbor-saves-the-day-court-grants-summary-judgment-to-home-warranty-company-despite-unresolved-consent-dispute-in-tcpa-text-message-case/

**CASL (Canada)**
- https://talk-q.com/sms-messaging-regulation-in-canada ; http://ottertext.com/the-canadian-business-guide-to-sms-marketing-compliance-and-why-your-platform-matters/ ; https://www.realvalidito.com/casl-vs-tcpa-phone-marketing-compliance-canada-united-states-2026/

**Twilio / A2P 10DLC**
- Fees & registration: https://support.twilio.com/hc/en-us/articles/1260803965530-Pricing-and-Fees-for-A2P-10DLC-Service ; https://www.twilio.com/docs/trust-hub/registrations/a2p-10dlc-campaign
- Consent capture & compliance language (incl. 30924 rejection): https://static0.twilio.com/docs/api/errors/30924 ; https://www.twilio.com/docs/messaging/features/consent-api ; https://connex.digital/blog/fixing-twilio-a2p-rejection-for-opt-in-sms-campaigns-checklist-alternatives/

**State law**
- Texas SB 140 (eff. Sep 1, 2025, SMS mini-TCPA + quiet hours + registration/bond + consent exemption): https://www.alston.com/en/insights/publications/2025/08/texas-telemarketing-telephone-solicitation ; https://solutionsbytext.com/texas-mini-tcpa-update/ ; https://help.slicktext.com/understanding-sb140
- Contractor license-number ad requirements (CA B&P 7030.5, IL Roofing Act, AZ HB 2545): https://law.justia.com/codes/california/2024/code-bpc/division-3/chapter-9/article-2/section-7030-5/ ; https://www.gravel2gavel.com/advertising/ ; https://www.ilga.gov/legislation/fulltext.asp?DocName=09900SB0838enr ; https://www.azleg.gov/legtext/55leg/1r/bills/hb2545p.htm

**Privacy**
- CCPA/CPRA thresholds, sale/sharing, retention (phone = identifier; $25M / 100k residents / 50% revenue; 45-day responses): https://caselense.com/california-privacy-law-2025-small-business-cpra-ccpa-compliance-checklist/ ; https://www.jacksonlewis.com/insights/navigating-california-consumer-privacy-act-30-essential-faqs-covered-businesses-including-clarifying-regulations-effective-1126 ; https://accorppartners.com/blogs/risk-assurance/ccpa/privacy-in-your-hands-consumer-rights-in-californias-data-laws

*This report is based on published sources as of 2026-09-02 and is operational guidance, not legal advice. Verify current law before shipping; consider counsel if you intend to sell third-party-sourced leads without direct-to-consumer consent capture.*
