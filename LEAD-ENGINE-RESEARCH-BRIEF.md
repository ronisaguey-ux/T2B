RESEARCH BRIEF — T2B LEAD ENGINE
"Best leads, any customer, any place on Earth, for dirt cheap."

You are a research engineer. Your job is to find everything that would make a
roofing-lead engine produce more, better, cheaper leads anywhere in the world, and
to prove your recommendations by running them on this machine. Deliver a ranked,
evidenced report. Do not write production code yet — this pass ends in decisions,
not features.

================================================================================
1. THE BUSINESS REALITY (this constrains every recommendation)
================================================================================

T2B sells scored roofing leads to small contractors. We have no brand, no
recognition, and no marketing budget. We compete on price alone.

  Plans: $5 / $15 / $30 per month.

That is the whole budget. A contractor on the $5 plan paying $5/month must still be
profitable for us, which means the fully-loaded cost of a QUALIFIED lead has to be
close to zero. Treat these as hard ceilings:

  Sourcing (finding the business/homeowner)   < $0.005 per raw record
  Enrichment (email, phone, firmographics)    < $0.005 per record
  Verification (is this contact real)         < $0.002 per record
  Qualification (LLM scoring/classification)  < $0.005 per record
  TOTAL per qualified lead                    < $0.05, target < $0.01

If a recommendation cannot fit under those numbers at our volume, say so explicitly
and put it in a separate "only viable at scale" section. Do not silently assume
volume we do not have.

Current monthly infrastructure cost is near zero. It must stay near zero.

================================================================================
2. THE ONLY PAID THINGS WE ARE ALLOWED TO DEPEND ON
================================================================================

We have deliberately limited paid dependencies to exactly three. This is a
constraint, not a preference:

  1. Stripe        — taking payment from contractors
  2. Twilio        — sending/receiving SMS
  3. OpenRouter    — LLM inference (we also run a local keyless router as fallback)

Everything else must be FREE, KEYLESS, or SELF-HOSTED. "Free tier" that expires,
rate-limits us into uselessness, or requires a credit card is NOT free — classify it
honestly. Paid APIs may be proposed ONLY in a clearly-marked section with:
  - exact price per call / per 1k / per record,
  - the monthly cost at 1k, 10k and 100k records,
  - what breaks if we drop it,
  - and a free alternative we would use instead.
An unproven "it's worth it" is not an argument. Show the arithmetic.

================================================================================
3. WHAT WE HAVE TODAY (extend this, do not replace it)
================================================================================

Stack: Python 3.12, SQLite, Flask + Waitress, duckdb, a local keyless LLM router on
http://127.0.0.1:8790 (OpenAI-compatible), Playwright available, an LLM router we own.

Current lead pipeline:
  - Sourcing:      Overture Maps places (Parquet on S3, keyless, global) via duckdb
                   https://overturemaps-us-west-2/release/2026-08-19.0/theme=places/type=place/*
  - Geocoding:     Nominatim / OpenStreetMap (keyless, rate-limited, fair-use)
  - Filtering:     an LLM relevance filter (ai_filter.py, uses our router)
  - Enrichment:    paid Findymail (key often absent) + a free fallback that reads
                   emails off each business's own website
  - Dedup:         in-module deduplicate()
  - Scoring:       a scoring module over extracted slots (size, age, damage, urgency)
  - Delivery:      CSV/JSON export
  - Intake:        a consumer web form and inbound SMS

Known weaknesses, confirmed by measurement — treat these as the problem statement:
  - Overture category labels are short ("roofing", not "roofing contractor"), so naive
    phrase matching silently returns zero.
  - Overture supplies phone + website but NEVER an email; our only email path is
    scraping a website, which misses businesses with no site.
  - No address verification, no phone validation, no DNC/opt-out scrubbing at source.
  - No deduplication across sources or across time.
  - No signal of INTENT (a roof that just got damaged) — only a directory of
    businesses that exist.
  - Coverage of non-US markets is untested.

