# OSS Libraries + Small Models to Upgrade the Lead Algorithm

**Research date:** 2026-09-02 · **Scope:** Python, Flask/SQLite stack at `roofing-lead-bot/` · **Agent:** research #4
**Context read:** `ai_conversation.py` (OpenRouter gpt-4o-mini, JSON intent), `lead_enrichment.py` (Findymail + TTLCache), `src/llm/router.py` (DeepSeek/Claude-Haiku + token clamps), `ai_filter.py` (LLM JSON extraction w/ regex fallbacks), `state_store.py` (SQLite WAL: `user_state`, `lead` w/ `quality_score`, `outbound_messages`), `vertical s/roofing.py` (hueristic `score_lead`), `frontend/app/index.html` (lead table, `quality_score`, unlock = 1 credit).

All licenses/versions below were verified via web/GitHub search on 2026-09-02. Anything not verifiable is flagged explicitly.

---

## 1. Lead scoring / classification without big-LLM cost

### 1.1 scikit-learn — TF-IDF + LogisticRegression intent classifier (and full scoring stack)
- **Library:** scikit-learn · **Repo:** github.com/scikit-learn/scikit-learn · **License:** BSD-3-Clause
- **What it does:** `TfidfVectorizer` + `LogisticRegression` gets ~90-95% on tiny 5-class SMS intents (`question|interest|schedule|buy|ignore`) with 100-300 historical messages. Also supplies `CalibratedClassifierCV` (trust-worthy probability thresholds), `Pipeline`, `train_test_split`, and one-hot/ordinal encoders for tabular lead features.
- **Plugs in:** Replace the pure-LLM intent pass in `ai_conversation.py` with a **cascade**: local classifier first; only if `P(buy|schedule)` in a gray zone (0.4-0.9) call the LLM at all. For `intent=question|ignore` at p>0.9 the LLM call (and its $ + latency) is skipped entirely — a templated response or saved-canned reply is used. Label source: existing `ai_filter.py` outputs + contractor outcomes (unlock/buy = ground truth).
- **Value:** Short-term: high (removes majority of LLM turns). Long-term: the classifier is the cheap first stage forever; LLM becomes adjudicative only.

### 1.2 LightGBM / XGBoost — tabular lead-quality scorer
- **Library:** LightGBM (github.com/microsoft/LightGBM, **MIT**) · XGBoost (github.com/dmlc/xgboost, **Apache-2.0**) · scikit-learn first (BSD-3)
- **What it does:** Gradient-boosted trees over engineered features (sqft reported, membrane type reported, budget mention, intent, response latency minutes, msg count, state from area code, dup-count, source channel, time-of-day) → probability a contractor will unlock/buy.
- **Plugs in:** New `src/core/quality_model.py` service. Trained offline on historical `lead.quality_score` + `is_unlocked`/credit-spend labels (already tracked in SQLite!). Scores the `lead.quality_score` column that the frontend shows. Replace `verticals/roofing.py::score_lead` heuristics with: hand rules when model absent/poorly calibrated → model once ≥300 labeled leads.
- **Value:** Short-term: medium (needs ~300-1000 labels — harvest from existing leads who unlocked). Long-term: highest-margin ROI on the pipeline; every 1% better ranking = contractor conversions. Keep LLM arbitration (`src/llm/router.py` candidate+evaluate) only for borderline scores.

### 1.3 SetFit — few-shot intent classification (the "no labels, no prompts" path)
- **Library:** SetFit (github.com/huggingface/setfit) · **License:** Apache-2.0 · Active: v1.1.3 (2025-08)
- **What it does:** Few-shot fine-tuning of sentence-transformers; **8 labeled examples per class** beat RoBERTa-Large fine-tuned on 3k examples. No verbalizers, tiny training cost (CPU-fine, minutes).
- **Plugs in:** When you accumulate ~50-100 real labeled SMS/Telegram exchanges, train SetFit on the 5 intents + roof-spec fields; drops in as the classifier behind the same cascade as 1.1, with better accuracy than TF-IDF. Export to ONNX via the same fastembed/onnxruntime path (§4).
- **Value:** Short-term: medium (manual labels needed). Long-term: the durable replacement for LLM intent calls.

