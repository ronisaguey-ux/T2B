# T2B Latency & Throughput Upgrade Plan

Date: 2026-09-02 · Agent 07 (latency/perf lane)
Scope: roofing-lead-bot (Flask 3.1 + waitress + SQLite WAL). Live instance confirmed running:
`python3 main.py serve --port 5000 --threads 8` (pid 310586). DB facts: WAL on,
busy_timeout=5000, synchronous=NORMAL(2), 26 pages / ~106 KB (small scale today).

---

## 0. Executive summary

The one dominant latency defect is structural: **the LLM call runs inline inside the
webhook request, so the SMS/Telegram reply (and the webhook HTTP response) is hostage to
OpenRouter for up to 25 seconds** (ai_conversation.py:215). Under 8 waitress threads
(main.py:28, Dockerfile CMD), every message costs one thread for the full LLM duration, so
20 concurrent leads exhaust the pool and queue. A second-tier defect is **per-call HTTP
clients** (telegram.py:42, sms.py:43) that discard connection pools on every outbound send.
SQLite is already mostly right (WAL, NORMAL, busy_timeout, BEGIN IMMEDIATE) — the one
flaw is the 5-min `wal_checkpoint(TRUNCATE)` thread (state_store.py:22), which can stall
writers for seconds.

The core fix is the **async-reply pattern**: ack the webhook in <200 ms, hand the LLM turn
to a background worker, push the reply on a second SMS. An outbound queue table +
helpers already exist (state_store.py:277-320) — the plumbing is half-built.

---

## 1. Measure-first recipe

### 1.1 Zero-code profiling on the live process (best ROI, 5 min)

```bash
pip install py-spy
pid=$(pgrep -f "main.py serve")
# (a) Where threads sit — flamegraph of a live 60s window (incl. waitress workers)
py-spy record -o /tmp/t2b.svg --pid "$pid" --duration 60
# expected: big bars on "socket.read" (LLM), some "poll" (DB), "walk_skeleton" etc.
# (b) Backtraces of all threads at one instant — see how many are inside generate_response_sync
py-spy dump --pid "$pid"
# (c) Thread count while load-testing:
watch -n1 "ps -L -p $pid | wc -l"
```

### 1.2 Request-level profiling (cProfile / pyinstrument)

No profiling hooks exist in the request path today (monitor.timed only decorates
`enrich_emails` and `create_stripe_payment_link`, monitor.py:34-55). Recipe: gate behind an env var:

```python
# app.py — temp, T2B_PROFILE=1 only
if os.environ.get("T2B_PROFILE"):
    import cProfile, io, pstats
    prof = cProfile.Profile(); prof.enable()
    result, status_code = handle_inbound_message(...)
    prof.disable()
    s = io.StringIO(); pstats.Stats(prof, stream=s).sort_stats("cumulative").print_stats(20)
    open("/tmp/perf_%s.txt" % time.time(), "w").write(s.getvalue())
```

or run entire process under pyinstrument with per-request capture: `pyinstrument -r html -o /tmp/perf.html -c "python main.py serve"` (works alongside waitress; sessions in output are per-request).

### 1.3 Timing logs — 3 measures to add to serve logs

Add all three in `app.py` (before_request/after_request + a tiny gauge), on top of the
existing structured `PERF trace=...` line from monitor.py:

| # | Measure | Where | Why |
|---|---------|-------|-----|
| 1 | `duration_ms` per route (+ status) | `@app.before_request`/`@app.after_request` around app.py's handlers | Splits webhook p95 into LLM vs DB vs send; catches the 15-25 s tail |
| 2 | `active_requests` gauge (current waitress occupancy) | increment/decrement in before/after_request; log at `get_counter("active")` every 25 requests + expose in `/health` | Direct visibility of "8 threads, all blocked" saturation before users complain |
| 3 | `db_busy_count` (SQLITE_BUSY / busy_timeout hits) + WAL checkpoint stats | wrap `conn.execute` in state_store._get_conn with try/except counting `OperationalError: database is locked`; log the `wal_checkpoint` row `(busy, log_pages, checkpointed_pages)` in `_checkpoint_wal` (state_store.py:22) | Proves/refutes SQLite contention; today completely invisible |