================================================================================
4. WHAT "BEST LEAD" ACTUALLY MEANS — optimise these, in this order
================================================================================
  1. REACHABILITY   — can we actually contact them (valid phone / deliverable email)
  2. INTENT         — is there a reason to buy NOW (storm, leak, permit, new listing)
  3. FIT            — right trade, right geography, right size
  4. FRESHNESS      — is the data current, not a 2019 scrape
  5. COMPLIANCE     — are we legally allowed to message them (TCPA, DNC, GDPR, CAN-SPAM)
  6. COST           — per the ceilings above
  7. COVERAGE       — does it work outside the United States

A lead we cannot legally or technically contact is not a lead, however well scored.

================================================================================
5. RESEARCH SCOPE — go stage by stage, and be exhaustive
================================================================================

A. DISCOVERY / SOURCING (find the entities, worldwide, free)
   - Overture Maps (what else is in the dataset? divisions, buildings, addresses?)
   - OpenStreetMap / Overpass API — what trades are well tagged, where is it weak?
   - National business registries that are open data: UK Companies House, US state
     registries, EU equivalents, India/Australia/Canada. Which have free bulk or API?
   - Open address datasets, cadastral/parcel data (often reveals property age & size)
   - Permitting portals: building permits are frequently public and often free/open —
     a new roof permit IS an intent signal. Find every city that exposes them and any
     aggregator (Open Data portals, Socrata, CKAN, ArcGIS Hub).
   - Storm/hail/wind events: NOAA/NWS data, hail swath datasets — free, and the single
     strongest intent signal for roofing.
   - Property data: tax assessor records, county appraisal districts — often free.
   - Real-estate listings (new listings / recently sold = likely roof work).
   - Any "awesome-*" list, dataset catalogue, or aggregator of open business data.

B. CONTACT DISCOVERY (the phone and the email)
   - Keyless email discovery: website scraping at scale, common patterns
     (info@, contact@), MX/SMTP probing (careful: legality and deliverability)
   - Free phone number discovery and normalisation
   - What works for businesses with NO website
   - Self-hostable email finders on GitHub (SMTP verification, pattern engines)
   - Anything that turns a registered company number into a contact

C. VERIFICATION (make the list real, not a list of dead numbers)
   - Email: syntax, MX, SMTP, disposable detection, role-account detection
   - Phone: line type (mobile/landline/VoIP), carrier, reachability — free options?
   - Address: normalisation, geocoding confidence, duplicate detection
   - DNC / opt-out scrubbing, and how to keep it fresh without a paid DNC API

D. DEDUPLICATION & ENTITY RESOLUTION
   - Matching the same business across sources (fuzzy name + address + phone)
   - Libraries for record linkage (e.g. dedupe, splink, rapidfuzz) — licence and quality
   - Blocking strategies for millions of records on SQLite / duckdb

E. INTENT & TIMING
   - Permits, storms, listings, moves, business formation — ranked by signal strength
   - Anything global, not US-only
   - How to detect "this roof is old / this building just sold" cheaply

F. ENRICHMENT & SCORING
   - Free firmographic data (size, revenue band, trade, years active)
   - Property attributes: roof age, square footage, material, from open data
   - Scoring approaches: rules vs models; what is defensible with tiny data

G. INFRASTRUCTURE & COST
   - Everything must run on ONE modest machine, or free tiers, at 100k+ records
   - duckdb, SQLite, Parquet, Polars, DuckLake — what actually scales here
   - Self-hosted options for anything we would otherwise pay for
   - Storage/compute cost of keeping a global dataset current

H. COMPLIANCE & DELIVERABILITY (non-negotiable)
   - TCPA and US state mini-TCPA; quiet hours; express consent for SMS
   - CAN-SPAM for email; GDPR/UK-GDPR for EU contacts; what changes for non-US
   - Sending reputation: warmup, throttling, per-carrier limits
   - How to keep source data compliant when it is scraped or bulk-imported

I. TOOLING TO ADOPT
   - GitHub repos worth taking outright (licence, activity, correctness)
   - Skills / MCP servers / CLI tools that would improve this specific pipeline
   - Anything that replaces a paid dependency with something self-hosted