### 1.4 fastText — supervised text classifier (mention-grade, likely skip)
- **Library:** facebookresearch/fastText · **License:** MIT
- **What it does:** Fast linear text classification to a few cents a run; **dormant** (last release 0.9.2, 2020) — no maintenance, no fixes.
- **Plugs in:** Would be a one-file drop-in for intent, but worse accuracy than SetFit and unmaintained.
- **Value:** Skip. Listed because the brief asked; not recommended over SetFit.

### 1.5 ONNX Runtime + small classification models (deployment path)
- **Library:** onnxruntime (github.com/microsoft/onnxruntime) · **License:** MIT
- **What it does:** CPU inference for exported models (MiniLM embeddings, SetFit heads, GLiNER). No PyTorch dependency at runtime.
- **Plugs in:** via fastembed (§4) or direct `onnxruntime.InferenceSession`. Keeps the Dockerfile lean — torch never enters the runtime image.
- **Value:** Short-term: zero (comes free with fastembed). Long-term: enabler for all local-model paths.

---

## 2. Dedup / entity resolution for duplicate leads

### 2.1 dedupe (python-dedupe) — **avoid primary**
- **Repo:** github.com/python-dedupe/dedupe · **License:** MIT · **Status:** inactive — last release v3.0.3 (Aug 2024), 77 open issues, no commits 6+ months.
- **Value:** Mention-grade. Active-community alternative below.

### 2.2 Splink — probabilistic record linkage (recommended for bulk dedup)
- **Library:** splink (github.com/moj-analytical-services/splink) · **License:** MIT · Active (v4.x, 2026 releases). Runtime dep `python-igraph` is GPL-2.0 — fine for internal use; irrelevant to a SaaS backend unless redistributed.
- **What it does:** Fellegi-Sunter probabilistic linkage with **unsupervised** thresholds (no training labels needed); clustering assigns entity IDs; runs on DuckDB — ~1M records/min on a laptop.
- **Plugs in:** Weekly/daily batch job (APScheduler §5) over the `lead` table: compare `phone E.164 + name tokens + company + address city` → emit merge pairs → upsert `lead_id` canonicalization (left-as-is: `lead_id` PK). For near-real-time single-message dedup use 2.3 instead; Splink is the DB-scale sweep.
- **Value:** Short-term: low/medium (batch, small data now). Long-term: the correct tool once 10k+ leads exist; prevents paying Findymail on duplicates.

### 2.3 rapidfuzz — the everyday dedup (ingestion gate)
- **Library:** rapidfuzz (github.com/rapidfuzz/RapidFuzz) · **License:** MIT
- **What it does:** Fast Levenshtein/Jaro/`token_set_ratio` fuzzy matching (C++; ~millions of cmp/s).
- **Plugs in:** In the message webhook path (new `src/core/dedupe.py`): normalize phone → E.164 (phonenumbers §3), compute `(token_set_ratio(name), len-diff zip)` against the last N leads via the FTS5 table; above 92 + same state → attach to existing lead instead of creating. Also use `process.extractBests` over `lead.contact` for the frontend lead-search fuzzy fallback.
- **Value:** Short-term: high (10 lines, kills the SMS+Telegram double-create immediately). Long-term: stays as the fast lane; Splink handles depth.

### 2.4 datasketch — MinHash LSH for huge near-dup (optional)
- **Library:** datasketch (github.com/ekzhu/datasketch) · **License:** MIT
- **What it does:** MinHash + LSH for near-duplicate detection at millions of rows, tiny memory.
- **Plugs in:** Only if FTS5+rapidfuzz shows O(n²) pain at scale. Skip for now.

### 2.5 Semantic dedup (MiniLM embeddings)
- Covered in §4 — same-owner-message variants ("is this roof still ok?" vs "still looking") that edits-based matchers miss. `cosine > 0.93` + same normalized phone → duplicate.

---

## 3. Phone + geolocation (every cheap win is in here)