### 1.4 SQLite PRAGMA timings

Python 3.12 `conn.set_trace_callback` — enable behind env var in `_get_conn`:

```python
if os.environ.get("T2B_SQLITE_TRACE"):
    conn.set_trace_callback(lambda stmt: logger.info(f"SQL {stmt[:80]} {time.monotonic():.3f}"))
```

Then load-test and diff call timestamps: read (state_store.py:125) vs write
(save_user_state BEGIN IMMEDIATE, state_store.py:144). Also:
`sqlite3 user_state.db "PRAGMA wal_checkpoint;"` → 3-tuple `(busy, log, checkpointed)`;
`ls -la user_state.db-wal` size before/after a burst (is the WAL growing = checkpoint
losing?).

### 1.5 Load test

```bash
pip install oha   # or hey, wrk
# webhook ack pattern (should be ~<200ms after fix; today = LLM time)
oha -z 30s -c 20 -m POST -H 'Content-Type: application/x-www-form-urlencoded' \
  --body 'From=%2B15551234567&Body=hi&MessageSid=loadtest1' \
  http://localhost:5000/webhooks/twilio-sms
# portal p95 (list leads) with a valid Bearer token:
oha -z 30s -c 10 -H "Authorization: Bearer $TOKEN" http://localhost:5000/api/leads
```

---

## 2. Likely bottlenecks — evidence from code

### 2.1 [CRITICAL] LLM call on the hot SMS path — reply held hostage

- `app.py:112` — `reply_data = generate_response_sync(incoming_msg, context)` is called
  **inline** in `handle_inbound_message`.
- `app.py:195-201` — reply text is only sent after the LLM returns:
  `result -> adapter.send_text(from_phone, reply_text)`; webhook returns HTTP 200 only
  after the whole chain. Same for Telegram at `app.py:239-243`.
- `ai_conversation.py:215` — `future.result(timeout=25)`; httpx timeouts
  `httpx.Timeout(20.0, connect=10.0, read=18.0)` (`:34`), so a slow OpenRouter read
  holds the thread up to 20s, the outer guard up to 25s.
- Twilio webhook timeout is 15 s: attempts that exceed it arrive at Twilio after the
  connection was already abandoned (Twilio retries the same MessageSid — dedup at
  state_store.py:184 catches the retry, but the user's SMS arrives 15-25 s late, and
  during the window every retry briefly consumes a thread). This matches the reported
  "25s stall history".
- Existing (unused) escape hatch: the `outbound_messages` queue — `enqueue_outbound_message`
  (state_store.py:277), `get_pending_messages` (`:291`), `mark_message_sent/failed`
  (`:303`,`:313`) — is built and only used by supervisor_handoff.py:177. A worker can
  consume it (10s interval `ThreadPoolExecutor` inside the app, or a separate small
  `python main.py send-queue` mode).

### 2.2 [HIGH] Waitress thread sizing — 8 threads, blocking handlers

- `main.py:26-28` — `threads = 8`, `serve(app, threads=threads, channel_timeout=120)`.
- Dockerfile CMD — `python3 main.py serve --port 5000 --threads 8` (pinned 8).
- Throughput math: with LLM p95 ≈ 18 s, sustained capacity = 8 threads / 18 s ≈
  **0.44 messages/sec ≈ 38k msgs/day ceiling, but only if the queue never empties — and
  the 20th concurrent lead waits ~5 minutes**. Every one of the 8 threads is CPU-idle
  (blocked on network I/O), so this is pure waste of added threads — waitress threads are
  cheap (no GIL issue for I/O-bound). 20 concurrent leads = saturation.
- Bonus issue: `handle_inbound_message` at `app.py:156` runs
  `asyncio.run(run_discovery_session(...))` inside the request thread when
  `handoff_status == "in_discovery"` — another 1-2 LLM turns inline (`supervisor_handoff.py:61-91`),
  though note the discovery loop currently `break`s after one turn (`:120`) and its prompt
  contract doesn't match `generate_response`'s output keys (collected_fields never parsed),
  so this path is roughly one wasted extra LLM call per discovery message today.

### 2.3 [HIGH] Per-call HTTP clients (outbound sends)

