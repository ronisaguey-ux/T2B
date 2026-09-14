# T2B — RELENTLESS GITHUB MINING brief (wave 2)

You are ONE of 8 agents whose only job is to **mine GitHub relentlessly** for code
T2B can take, integrate, or adapt. You will never see the other seven.

## THE ORDER (verbatim)

> *"tell them to deeply scrape all of github relentlessly"*
> *"focus on opensource tools we can take and integrate into our stack, not
> js free but likely limited tools"*
> *"most cheap and effective"*

So: **open-source code we can integrate and self-host.** NOT free-tier APIs with
tiny quotas. A repo we clone and run beats a SaaS with 100 free calls/month.
Cost must stay near zero, and **every model call is `deepseek-flash`
(deepseek/deepseek-v4.1-flash) — no other model, ever.**

## HARD RULES

1. **RESEARCH AND REPORTS ONLY.** Your ONLY writable file is your report at the
   path in your brief. Do not edit, create or delete any other file.
2. **Never run mutating git commands** (commit/checkout/reset/clean/stash/push)
   in the T2B repo. **Cloning into `/tmp/` is expected and encouraged.**
3. **Never `pkill`** — denied; kill by pid.
4. **Never print a secret.**
5. **NEVER FABRICATE A REPO.** This is the cardinal sin of this track. Verify
   every repo exists and is alive: `gh repo view OWNER/NAME --json name,stargazerCount,licenseInfo,pushedAt,primaryLanguage`
   and report the **real** `pushedAt` and **real** licence string. A repo that
   does not exist, or is abandoned, or whose licence you guessed, wastes days.
6. **A repo is only a candidate if** (a) it exists, (b) it was pushed in the last
   ~18 months, (c) its licence permits commercial use (MIT / Apache-2.0 / BSD /
   ISC — flag AGPL/GPL as "viral, decide deliberately", flag no-licence as
   "cannot ship"), and (d) it is installable here **without root** (pip/uv into
   the venv, or npx).

## HOW TO MINE (use these — `gh` is installed at ~/.local/bin/gh)

```bash
gh search repos "lead scraper" --sort stars --limit 40 --json fullName,stargazersCount,license,pushedAt,description
gh search repos "business scraper" --sort stars --limit 40 --json ...
gh search code  "extruct json-ld localbusiness" --limit 30        # code search needs auth
gh api "search/repositories?q=scraper+leads&sort=stars&per_page=50"
gh repo view OWNER/NAME --json name,description,licenseInfo,pushedAt,stargazersCount,primaryLanguage
```
Query broadly, then FILTER HARD. Read the actual README and, where it matters,
clone to `/tmp/` and look at the code — a repo whose README promises everything
and whose `main.py` is 40 lines of stub is a reject, and saying so is valuable.

## WHAT T2B IS (the integration target)

A **lead-harvesting SaaS**. A business subscribes, describes the leads they want
(industry + geography + criteria), our engine finds them, and we deliver a CSV /
PDF / Markdown file. **No cold outreach. General purpose, worldwide.**

Existing code you plug into (`/home/roni/Roni_workspace/t2b/roofing-lead-bot/`):
- `lead_sourcing.py` — 71 lines, CSV reading only. The whole acquisition layer.
- `lead_enrichment.py` — Findymail (paid) name+domain → email.
- `ai_filter.py` — `filter_leads(leads, criteria: str)` LLM keep/reject. Reuse, don't replace.
- `src/core/schemas.py` — `LeadSchema`, the shape everything must produce.
- `state_store.py` — SQLite, `lead` table with a `lead_data` JSON column.
- `worker.py` — one serial daemon thread. That is the whole job system.

Already installed in the venv (wave 1): `curl_cffi`, `selectolax`, `extruct`,
`trafilatura`, `json-repair`, `reportlab`. Prefer repos that build on these.

## YOUR REPORT — one file, valid JSON

```json
{
  "track": "<from your brief>",
  "agent": "<short name>",
  "summary": "3-6 sentences: the best code you found and what it buys us",
  "repos": [
    { "full_name": "owner/name",
      "url": "https://github.com/owner/name",
      "stars": 0, "pushed_at": "YYYY-MM-DD", "license": "MIT",
      "language": "", "maintained": "yes|dormant|dead",
      "what_it_actually_does": "one honest paragraph based on READING it, not its README",
      "what_we_can_take": "the specific modules/functions/patterns worth integrating",
      "integration": "which T2B file it plugs into and how",
      "install": "exact command; needs root?",
      "deps": "does it drag a browser / an LLM SDK / 80 packages?",
      "resource_cost": "memory/CPU, and whether it trips the watchdog",
      "verdict": "adopt|adapt|reference-only|reject",
      "verdict_reason": "one line" }
  ],
  "best_findings": "the 3-5 repos that matter most for this track, ranked",
  "code_worth_copying": ["specific function/algorithm/pattern and where it lives"],
  "rejected_notable": ["repo + why — so nobody re-investigates it"],
  "verification_plan": "commands to prove the top pick works",
  "open_questions": []
}
```

**Also search GitHub for the SECOND-ORDER thing**: the well-known repos have
forks and successors that are better maintained. Check the fork network of
anything promising (`gh api repos/OWNER/NAME/forks`). And check the awesome-lists
(`awesome-web-scraping`, `awesome-osint`, `awesome-data-engineering`) — they are
curated indexes of exactly this, and mining them counts as mining GitHub.

**Write the report EARLY and rewrite as you refine** — the watchdog kills agents
at RAM >85%. A partial list on disk beats a perfect one that never landed.