### 3.1 phonenumbers (Google libphonenumber port) — **highest value-per-line in the stack**
- **Library:** phonenumbers (github.com/daviddrysdale/python-phonenumbers) · **License:** Apache-2.0
- **What it does:** Parse/validate/format any number; `phonenumbers.geocoder.description_for_number()` resolves a US number to **city/area offline** (no API, ~19 MiB metadata); `carrier` module (name, ~1 MiB); `time_zones_for_number()` (free TZ for quiet-hours §5). Also covers SMS fallback normalization of international/1-800/whatever Twilio delivers.
- **Plugs in:** New `src/core/phone.py`: `normalize_e164()`, a dedup key, and one column each for `geo_city_state` + `tz` computed at intake (cheap, blocked-free). Frontend table gains "Aventura, FL" for free; **no remaining 555/etc junk reaches scoring**.
- **Value:** Short-term: very high (zero-cost uplift: better dedup, location enrich, quiet-hours TZ). Long-term: baseline forever.

### 3.2 geopy (Oss geocoder facade; Nominatim primary)
- **Library:** geopy (github.com/geopy/geopy) · **License:** MIT
- **What it does:** One interface to 30+ geocoders (Nominatim / Bing / Google).
- **Plugs in:** Only **Nominatim** (OSM)-hosted is free: 1 req/s, non-negotiable; set real `user_agent`, wrap in `geopy.extra.rate_limiter.RateLimiter(..., min_delay_seconds=1.15)`; never block the request path — batch in a queue worker. Best for **property ZIP/address → lat/lon** and **county lookups**.
- **Value:** Short-term: medium (1 rps thottle means async batch only). Long-term: at volume, self-host Nominatim (docker-compose) or hit county GIS APIs per docs/OSS_RESEARCH.md.

### 3.3 pgeocode — offline ZIP → county/region/coords
- **Library:** pgeocode (github.com/symerio/pgeocode) · **License:** MIT
- **What it does:** Bundled postal datasets: `pgeocode.Nominatim`? no — `pgeocode.Geo("us")` gives country/state/county/city/lat-lon **offline** (no rate limits, ~3 MB download).
- **Plugs in:** Fill `zip → state/county/latlon` at intake; reuses Nominatim budget only when ZIP missing. Best source for "service area sanity" scoring (lead state vs tenant state).
- **Value:** Short-term: high (free, offline, immediate enrichment quality). Long-term: beats paid geo APIs until you need street-level (then §3.2).

### 3.4 usaddress (+ usaddress-scourgify) — US address parsing/normalization
- **Library:** usaddress (github.com/datamade/usaddress) · **License:** MIT · Status: still releases (v0.5.16 Aug 2025) but low velocity (168 open issues, 2 maintainers) — treat as **stable-but-frozen**; only useful for addresses (rare in SMS lead flow).
- **Plugs in:** Parse the occasional full address from a message into street/city/zip; pair with `usaddress-scourgify` (MIT, USPS pub-28 + RESO normalization) before feeding geopy.
- **Value:** Short-term: low (SMS rarely contains full addresses). Long-term: useful if form/web intake is added.

### 3.5 Reverse geocode free sources (summary)
Ordered cheap→expensive: (1) phonenumbers geocoder (city, offline), (2) pgeocode (ZIP→county/coords, offline), (3) Nominatim (address→point, 1 rps), (4) self-hosted Nominatim (docker, needs a machine), (5) paid (Smarty/Bing — do not add; violates the ≤4-provider envelope in docs/OSS_RESEARCH.md).

---

## 4. NER / extraction fallback (when the LLM is flaky or the circuit is OPEN)

