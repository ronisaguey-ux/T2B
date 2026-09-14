# T2B scraping engine — research brief (READ FIRST)

You are ONE of 10 parallel research agents building the plan for a **general-purpose
lead-scraping engine** for T2B. You will never see the other nine. Each writes to
their own file.

## HARD RULES

1. **RESEARCH AND REPORTS ONLY.** Your ONLY writable file is your report at the
   path in your brief. Do not edit, create or delete ANY other file. Other agents
   are working in the same repo; an edit outside your report collides and is discarded.
2. **Never run git commands that mutate** (commit/checkout/reset/clean/stash/push).
3. **Never `pkill`** — denied on this box; kill by pid only.
4. **Never print, copy or echo secrets.** `.env`, API keys, tokens.
5. **NEVER FABRICATE.** Do not invent a repo, a URL, an API endpoint, a rate limit
   or a licence. If you cannot verify it, mark `"confidence": "low"` and say what
   you could not check. A wrong API shape in this plan costs days.
6. **VERIFY, DON'T TRUST.** A repo's README is a claim, not a fact. Check it is
   still maintained (last commit), that it is actually installable, and what its
   LICENCE really is. Star counts are not evidence of fitness.
7. Every claim about *this* repo points at `path/file.py:LINE`. Every claim about
   an external tool carries a URL and a licence.

## THE PRODUCT — this is not an outreach bot

T2B is a **lead-harvesting SaaS**. The flow is entirely inbound:

1. A random business anywhere in the world buys a subscription.
2. They **describe the leads they want** — industry, location, size, whatever
   qualifies a lead for them.
3. **Our bots go and find those leads** (this is the piece that does not exist).
4. We hand the leads back **in their format of choice** — CSV, PDF, Markdown, JSON.

**The client's client does not exist. Businesses buy this to GET leads.**
Nobody cold-texts anybody. No consent/TCPA exposure in the scraping lane — we
deliver a list, the buyer contacts however they legally choose.

**It must be general purpose**: "find me dentists in Berlin", "SaaS companies
hiring SDRs", "roofing contractors in Miami". Not roofing-specific, not
US-specific. Any industry, any country.

## THE ECONOMIC CONSTRAINT — dirt cheap is the strategy

The owner's words: *"since we are doing dirt cheap, we must rely on
opensource/free services as much as possible, to keep costs down for us, so we
can provide to customer dirt cheap."*

So **cost is a first-class ranking criterion**. Rank every option by:
- **$ per lead** (free > free-tier-with-limit > cheap API > paid)
- **$/month floor** even at zero usage
- whether it needs a **paid key** to do anything at all
- **rate limits** and what they mean at realistic volume

A source that is free but legally unusable is worth less than one that is cheap
and clean. A source with a 1,000/month free tier beats one that costs $0.10/lead
if it covers the need.

## THE EXISTING CODE (verify, do not trust this map)

Repo root `/home/roni/Roni_workspace/t2b`, app in `roofing-lead-bot/`.

| file | what it is |
|---|---|
| `lead_sourcing.py` | **71 lines total.** `sanitize_lead`, `read_csv_with_bom_handling`, `deduplicate_leads`, `validate_leads`. It reads a CSV you already have. This is the ENTIRE acquisition layer today. |
| `lead_enrichment.py` | Findymail (paid, `api.findymail.com`) — name+domain → email. That is ENRICHMENT; you must already have the person. |
| `ai_filter.py` | `filter_leads(leads, criteria, ...)` — an LLM keep/reject filter against a free-text `criteria`. **This is the natural interface for "customer requirements"** — read it and reuse its shape. |
| `src/core/schemas.py` | Pydantic models — read `LeadSchema`, that is the lead shape everything must produce. |
| `state_store.py` | SQLite. `lead` table with a `lead_data` JSON column. |
| `main.py` | CLI: `serve`, `migrate`, `seed`, `import-csv`, `dry-run`. |
| `worker.py` | background thread, `start_worker()`. |
| `frontend/` | static SPA. `consumer.html` + `assets/js/consumer.js:36` is a form whose `submitForm()` **hides itself and sends the data nowhere** — no export, no delivery exists anywhere. |
| `start_outreach.py` | 49 lines, blocked to `ALLOWED_TEST_NUMBERS`. Not part of this product. |

**Environment:** venv at `.venv` (has `requests`, `httpx`, Flask). NOT installed:
scrapling, playwright, bs4, lxml, selectolax. System python 3.12.8. No sudo.
Node/bun/npx available. **Anything you recommend must install without root** — a
venv pip install or `npx` is fine; anything needing system packages is not.

**Known dead ends (do not re-report as new):**
- `capabilities.md:77` claims "property/parcel/permit via county GIS + public
  records" — **that code does not exist** (arcgis 0 files, parcel 0, assessor 0).
- `src/llm/router.py` is dead code; the live path is `ai_conversation.py`.
- T2B is pinned to **`deepseek-flash`** only.

## YOUR REPORT — one file, valid JSON

```json
{
  "track": "<track id from your brief>",
  "agent": "<short name>",
  "summary": "3-6 sentences: the headline recommendation and why",
  "findings": [
    { "id": "S<track>-F1", "title": "short",
      "symptom": "what is missing or wrong today",
      "root_cause": "the mechanism, with file:line for our code",
      "evidence": ["concrete: a URL that returns 200, a measured response, a file:line"],
      "confidence": "high|medium|low",
      "impact": "what it costs the product" }
  ],
  "options": [
    { "id": "S<track>-O1", "name": "the tool/source",
      "url": "", "license": "", "maintained": "last commit / release date",
      "what_it_gives": "the actual data fields it returns",
      "coverage": "geography + industry breadth, honestly scoped",
      "cost": {"free_tier": "N/month or none", "paid": "$X per 1k leads", "key_required": true},
      "install": "exact command, and whether it needs root",
      "rate_limits": "measured or documented",
      "legal": "ToS / robots.txt / data-protection posture — say if it is grey",
      "verdict": "adopt|adapt|reject + why",
      "integration": "which of our files it plugs into and how" }
  ],
  "recommended": "the ranked shortlist for this track with reasons",
  "verification_plan": "the exact commands/steps that PROVE the recommendation works",
  "external_research": [
    { "what": "repo/doc", "url": "", "why": "what it gives us", "license": "", "verdict": "adopt|adapt|reject+because" }
  ],
  "open_questions": ["what you could not determine, and what would settle it"]
}
```

**Test what you can, cheaply.** You may make real HTTP calls to free endpoints
(with a proper `User-Agent`) to prove a source works — that is the difference
between a plan and a guess. **Do not** sign up for paid services, do not spend
money, do not install anything system-wide. Rate-limit yourself; a handful of
requests per source is enough to prove reachability.

**Scripts go in `/tmp/`, never the repo.** A discovered API that you actually
called and got real data back from is worth ten that you only read about.

**Write the report EARLY and rewrite as you refine** — a watchdog kills agents on
this box (RAM >85%). Several agents on this project were killed mid-work; only
the ones who wrote early kept their findings. Aim to have a draft on disk inside
ten minutes.
