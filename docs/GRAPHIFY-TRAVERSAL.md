# Graph traversal — read this before grepping

A code knowledge graph of this repo lives at `graphify-out/graph.json`.

    Built from commit  : cd4918f2   (code-only build)
    HEAD at time of writing: 43c1ca73
    1,447 nodes · 3,143 edges · 68 communities · 97% EXTRACTED / 3% INFERRED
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

| # | node | edges |
|---|---|---|
| 1 | `_get_conn()` | 155 |
| 2 | `state_store.py` | 90 |
| 3 | `app.py` | 74 |
| 4 | `logging` | 43 |
| 5 | `typing` | 43 |
| 6 | `test_security_remediation.py` | 42 |
| 7 | `pytest` | 39 |
| 8 | `test_sequences_and_speed.py` | 38 |
| 9 | `ai_conversation.py` | 36 |
| 10 | `os` | 36 |
| 11 | `lead_enrichment.py` | 36 |
| 12 | `test_perf_db_remediation.py` | 33 |
| 13 | `test_perf_fixes.py` | 33 |
| 14 | `create_session_token()` | 31 |
| 15 | `json` | 31 |
| 16 | `auth.py` | 30 |
| 17 | `leads.py` | 30 |
| 18 | `sessions.py` | 28 |
| 19 | `time` | 28 |
| 20 | `get_user_state()` | 27 |

## Communities — the real module structure

90 communities. The largest, by node count. Names are derived from the file the
majority of a community's members live in, so they point at where to open the file.

| nodes | community |
|---|---|
| 76 | `roofing-lead-bot/pricing.py  (+10 files)` |
| 74 | `roofing-lead-bot/api/leads.py  (+7 files)` |
| 71 | `roofing-lead-bot/src/channels/sms.py  (+12 files)` |
| 54 | `roofing-lead-bot/tests/test_ai_conversation.py  (+4 files)` |
| 52 | `roofing-lead-bot/tests/test_pipeline_stages.py  (+8 files)` |
| 50 | `roofing-lead-bot/ai_conversation.py` |
| 50 | `roofing-lead-bot/tests/test_security_remediation.py` |
| 47 | `roofing-lead-bot/verticals/base.py  (+5 files)` |
| 47 | `roofing-lead-bot/state_store.py` |
| 44 | `roofing-lead-bot/tests/test_perf_fixes.py` |
| 43 | `roofing-lead-bot/tests/test_perf_db_remediation.py` |
| 41 | `roofing-lead-bot/tests/test_latency_remediation.py  (+4 files)` |
| 39 | `roofing-lead-bot/tests/test_overture_source.py  (+2 files)` |
| 34 | `roofing-lead-bot/app.py  (+4 files)` |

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