### 4.1 GLiNER — zero-shot NER on CPU
- **Library:** GLiNER (github.com/urchade/GLiNER) · **License:** **Apache-2.0 for code AND v2/v2.1 checkpoints** (`gliner_small/medium/large-v2`, `gliner_multi-v2.1`). ⚠️ v0/v1 checkpoints are **CC-BY-NC-4.0** — never deploy those commercially; pin v2.1. Active: release v0.2.28 (2026), pip `gliner`.
- **What it does:** BERT-class encoder trained to extract **any** entity type given natural-language labels, zero-shot. `gliner_small-v2.1` (~200M) / `medium-v2.1` (~400M) run on CPU in tens of ms/msg; ONNX export available.
- **Plugs in:** `src/core/ner_fallback.py`. Labels: `{"roof_type": ["TPO","EPDM","modified bitumen","metal","shingle","flat","pitched","slope"], "square_footage": ["square feet","sq ft","sf"], "budget": ["budget","dollar","cost"], "urgency": ["asap","emergency","leak"], "house": ["address","zip"], "name": ["owner"]}` — matches invoices/messages to the fields taken from the vertical config. Rules first (regex over `verticals/roofing.py` vocab), GLiNER second, LLM only when both disagree.
- **Value:** Short-term: medium-high — this is the **circuit-breaker fallback** for `ai_conversation.py` / `ai_filter.py` today (currently they hardcode a generic "Would you like..." fallback that loses all extraction). Long-term: keeps 90% of extraction alive at $0 when OpenRouter is down or when a free-tier route exists; regression checks against the LLM via promptfoo (§7).

### 4.2 spaCy — classic NER + text pipeline
- **Library:** spaCy (github.com/explosion/spaCy) · **License:** MIT (code); **model packages are CC-BY-SA-4.0** (fine for internal scoring, share-alike only matters if you redistribute the model)
- **What it does:** Tokenizer, POS, NER, pattern matching. For **domain-specific entities** the right move is small custom `EntityRuler`/`PhraseMatcher` patterns (16-ish labels), not generic `en_core_web_sm` NER.
- **Plugs in:** Optional — GLiNER covers zero-shot better here; spaCy's rules engine is stronger for deterministic phrase lists (sqft regexes, membrane synonyms) and could host the `roofing.py` vocab cleanly.
- **Value:** Short-term: low. Long-term: if you want a trainable in-house NER for roof terms at scale, fine-tune a small spaCy model with labeled data — the more standard path than GLiNER fine-tuning.

### 4.3 AWS FLARE (zero-shot extractor, newer option) — **not verified in this environment**
- **Status:** announced Dec 2025 (Amazon, Apache-2.0 per announcement; ~8B params; strong zero-shot NER/text-extraction benchmarks). Web searches here returned no verifiable source on 2026-09-02; treat all specifics as unverified. **Recommendation:** verify on Hugging Face before adopting. GLiNER v2 is the safe, verified pick today.

---

## 5. Conversation / CRM infra: vector store for memory + semantic dedup

### 5.1 sqlite-vec — the natural fit for this stack
- **Library:** sqlite-vec (github.com/asg017/sqlite-vec) · **License:** dual **MIT OR Apache-2.0** · Status: **pre-v1** (v0.1.9 / v0.1.10-alpha.4 in 2026); community fork photostructure/sqlite-vec adds distance constraints + OPTIMIZE.
- **What it does:** pure-C extension for `vec0` virtual tables — store float/int8/binary vectors **in the same SQLite file** as leads/user_state; KNN via SQL `ORDER BY vec_matches(...) K = ?`; no server, no extra daemon.
- **Plugs in:** `conn.load_extension()` (the `sqlite-vec` PyPI wheel ships the .so for Linux). Tables: `conversation_embedding(lead_id, vector blob, text, ts)` + `message_embedding` for RAG over prior conversations ("what did we quote this homeowner?" → top-k vectors → reuse LLM history window). Semantic dedup query: same normalized phone + cosine > 0.93 → merge.
- **Value:** Short-term: medium (needs embedding model, §5.3, which is also cheap). Long-term: whole memory/RAG layer with zero infra. Fallback caution: pre-v1; pin a version; `sqlite-vss` is dead — don't use.

### 5.2 Chroma (embedded) — heavier but the most ergonomic
- **Library:** chroma-core/chroma · **License:** Apache-2.0 · v1.5.8 (Apr 2026); 1.x = **Rust core**, `PersistentClient(path=...)` runs embedded (SQLite metadata + HNSW on disk), hybrid BM25+SPLADE search landed Nov 2025; single binary server mode. Limits: ~1-5M vectors fine; metadata filters post-ANN; no HA.
- **Plugs in:** `chromadb.PersistentClient(path="data/chroma")` — a `collection` per tenant with `add/query/where`; compare vectors, don't embed in `.env`. Choose this over sqlite-vec if you want built-in sparse/dense hybrid and an upsert API; both are one-dep additions.
- **Value:** Short-term: medium. Long-term: at 10M+ vectors migrate to `pgvector`/Qdrant (Apache-2.0) — or self-host Qdrant if you outgrow the stack.

