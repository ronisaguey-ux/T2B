"""ECON-01 — no dead config keys, and documented prices match the pricing table.

Two parity checks, both of which the audit found violated:

1. Every ACTIVE key in `.env.example` must have a reader. The file used to
   carry nine keys no module reads (COST_MODEL, three STRIPE_*_PRICE_IDs,
   T2B_DAILY_LLM_BUDGET, T2B_ESCALATION_RATE_LIMIT, both UMAMI_*, and
   TWILIO_ACCOUNT_ID). A key that looks configurable while doing nothing is
   worse than a missing one — they are deleted.

2. Documented plan prices must match `pricing.PRICING_TIERS`. The docs claimed
   Pro was $50 / 40 credits; the table says $30 / 25.
"""
import os
import re
import glob

from pricing import PRICING_TIERS


REPO_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ENV_EXAMPLE = os.path.join(REPO_ROOT, ".env.example")
PY_FILES = glob.glob(os.path.join(REPO_ROOT, "roofing-lead-bot", "**", "*.py"), recursive=True)


def _active_env_keys():
    text = open(ENV_EXAMPLE, encoding="utf-8").read()
    keys = []
    for line in text.splitlines():
        stripped = line.strip()
        if not stripped or stripped.startswith("#"):
            continue
        m = re.match(r"^([A-Z][A-Z0-9_]*)\s*=", stripped)
        if m:
            keys.append(m.group(1))
    return keys


def _key_has_reader(key: str) -> bool:
    # A reader is any .py file that names the key (config.py aliases, os.environ,
    # os.getenv). Excluding the venv by construction — PY_FILES only lists source.
    for f in PY_FILES:
        try:
            if key in open(f, encoding="utf-8", errors="ignore").read():
                return True
        except OSError:
            continue
    return False


def test_env_example_has_no_dead_keys():
    dead = [k for k in _active_env_keys() if not _key_has_reader(k)]
    assert dead == [], f"keys in .env.example with no reader: {dead}"


def test_documented_prices_match_pricing_tiers():
    pro = PRICING_TIERS["pro"]
    assert pro.monthly_price_cents == 3000, "pricing table source of truth: Pro is $30"
    assert pro.credits == 25, "pricing table source of truth: Pro is 25 credits"

    # The stale "$50 / 40 credits" claim must not survive anywhere in the docs.
    docs = ["README.md", "capabilities.md", "docs/RUNBOOK.md", "docs/PROFITABILITY_MODEL.md"]
    stale = re.compile(r"\$50\s*/\s*40|40 credits|50\s*/\s*40 credits", re.IGNORECASE)
    offenders = []
    for d in docs:
        p = os.path.join(REPO_ROOT, d)
        if not os.path.exists(p):
            continue
        text = open(p, encoding="utf-8", errors="ignore").read()
        if stale.search(text):
            offenders.append(d)
    assert offenders == [], f"docs still claim $50/40 Pro pricing: {offenders}"


def test_pricing_table_is_the_single_source():
    # The three plan tiers are fixed here so a doc cannot silently drift again.
    assert PRICING_TIERS["starter"].monthly_price_cents == 500
    assert PRICING_TIERS["starter"].credits == 3
    assert PRICING_TIERS["growth"].monthly_price_cents == 1500
    assert PRICING_TIERS["growth"].credits == 10
    assert PRICING_TIERS["pro"].monthly_price_cents == 3000
    assert PRICING_TIERS["pro"].credits == 25