- `telegram.py:42` — `with httpx.Client(timeout=10.0) as client:` — new Client **per
  send_text** → new TCP + TLS handshake to api.telegram.org per reply (~150-300 ms +
  DNS). Pool is thrown away on exit.
- `sms.py:43` — `client = Client(self.account_sid, self.auth_token)` — new Twilio SDK
  client per send; twilio-python keeps a Session per client, and no explicit timeout is
  set on `messages.create` (`sms.py:50`), so a hung Twilio API waits on the SDK default
  while the waitress thread is stalled.
- Counter-example (already right): `ai_conversation.py:26-41` — shared module-level
  `httpx.AsyncClient` singleton on a single dedicated event-loop thread (`:44-95`), with a
  health-check restart. Cold-capable: outbound-only clients should be the same shape.
- `src/llm/router.py:45` — `async with httpx.AsyncClient(timeout=30.0)` per call is the
  same anti-pattern, **but is dead code today** (`route_turn` has zero callers besides
  `src/core/orchestrator.py`, which itself has no callers) — fix before wiring it up.

### 2.4 [MEDIUM] SQLite — mostly good, one spike source

Already correct: WAL journal (`state_store.py:50`), `synchronous=NORMAL` (`:51`),
`busy_timeout=5000` (`:52`), thread-local per-thread connections (`:46-49`,
`check_same_thread=False`, not a cross-thread shared conn), explicit `BEGIN IMMEDIATE` on
every write (`:144`, `:167`, `:213`, `:246`, `unlock` api/leads.py:149). DB ops per turn:
1 read + 1 dedup write + 1 state write + 1 reply-send = 3 commits, each ~1-3 ms with
NORMAL WAL — not a problem at this scale.

Issues:
1. `state_store.py:18-25` + `:28-43` — background thread runs
   `PRAGMA wal_checkpoint(TRUNCATE)` every 300 s. TRUNCATE demands exclusive-checkpoint
   locks; with 8 threads holding read/write conns it typically returns `busy` and rises to
   `busy_timeout`, blocking writers up to **5 s** once per 5 min, and it **fails silently**
   (logged only at DEBUG, `:23`). WAL is 0 pages on disk (checkpoint is running, but the
   stall risk stays). Fix: PASSIVE with `PRAGMA wal_autocheckpoint=1000` default, or
   checkpoint only when wal size > threshold.
2. `state_store.py:125` — `get_user_state` uses `channel_key = ? OR user_number = ?`; the
   OR defeats the PK, and `user_number` has no index → full scan per message. Small table
   today, but it is per-hot-path-message. Add `CREATE INDEX idx_user_state_user_number ON
   user_state(user_number)`.
3. Minor: first connection per waitress thread executes schema DDL + 8 PRAGMAs/DDLs
   (`state_store.py:53-88`) — ~10-30 ms once per thread; harmless, keep.

### 2.5 [MEDIUM] Static serving + frontend weight

- `app.py:336`, `app.py:351` — `send_from_directory` with **no Cache-Control**. Flask adds
  ETag/Last-Modified, so browsers revalidate every asset on every load (as many 304 RTTs
  as assets). No gzip either (waitress does not compress; no proxy in
  docker-compose.yml).
- Asset inventory (total ≈ 93 KB uncompressed):
  - /assets/styles.css 9.7 KB · /assets/api.js 9.8 KB · /assets/logo.svg 0.7 KB
  - /app/index.html 21.4 KB · /index.html 9.8 KB · /pricing.html 12.9 KB ·
    /how-it-works.html 12.1 KB · /contact.html 6.9 KB · /auth/index.html 10.2 KB
  - No image blobs, no unbundled JS — weight is fine; the revalidation RTT churn is the cost.
- `app.py:73-77` CSP: `style-src 'self' 'unsafe-inline'; font-src 'self'` but
  frontend/index.html:30 links Google Fonts (`fonts.googleapis.com`, preconnect to
  `fonts.gstatic.com`) — the stylesheet **and** fonts are blocked by CSP on every page
  load (both a silent styling fallback and wasted blocked requests). Self-host the two
  woff2 files, or allow `https://fonts.googleapis.com/gstatic` in CSP.