### 5.3 Embedding model via fastembed — free, CPU, ONNX
- **Library:** fastembed (github.com/qdrant/fastembed) · **License:** Apache-2.0 (library) — **check each model's card**: `all-MiniLM-L6-v2` (384-d) and `bge-small-en-v1.5` are fine for commercial use; download once at build/install and cache (`FASTEMBED_CACHE_PATH`).
- **What it does:** ONNX-based embeddings on CPU (no torch), dense + sparse (SPLADE++), cross-encoder rerankers.
- **Plugs in:** module-level singleton `TextEmbedding(model_name="Qdrant/all-MiniLM-L6-v2-onnx")`; embed message + lead text at intake; feed sqlite-vec/Chroma. Model ~90 MB, `tens of ms` on CPU. Cross-encoder reranker for the top-k. 
- **Value:** Short-term: medium-high — unlocks RAG + semantic dedup for **$0** (vs `text-embedding-3-small` at $0.02/1M — irrelevant at volume, but zero-round-trips + offline + no rate limits beat it even at moderate volume... use OpenRouter/OpenAI embedding only if you ship tiny models; local is the winner here).
- **sentence-transformers** (Apache-2.0) is the heavier (torch) equivalent — for ONNX/CPU go fastembed; use s-t only for SetFit (§1.3) training.

### 5.4 faiss-cpu / hnswlib — only above ~1M vectors
- **faiss** (github.com/facebookresearch/faiss) · **MIT** — HNSW/IVF index, in-memory; **hnswlib** (github.com/nmslib/hnswlib) · **Apache-2.0** — lighter. Both are overkill for a lead table under 100k; listed for the scale plan.

---

## 6. Drip / sequence engine (SMS follow-up scheduling)

### 6.1 APScheduler — in-process scheduler (fits the single-process Flask/waitress app + existing docs/OSS_RESEARCH.md decision)
- **Library:** APScheduler (github.com/agronholm/apscheduler) · **License:** MIT(v3) — **stable v3.11.3 (Jun 2026); v4.0.0 is STILL alpha (4.0.0a6) and officially "do NOT use in production"** — pin `APScheduler>=3.11,<4`.
- **What it does:** cron/interval/date triggers in-process; `BackgroundScheduler` runs alongside waitress; `jobstore` can be the existing SQLite DB (persist across restarts).
- **Plugs in:** new `src/drip/engine.py`: tables `drip_sequence(id, trigger, step, delay_h, template, channel)` + `drip_state(lead_id, sequence_id, step_idx, next_send_at, running_state)` and the existing `outbound_messages` as the send ledger (retry/backoff à la `error_handler.py`, cap sends/state with `rate_limiter.py`). Every N s: `WHERE next_send_at <= now AND not sent` → compose from Jinja/str templates. **Quiet hours** as a pure rule function: `8:00–21:00 local TZ` (per-lead TZ from phonenumbers `time_zones_for_number`, CTIA guidance) + optional per-lead mute/DNC flag + 1 msg/24h cap.
- **Value:** Short-term: high (the outbound machinery already exists — outbound_messages table from `state_store._ensure_outbound_table` — this completes the follow-up loop). Long-term: stays if volume is <~500 msgs/min (single process fine at that level).

### 6.2 Huey — upgrade if the process count grows
- **Library:** huey (github.com/coleifer/huey) · **License:** MIT
- **What it does:** real queued tasks w/ retries, crontab, pipelines; storage backends **Redis, SQLite (`SqliteHuey`), Postgres, filesystem** — zero-core-deps with SQLite.
- **Plugs in:** when waitress scales to 2+ processes (APScheduler double-fire risk): `SqliteHuey("t2b", autocommit=True)` replacing the in-process scheduler; tasks = send_message_step, enrich_lead, nightly dedup sweep (Splink §2.2), nightly backup.
- **Value:** Short-term: not now. Long-term: correct step before Celery.