================================================================================
6. WHERE TO LOOK
================================================================================
  - GitHub: search topics (business-data, open-data, lead-generation, web-scraping,
    record-linkage, email-verification, osm, openstreetmap, duckdb, etl), plus
    "awesome" lists for each. Read the actual source, not the README alone.
  - Hugging Face: datasets for business/property/address data; small models for
    classification and extraction we could self-host.
  - Government open-data portals, Socrata, CKAN, ArcGIS Hub, data.gov, EU Open Data.
  - Model and vendor docs for the free tiers we already touch.
  - Papers only where they change the approach (entity resolution, matching, active
    learning) — cite the finding, not the vibe.

================================================================================
7. THE RULES OF EVIDENCE (this is how the report will be judged)
================================================================================
  - VERIFY BY RUNNING. A repo is not "good" because it has stars. Clone it, run it on
    real inputs, paste the command and the output. A claim without a command is a
    rumour and will be treated as one.
  - Every factual claim cites its source: repo + commit, doc URL, or your own command
    and output. No source, no claim.
  - STATE THE FAILURE MODE. For each recommendation: how does it break, what does it
    cost when it breaks, and what is the fallback?
  - DISTINGUISH "free" from "free tier". Say which. Say the limit. Say what happens
    at the limit.
  - NO FABRICATION. If you did not verify something, label it UNVERIFIED. Never invent
    a repo, an endpoint, a price, or a field name.
  - MEASURE COVERAGE, don't assert it. "Global" means you tested at least two
    non-US markets and reported the counts.
  - Prefer the smallest thing that works. One duckdb query beats a service.
  - If something is genuinely not available for free, say so plainly and move on.

================================================================================
8. DELIVERABLE — one report, in this shape
================================================================================

  PART 1 — TOP 10 RECOMMENDATIONS
  A ranked table. Columns:
    rank | what it is | pipeline stage | free / keyless / self-hosted | cost @10k
    | licence | integration effort (S/M/L) | expected lift | confidence

  PART 2 — DETAIL CARDS
  One card per recommendation:
    - What it is, and the exact source (repo/URL + commit or version)
    - The problem it solves, tied to a weakness named in section 3
    - How to use it here: concrete install/run commands, Python usage if any
    - What I ran, and the output (paste it)
    - Cost arithmetic at 1k / 10k / 100k
    - Coverage: which countries did I verify, and the counts
    - Failure modes and the fallback
    - Licence and any commercial restriction

  PART 3 — THE INTENT QUESTION
  The single highest-value addition to this engine is a source of INTENT (damaged
  roof, new permit, recent sale, storm path). Rank every free source you found by
  signal strength per dollar, and name the one you would wire first.

  PART 4 — WORLDWIDE COVERAGE
  For at least 3 non-US markets (e.g. UK, Germany, India, Brazil, Australia): which
  sources work, what they return, what is missing. Test and report numbers.

  PART 5 — PAID, ONLY IF JUSTIFIED
  Anything worth paying for, with the arithmetic and the free alternative. Keep this
  section short. We are not buying our way out of this.

  PART 6 — WHAT I REJECTED AND WHY
  Sources you evaluated and discarded, with the one-line reason. This is as valuable
  as the recommendations: it stops the next person repeating the work.

  PART 7 — BUILD ORDER
  What to implement first, second, third, in the order that produces a usable lead
  soonest. Each step needs a definition of done that can be measured.

================================================================================
9. HARD LIMITS
================================================================================
  - Do not add a paid dependency to the core path.
  - Do not propose anything requiring a credit card to evaluate.
  - Do not propose a rewrite. Extend the existing pipeline.
  - Do not recommend scraping a site whose terms forbid it; if you think it is worth
    the risk, flag it explicitly as a legal question for the owner, not a decision.
  - Do not pad the report. A short, proven list beats a long, plausible one.
  - If the honest answer to a section is "nothing good exists for free", write that.
    A negative result reported clearly is a result.

Start by reading the existing pipeline so your recommendations fit it:
  roofing-lead-bot/overture_source.py, lead_sourcing.py, lead_enrichment.py,
  geocode.py, ai_filter.py, pipeline.py, delivery.py