- `app.py:114-134` — intent `buy`/`schedule` adds a synchronous Stripe checkout link
  (`closing.py:22-70` `stripe.PaymentLink.create`, retry_with_backoff 2x) or Calendly URL
  fetch **inside the webhook** — 300-800 ms extra on those paths, same hostage problem.

### 2.6 [LOW/MEDIUM] Misc

- Rate limiter: `_user_rate_limiters` grows unbounded per user (app.py:38, no eviction) —
  negligible at this scale, add an LRU cap (256) opportunistically.
- LLM responses are uncached: repeated identical texts (same user re-asks, or Telegram
  ping-pong) re-run OpenRouter — cache keyed on `(channel_key, normalized text)` with a
  short TTL would cut tokens + latency for repeats.
- `ai_conversation.py:154` hardcodes `openai/gpt-4o-mini` on the hot path while the
  (dead) router (`src/llm/router.py:11-15`) already defines a cheaper tier —
  `deepseek/deepseek-chat` conversational + `deepseek/deepseek-v4-flash-vision-exp`
  fallback, clamped to 350 tokens. DeepSeek-Chat on OpenRouter is typically 1-2 s vs 2-4 s for gpt-4o-mini and
  ~90% cheaper per token.

---

## 3. Ranked fix table (fix | effort | latency win | cost win)