### 6.3 Celery + Redis/RabbitMQ — **skip**
BSD-3 licensed, but contradicts the stack's own "no daemons / no Redis" directive (docs/OSS_RESEARCH.md §2) — only revisit if volume demands multi-node workers.

---

## 7. Content generation / lead search + ranking

### 7.1 SQLite FTS5 — no new infra, BM25 ranking
- **What it does:** bundled with Python's sqlite3 — full-text index; `rank = bm25(docid)`; trigram tokenizer for typo/fuzzy; utf8 tokenizer for names. Zero license/install. (Postgres `tsvector`+`ts_rank`+`pg_trgm` — BSD-3 — only wins if you migrate the whole DB; not worth it for this size.)
- **Plugs in:** `CREATE VIRTUAL TABLE lead_fts USING fts5(company, contact, roof_type, address, zip, phone, content='lead')` + trigger on insert; frontend `searchLeads()` currently hand-filters `currentLeads` client-side — back it with `SELECT ... WHERE lead_fts MATCH ? ORDER BY bm25(lead_fts)`; typo-tolerant via trigram tokenizer + rapidfuzz fallback (§2.3). Also reuse for the "similar recent leads" check used by dedup.
- **Value:** Short-term: high (20 min to implement, replaces the client-side filter, unlocks typo tolerance). Long-term: permanent.
- **Ranking order (cheap→smart):** FTS5 bm25 → + rapidfuzz bonus for name → + embedding cosine (MiniLM) → + quality_score cross-reference. The last is the "lead ranking" that actually sells.
- **Canned content/nurture:** template rows in SQLite (pre-rendered per vertical), no LLM on repeat sends; LLM only for open-ended replies (already the case in ai_conversation.py).

---

## 8. Cheap-extraction / caching / evals (the "make it cheaper" set)

### 8.1 OpenRouter structured outputs + client-side validation (biggest immediate win)
- **Verified:** OpenRouter supports `response_format: {"type": "json_schema", ...}` on ~289/371 models (May 2026 snapshot); set provider preference `require_parameters: true` so only schema-supporting endpoints are routed; `strict: true` where supported (OpenAI/Groq/Together/x.ai/native-OR). **DeepSeek accepts only `json_object` mode** — the "schema" is enforced client-side; v3.2 advertises no structured output at all (retry-loop risk without local validation). Pair every extraction with **pydantic `TypeAdapter`** (already a dependency) + `json_repair` (MIT) as the last-resort parse (like `ai_filter.extract_json` but schema-typed). OpenRouter's "Response Healing" plugin also reduces invalid JSON.
- **Value:** Short-term: very high — eliminates a chunk of the malformed-JSON retries that cost latency + tokens; Long-term: permanent.

### 8.2 Prompt caching + sticky routing + token clamps
- **Verified:** OpenRouter: fixed `session_id` (or `x-session-id` header) → sticky routing so requests hit the same provider cache; verify hits via `usage.prompt_tokens_details.cached_tokens`, `cache_write_tokens`, `cache_discount`. **DeepSeek cache-hit ≈ $0.028/M vs $0.28/M miss (10x), and V4-Pro tiers ~99% off on cache hits.** Anthropic models need 1,024–4,096-token minimum prefixes (your system prompt is ~80 tokens → cluster model prompts into fewer, shared system prompts or bundle static context). Keep system prompt **byte-stable** (no location/variable in the first 64 tokens), reuse the `src/llm/router.py` TOKEN_CLAMPS (350-max) — verified as the right idea already.
- **Plugs in:** cache key = rewrite system prompt exactly once per (vertical, location) constellation; `max_tokens` clamps; drop history ordering so the prefix stays identical across turns.
- **Value:** Short-term: high; Long-term: permanent.

