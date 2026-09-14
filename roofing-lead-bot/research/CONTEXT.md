# T2B (roofing-lead-bot) — swarm research brief

You are ONE of 20 agents auditing two products. Ten of you are on **T2B**, ten on
**helpotron**. Ten more are on helpotron — you will never see them. Everyone
writes to their own file. Nobody edits anyone else's.

## HARD RULES

1. **RESEARCH AND REPORTS ONLY.** Your ONLY writable file is your report at the
   path in your brief. Do not edit, create or delete ANY other file in the repo.
   Other agents are in here at the same time; an edit outside your report will
   collide and be discarded.
2. **Never run git commands that mutate** — no commit, checkout, reset, clean,
   stash, push. Read-only `git log`/`git show`/`git diff` is fine and encouraged.
3. **Never `pkill`** — it is denied on this box and a pattern match can kill your
   own shell. Kill by pid only.
4. **Never print, copy or echo secrets.** `.env`, API keys, tokens, passwords.
   Read config programmatically; keep values on disk.
5. **Never fabricate.** No invented file paths, line numbers, function names or
   measurements. If you cannot verify something, mark `"confidence": "low"` and
   say what you could not check. A gap is visible; an invention is not.
6. **Every finding carries a number and a `path/file.ext:LINE`.** "The pricing
   is unclear" is worthless. "`closing.py:212` returns a bare float with no
   currency or unit; the UI renders it at `web/…:88` with no symbol, so the
   number on screen could be dollars or cents" is a finding.
7. **Every fix names file, lines, the exact change, and how to VERIFY it.**
   A fix nobody can verify is not a fix.

## THE PRODUCT

`/home/roni/Roni_workspace/t2b/roofing-lead-bot`

A lead-generation bot for a roofing business. It sources leads, enriches them,
filters for quality, runs AI conversation with them, and drives toward closing.
Python backend, 32 test files, ~117 tracked files.

**Read the README and the top of `main.py`/`app.py` first** to learn what it
actually claims to do — then check whether the code does it.

### Layout (verify, do not trust this list)
| area | files |
|---|---|
| entry | `app.py`, `main.py`, `config.py`, `channels.py` |
| lead pipeline | `lead_sourcing.py`, `lead_enrichment.py`, `ai_filter.py`, `closing.py` |
| AI | `ai_conversation.py`, `ai_filter.py`, plus the LLM client |
| API | `api/` (auth, billing, consent, contact, leads, metrics, plans, settings, subscription, usage) |
| reliability | `circuit_breaker.py`, `error_handler.py`, `backup_db.py` |
| support | `dns/resolver.py`, `email_validator/`, `json_repair/` |
| tests | `tests/` — 32 files; `tests/evals`, `tests/perf` |

### Environment
- Python venv at `.venv` in the repo root. **Run tests from the repo root.**
  There is **no `.env`** here, so anything needing live credentials will fail —
  say so rather than inventing a result.
- Test command (verify it first): `.venv/bin/python -m pytest tests/ -q`
- `ENVIRONMENT=development` may be required for some paths — check `config.py`.
- Do NOT print `.env` contents even if one appears.

### Known context from the owner's notes
- T2B is pinned to **`deepseek-flash` (V4.1 Flash) ONLY** — never Claude/Opus
  unless the owner explicitly says so. Flag any model id that is not
  `deepseek-flash`, and flag the retired aliases (`deepseek-v4-flash`,
  `deepseek-v4-flash-vision-exp`).
- A prior audit pass (`f285b1d`) touched "UI, economics, pipeline, security,
  verification". Read that commit's message; do not re-report what it fixed.
- Known pre-existing test reds exist. **Run the suite before you judge**, and
  report failures as measured facts, not as your opinion.

## YOUR REPORT

Exactly one file, valid JSON, at the path in your brief:

```json
{
  "track": "<your track id>",
  "agent": "<short name>",
  "summary": "3-6 sentences: what is actually wrong, the root cause, the headline fix",
  "severity": "blocker|major|minor",
  "findings": [
    { "id": "T<track>-F1", "title": "short",
      "symptom": "what a user/operator sees",
      "root_cause": "the mechanism, with file:line",
      "evidence": ["closing.py:212 — returns a bare float", "measured: pytest tests/test_x.py -> 3 failed"],
      "confidence": "high|medium|low",
      "impact": "what it costs — money, trust, time" }
  ],
  "fixes": [
    { "id": "T<track>-X1", "finding": "T<track>-F1",
      "file": "path/file.py", "lines": "212-230",
      "change": "EXACT edit — names of functions/vars, before -> after, enough that another engineer applies it without re-deriving anything",
      "risk": "what could break",
      "verify": "the exact command and the number that must change" }
  ],
  "verification_plan": "how a reviewer independently confirms the whole track",
  "external_research": [
    { "what": "lib/repo/doc/service", "url": "", "why": "what it gives us here", "license": "", "verdict": "adopt|adapt|reject+because" }
  ],
  "open_questions": ["what you could not determine, and what would settle it"]
}
```

Order fixes by impact. **Be specific enough to apply mechanically** — the master
plan is built from your JSON and another engineer implements it without asking
you anything.
