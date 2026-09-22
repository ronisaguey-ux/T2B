# Graph traversal — read this before grepping

A code knowledge graph of this repo lives at `graphify-out/graph.json`.

    Built from commit  : 03fdaff9   (verify with `git rev-parse HEAD`)
    1443 nodes · 3139 edges · 90 communities · 97% EXTRACTED / 3% INFERRED
    Token cost        : 0 (pure AST — no model was called)

It answers questions grep cannot: *who calls this*, *what breaks if I change it*,
*which files form a cluster*. Use it to aim your search, then read the files it
names.

**`graphify-out/` is gitignored and regenerable. Nothing in it is a source of
truth — the code is. If the graph disagrees with the code, the code is right and
the graph is stale.**

## Query it

```bash
cd /home/roni/Roni_workspace/t2b
G=graphify-out/graph.json

graphify query "where is the inbound SMS webhook verified" --graph $G
graphify explain "create_session_token" --graph $G    # node + all its edges
graphify path "auth_required" "User" --graph $G       # how two things connect
graphify affected "_get_conn" --graph $G              # what breaks if it changes
graphify god-nodes --top 20 --graph $G                # the core abstractions
```

The MCP server (`graphify-mcp`) exposes the same over query tools: `query_graph`,
`get_node`, `get_neighbors`, `get_community`, `god_nodes`, `graph_stats`,
`shortest_path`.

## ★ `--help` lies by omission

`graphify --help` does **not** list `query`, `explain`, `path`, `affected` or
`god-nodes`, but all five are real. Do not conclude a command is missing from the
help text.

## ★ Ambiguity: `explain` prints NOTHING for a non-unique name

`explain` fails silently when more than one node shares a name, which reads
exactly like "that symbol is not in the graph" and will send you hunting for a
typo that does not exist.

**Use the node ID instead** — it is the path plus the name, with `/` and `.`
flattened to `_`: `roofing-lead-bot/app.py` + `_evict_stale_limiters` →
`roofing_lead_bot_app_evict_stale_limiters`. To find an ID:

```bash
python3 -c "
import json
d = json.load(open('graphify-out/graph.json'))
for n in d['nodes']:
    if 'evict' in (n.get('id') or ''):
        print(n['id'], n.get('source_file'), n.get('source_location'))
"
```

Method labels carry a leading dot (`.consume()`) and still resolve on the bare
name when unique. A leading underscore may be dropped in the ID form — if
`explain` returns nothing, try the ID before concluding the node does not exist.

## God nodes — the blast radius, in order

These have the most edges, so a change to any of them is felt widest. Treat them
as the review checklist for any refactor.

| # | node | edges | why it matters |
|---|---|---|---|
| 1 | `_get_conn()` | **155** | the single DB connection accessor — every query funnels through it |
| 2 | `create_session_token()` | 31 | session issuance |
| 3 | `auth_required()` | 27 | the auth decorator on the API surface |
| 4 | `get_user_state()` | 27 | per-tenant state read |
| 5 | `run_inbound()` | 24 | the inbound-message pipeline entry |
| 6 | `save_user_state()` | 23 | per-tenant state write |
| 7 | `CircuitState` | 21 | breaker |
| 8 | `find_fuzzy_duplicate_lead()` | 21 | dedupe |
| 9 | `SubscriptionManager` | 18 | billing |
| 10 | `request_otp()` | 18 | OTP issuance |
| 11 | `TelegramAdapter` | 17 | channel |
| 12 | `get_channel()` | 17 | channel dispatch |
| 13 | `SmsAdapter` | 16 | channel |
| 14 | `VerticalConfig` | 16 | per-industry config |
| 15 | `TokenBucketRateLimiter` | 16 | rate limiting |
| 16 | `TrialManager` | 16 | trial lifecycle |
| 17 | `get_plan()` | 16 | plan lookup |
| 18 | `generate_response()` | 16 | LLM reply |
| 19 | `_append_context()` | 16 | conversation window |
| 20 | `handle_inbound_message()` | 16 | message handling |

## Communities — the real module structure

90 communities. The largest, by node count. Names are derived from the file the
majority of a community's members live in, so they point at where to open the file.

| nodes | community |
|---|---|
| 74 | `tests/test_sequences_and_speed.py` (+10 files) |
| 50 | `pricing.py` (+5 files) |
| 50 | `tests/test_security_remediation.py` |
| 48 | `tests/test_perf_db_remediation.py` |
| 47 | `ai_conversation.py` |
| 40 | `verticals/base.py` (+4 files) |
| 40 | `state_store.py` |
| 38 | `delivery.py` (+3 files) |
| 34 | `tests/test_latency_remediation.py` (+2 files) |
| 33 | `free_tier.py` (+4 files) |
| 33 | `lead_enrichment.py` (+3 files) |
| 33 | `tests/test_perf_fixes.py` |
| 30 | `src/channels/sms.py` (+3 files) |
| 30 | `api/leads.py` |

Note how many of the largest communities are **test files**. That is a finding in
itself: the suite clusters tightly around remediation work (`security_remediation`,
`perf_db_remediation`, `latency_remediation`, `perf_fixes`), which means those
areas have been treated repeatedly. Areas with no matching test community have
not.

## Rebuild it (only when the code has moved)

`extract` / `cluster-only` / `label` **write** to `graphify-out/`. Never run them
while another agent is reading the graph.

```bash
cd /home/roni/Roni_workspace/t2b
env -u DEEPSEEK_API_KEY -u ANTHROPIC_API_KEY -u OPENAI_API_KEY -u GEMINI_API_KEY \
  graphify extract . --code-only --timing
env -u DEEPSEEK_API_KEY -u ANTHROPIC_API_KEY -u OPENAI_API_KEY -u GEMINI_API_KEY \
  graphify cluster-only . --no-viz --no-label
python3 scripts/graphify_label.py .     # MANDATORY third step
```

**Strip the LLM keys, always.** Without `-u`, graphify auto-detects a backend and
will route a paid key into a housekeeping pass.

**The third step is not optional.** `--no-label` resets every community to
"Community N" and the navigation index becomes a wall of numbers.
`scripts/graphify_label.py` names each community after the file its members live
in — a fact about the code, stable across rebuilds, and it computes at zero token
cost (no usable local LLM backend exists here, and the only local server is a
base model with no chat template).

Do **not** run `graphify install`, `uninstall`, or any `--mcp` mode: they write
agent and MCP configuration files. The CLI and the MCP server are already
installed.

`graphify update` with no path runs in the **current directory** — always pass
the path.