### 8.3 diskcache for persistent caching (post-restart)
- **Library:** diskcache (github.com/grantjenks/python-diskcache) · **License:** Apache-2.0 — `TTLCache` today is in-memory only (enrich cache resets on restart); DiskCache persists, faster than SQLite for repeated key lookups by orders of magnitude, supports `memoize`.
- **Plugs in:** swap `cachetools.TTLCache` in `lead_enrichment.py` for `CachedDisk` + same TTL; cache FTS/embedding lookups and LLM responses keyed on `(model, prompt-fingerprint)`.
- **Value:** Short-term: medium; Long-term: permanent. (Optional: `tiktoken` — MIT — for exact token-count clamps instead of character estimates.)

### 8.4 promptfoo — cheap evals of extraction/intent prompts
- **Library:** promptfoo (github.com/promptfoo/promptfoo) · **License:** MIT · (now under OpenAI but explicitly stays MIT + open source; active Aug 2026; `pip install promptfoo`; Docker/CI).
- **What it does:** declarative YAML test sets: prompts × models × assertions (`icontains`, `equals`, JS/JSON assertions, custom embeddings, semantic metrics, model-graded); side-by-side runs across providers incl. **DeepSeek**; JSON/HTML/JUnit output with CI exit codes.
- **Plugs in:** `research/evals/intent.yaml` + `roof_spec.yaml` with 60-120 historical anonymized messages and expected JSON; wire against (a) current prompt/model, (b) a proposed change (new prompt, json_schema mode, cheaper model, GLiNER fallback) — one command gates a model/prompt swap. Guardrails beats intuition on the single most important prompt in the app (extraction).
- **Value:** Short-term: medium-high (an hour to build the first suite, prevents regressions on every future "better prompt"). Long-term: permanent; also red-team the injection defenses in the system prompt. (Alternative: DeepEval — Apache-2.0, pure-python/pytest — if you want evals inside pytest instead of a CLI.)

### 8.5 LiteLLM (optional — skip if routing stays on OpenRouter)
- **Library:** litellm (github.com/BerriAI/litellm) · **License:** MIT — unified API + Redis/SQLite **cache layer**, budgets, logging, router. The repo intentionally wraps OpenRouter directly (`KEYS.openrouter` in `config.py`); LiteLLM would buy caching/budget at the cost of a new dependency. Only consider if you add multiple providers or want spend-guard rails.

---

## Build-vs-buy table (V = verified license 2026-09-02)