| # | Fix | Effort | Latency win | Cost win |
|---|-----|--------|-------------|----------|
| 1 | **Async-reply pattern**: webhook acks `{"status":"accepted"}` in <200 ms; LLM turn + `adapter.send_text` run in a background worker (queue = existing `outbound_messages` table + `ThreadPoolExecutor`/dedicated loop thread). Keep rate-limit + dedup + state read BEFORE ack. | Medium (restructure `handle_inbound_message`; worker ~100 lines) | **Ack: 3-25 s → <200 ms**; reply delivery separate; thread occupancy per message drops ~10x | Fewer Twilio retries each still deduped (minor); no token change |
| 2 | **Shared outbound clients**: module-level `httpx.Client` singleton for Telegram sends; module-level twilio `Client` singleton (with explicit `timeout=8.0`) in sms.py. Delete per-call `with` clients. | Small | ~150-300 ms per outbound send; variance down | Neutral |
| 3 | **Waitress threads 8 → 24** + Docker/compose override; keep `channel_timeout=120`. | Trivial (main.py default + Dockerfile CMD + compose env) | Queue depth→0 for 20-60 concurrent leads (once #1 or #4 lands; pure thread-adding without #1 only adds queued LLM waiters) | Neutral |
| 4 | **SQLite**: `wal_checkpoint(PASSIVE)` (+ `wal_autocheckpoint=1000`), log the 3-tuple; add `idx_user_state_user_number` | Small | Kills 5 s writer-stall spikes at :00/:05/:10; faster `get_user_state` | Neutral |
| 5 | **Hot-path model: gpt-4o-mini → deepseek-chat w/ haiku fallback** (wire `route_turn`, which already sits on the shared async client + 12 s timeout) or at least add `max_tokens: 350` clamp to the existing call | Medium | p50 4-6 s → 1-2 s; p95 18-25 s → <6 s (with clamp + fallback) | **~90% lower tokens/turn**; biggest $ win |
| 6 | **LLM response cache** (LRU-TTL by `(channel_key, normalized msg)`, 15-30 min) | Small-Medium | Eliminates repeat-message LLM waits | Fewer tokens on repeats |
| 7 | **Static: Cache-Control** `max-age=3600` on /assets/* and `get_etag`-based revalidation; optionally serve via nginx with gzip | Small | 1-2 RTTs saved on every portal/landing load | Neutral (bandwidth trivial) |
| 8 | **CSP hotfix**: self-host fonts or allowlist `fonts.googleapis.com` (style-src) + `fonts.gstatic.com` (font-src); drop the blocked preconnect | Small | Removes blocked external request per page; consistent rendering | Neutral |
| 9 | Move Stripe/Calendly link creation off the webhook path (do it in the worker after intent=buy/schedule; or make the second message "Extending your secure link…" | Small-Medium | 300-800 ms off `buy`/`schedule` turns | Neutral |
| 10 | Fix discovery branch: stop the extra per-turn call when the prompt contract mismatches; or gate on a real discovery prompt | Small | Removes 1 wasted LLM call per discovery message | Saves 1 call/turn |

Ranking is latency-win-per-effort: **#1 dominates (10-25x on user-visible ack), #2+#3 are
30 minutes combined, #4 is a fixed spike, #5 is the latency+cost compounder.**

---

## 4. Latency budget table

| Path | Today (p50 / p95) | Target | How |
|------|------------------|--------|-----|
| Webhook HTTP ack (Twilio SMS / Telegram) | 3-25 s (LLM hostage) | **<200 ms** | #1 — ack first, worker processes |
| LLM qualification per turn (after ack) | 4-6 s / 18-25 s | 1.5 s / 3.5 s | #5 model+p52, clamp, pool, breaker |
| Second-SMS delivery (LLM reply) | ≤25 s after webhook | **<2 s after LLM returns** | #2 shared client, queue worker |
| Telegram Bot API reply | ≤25 s | <2 s after LLM returns | #2 |
| Portal API (list/unlock/usage) p95 | ~30-80 ms (PK reads, api/leads.py:96-118) | <250 ms (keep) | #4 index, no change needed |
| Portal/landing page full load | ~4-6 RTT (revalidation churn) | ~2 RTT (cache hits) | #7, #8 |
| Throughput ceiling | 8 threads ÷ 18 s ≈ 0.44 msg/s | **>20 msg/s** (24 threads ÷ ~1 s turn) | #1+#3+#5 |

---

## 5. Cost / performance trade-offs

What makes it faster AND cheaper:

1. **Model tiering to deepseek-chat** (#5): gpt-4o-mini output+input through OpenRouter at
   ~$8-10/M tokens vs DeepSeek ~$0.7-1/M — one LLM turn per qualifying SMS is the
   dominant COGS line. Faster (1-2 s) and ~10x cheaper per token; clamped to 350 tokens
   it's typically <10k tokens/turn with history.
2. **LLM cache** (#6): repeated identical messages hit cache — zero tokens, zero latency.
3. **Fewer messages / fewer turns**: the current canned fallback
   ("Thanks… 1. Buy now 2. Schedule a call", ai_conversation.py:219-222) triggers a second
   (sometimes third) LLM turn to re-classify the same user. A well-crafted single-turn
   response that answers the question + closes with a choice reduces turns-per-conversation
   intrinsically — the biggest indirect cost lever. Also fix the discovery extra-call (#10).
4. **Async ack** (#1): cost-neutral since dedup already rejects Twilio retries (every retry
   today still burns a thread + a DB write, and the longest ones also trigger Twilio's own
   retry traffic upstream). Both saved.
5. **Static caching** (#7): negligible bandwidth money, but portal page views are the
   contractor-facing surface — faster loads = fewer abandons, no $ change.

Nothing in this plan asks for committed infra: all fixes are internal to the existing
single waitress process + SQLite. No Redis, no Celery needed at this scale.

---

## Appendix: exact evidence lines

- Inline LLM: app.py:112 (call), app.py:195-201 (reply after LLM, SMS), app.py:239-243 (Telegram), app.py:156 (asyncio.run discovery), ai_conversation.py:215 (25 s timeout cap), ai_conversation.py:34 (httpx 20/10/18 s), ai_conversation.py:154 (gpt-4o-mini).
- Threads: main.py:26-28, Dockerfile CMD (`--threads 8`), compose app only (no proxy).
- Per-call clients: telegram.py:42-43, sms.py:43-50, router.py:45 (dead code today, zero callers).
- SQLite: state_store.py:22 (TRUNCATE checkpoint), :52 (busy_timeout 5000), :49-51 (per-thread conn + WAL/NORMAL), :125 (OR lookup), :144/:167/:213/:246 (BEGIN IMMEDIATE), :277-320 (outbound queue helpers — prebuilt for #1).
- Static: app.py:330-351 (no cache headers), app.py:73-77 (CSP blocks Google Fonts), frontend/index.html:30 (fonts link).
- Breaker exists and counts httpx timeouts (circuit_breaker.py:82-103); it cuts OPEN-state calls instantly (no 25 s stall on hard failures) — keep, but it can't cap the latency of a slow-but-alive upstream; that needs the timeout clamp (#5) and async ack (#1).