| Component | Build | Buy/Service | Recommendation |
|---|---|---|---|
| Intent classification | scikit-learn TF-IDF+LogReg → SetFit (V: Apache-2.0) | OpenRouter LLM (keep for gray zone) | **Build cascade; buy adjudication** |
| Lead quality scoring | rules → LightGBM/XGBoost (V: MIT/Apache-2.0) on features | (none) | **Build** — labels already in `lead.is_unlocked` |
| Duplicate detection (live) | rapidfuzz (MIT) + phonenumbers E.164 (Apache-2.0) | (none) | **Build — do this week** |
| Duplicate detection (bulk sweep) | Splink (MIT) + DuckDB | (none) | **Build later (10k+ leads)** |
| Embeddings | fastembed (Apache-2.0) + MiniLM ONNX | OpenAI `text-embedding-3-small` ($0.02/1M) | **Build** ($0/lead, offline); API only as failover |
| Vector store | sqlite-vec (MIT OR Apache-2.0, pre-v1) or Chroma embedded (Apache-2.0) | (none) | **Build, pin version** |
| Extraction fallback (NER) | GLiNER v2.1 (Apache-2.0, verified) + regex rules | LLM (primary only) | **Build fallback** — turns circuit-break $0-alive |
| Phone parse/geo | phonenumbers (Apache-2.0, offline geocoder) | Twilio Lookup paid | **Build — pure win** |
| ZIP/address geo | pgeocode (MIT), usaddress (MIT, semi-frozen), geopy+Nominatim (MIT, 1 rps) | Smarty/Bing | **Build**; host Nominatim if volume grows |
| Lead search | SQLite FTS5 + bm25 + trigram (bundled) | Elasticsearch/Meilisearch | **Build first; revisit at 100k rows** |
| Conversation memory/RAG | sqlite-vec/Chroma + fastembed | (none) | **Build** |
| Drip scheduler | APScheduler 3.11 (MIT, **v4 = alpha, don't**) + SQLite jobstore | Twilio Studio (paid) | **Build on existing outbound_messages** |
| Task queue (scale) | Huey (MIT) w/ SqliteHuey | Celery+Redis | **Buy nothing; build Huey** at 2+ processes |
| JSON robustness | pydantic TypeAdapter (already a dep) + json_repair (MIT) | OpenRouter Response-Healing plugin | **Build locally; plugin as belt** |
| Prompt caching | byte-stable system prompt + session_id sticky routing | (none — OpenRouter feature, free) | **Adopt free feature** |
| Evals | promptfoo (MIT) / DeepEval (Apache-2.0) | LangSmith/Braintrust (paid) | **Build with promptfoo** |
| Enrichment (email) | (keep Findymail; fewer calls now possible via dedup+rules) | Findymail (allowed provider) | **Buy, shrink spend via dedup** |

---

## Stack upgrade path (quality-per-dollar ordered)

**Phase 0 — this week, ~0 deps, ~0 risk (biggest immediate wins)**
1. **phonenumbers everywhere**: E.164 normalize every inbound number; dedup key = E.164 + token-set name + state (via offline geocoder). Kills double-creates (SMS+Telegram) and junk numbers (555/800s) before they hit Findymail spend. Stores city/state + per-lead TZ for quiet hours.
2. **pydantic TypeAdapter + json_schema extraction**: wrap `ai_filter.py`/`ai_conversation.py` outputs in a strict schema; on OpenRouter add `response_format: json_schema` with `strict: true` + `require_parameters: true`; json_repair last resort. Fixes malformed-JSON retries (latency + tokens) at zero cost.
3. **SQLite FTS5 (trigram) + rapidfuzz** for the frontend lead search and near-dup catch at intake.
4. **APScheduler 3.11.2+ drip skeleton** on the existing `outbound_messages` table + quiet-hours + 24h-cap rules + `drip_sequence/drip_state` tables.

**Phase 1 — this month (ML lite: still $0 marginal cost, moderate code)**
5. **fastembed (MiniLM ONNX) + sqlite-vec**: embed every message+lead; table `lead_embedding`; (a) semantic dedup (cosine > 0.93 + same phone), (b) conversation RAG for follow-up questions ("what did we quote them"), (c) optional embedding-acceleration of intent classifier.
6. **Intent cascade**: TF-IDF+LogReg on existing extracted labels; confident `ignore|question` skips LLM entirely (~50-70% of turns saved); gray zone → LLM as today. Record classifier accuracy per class in logs.
7. **GLiNER v2.1 NER fallback** wired to the circuit-breaker path → no more total extraction loss on OpenRouter outages; also acts as cross-check on LLM extraction (flag disagreements for labeling).

**Phase 2 — quarterly (model upgrade: needs labels, ~1-2k rows)**
8. **quality_model service**: LightGBM/XGBoost on label = `is_unlocked` + credit-spends; features from all of the above; replace `roofing.score_lead` heuristics; calibrate; keep LLM arbitration for borderlines only.
9. **SetFit intent+field classifier** trained on phase-1 disagreements + manual labels; ONNX-export; retire most LLM turns.
10. **Weekly Splink dedup sweep** + **nightly backup/repack** (already have `backup_db.py`, `scripts/t2b_backup.sh`).

**Phase 3 — only at growth signals**
11. Huey (2+ waitress processes), self-hosted Nominatim / county GIS (heavy geo), pgvector/Qdrant (>1M vectors, >50k leads/month), FLARE-style 8B zero-shot NER (verify license first; GLiNER remains the safe default).

**Operational guardrail (starting now):** promptfoo eval suite (`research/evals/`) on the extraction prompt — every prompt/model/fallback change must pass the same 60-120 golden messages before deploy. This is what makes every other upgrade safe.

---

*Research notes: license/version facts verified via GitHub/PyPI/HF/web on 2026-09-02; item 4.3 (AWS FLARE) could not be independently verified — flagged. No repo files were modified besides this report.*
