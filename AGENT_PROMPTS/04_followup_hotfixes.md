# Follow-up Hotfix — Claude verification of 0bd51ef (Sep 1, 2026)

**Context:** 0bd51ef (fix/audit-2026-09, "complete 8-batch remediation") was verified standalone: 24/24 pytest pass, 6/6 owner verify scripts pass, whapi/whatsapp/fastapi/eval/secret sweeps clean, app.py boots with all /api blueprints registered, frontend + docs present. **4 defects remain before promote.** Work on fix/audit-2026-09. DO NOT push anywhere (main stays untouched). AGENT_PROMPTS is read-only. Branch name in your report was wrong — the work is on fix/audit-2026-09, that is fine.

## FIX-1 (HIGH) — requirements.txt missing the new dependencies

`roofing-lead-bot/requirements.txt` still lists only the 9 legacy deps. Tests pass here only because this machine's global Python already has the packages; a fresh `pip install -r` (and the new Dockerfile's builder stage) will crash at import.

Add to `roofing-lead-bot/requirements.txt`:
```
twilio>=9,<10
python-telegram-bot>=21,<22
pydantic-settings>=2,<3
argon2-cffi>=23,<24
itsdangerous>=2,<3
```
(+ `redis>=5,<6` only if FIX-4 keeps Redis.)

**Gate:** `python3 -m venv /tmp/t2bvenv && /tmp/t2bvenv/bin/pip install -q -r roofing-lead-bot/requirements.txt && cd roofing-lead-bot && /tmp/t2bvenv/bin/python -c "import app; from src.channels import TelegramAdapter, SmsAdapter; from security.passwords import hash_password; from security.csrf import *; print('FRESH_INSTALL_PASS')"` → FRESH_INSTALL_PASS (a venv, not the global env).

## FIX-2 (HIGH) — src/core/orchestrator.py is orphaned and broken

Imports `from src.config.api_control_center import API_CONFIG` (file deleted → ModuleNotFoundError) and uses `redis` with **no import at all** (NameError at module load). Nothing imports orchestrator, so the app boots — but the conversation engine ships dead + broken.

Choose one, with a written reason:
- **(a) Wire it:** `from config import settings` instead of API_CONFIG; add `import redis`; make Redis optional with `state_store` (sqlite) fallback so a missing Redis degrades, not crashes; connect the webhook inbound path in app.py so channel messages actually flow through it. Keep the multi-candidate + evaluator path only for buy/schedule arbitration.
- **(b) Delete it:** route continuation through `ai_conversation.py` + `state_store`, remove the file. (Recommended if supervisor_handoff is what actually runs.)

No orphan modules, no dead code, no `# ... continuation ...` stubs.

**Gate:** `python3 -c "src=open('roofing-lead-bot/src/core/orchestrator.py').read(); assert 'api_control_center' not in src; print('ORCH_IMPORT_PASS')"` AND `cd roofing-lead-bot && python3 -c "import app"` still boots (ORCH_CLEAN_PASS combined).

## FIX-3 (MED-HIGH) — config.py "fail-fast" is cosmetic

`Settings` unified correctly and hardcoded secrets removed — but `validate_production_keys()` is **never called**, **warns** instead of raising, checks only OPENROUTER + STRIPE (not twilio/telegram), and `session_secret` still ships a hardcoded default (`'t2b-secure-session-secret-key-change-in-prod'`) in source — the exact class of issue SEC-03 flagged.

Make it real:
1. `session_secret` → required field (no default).
2. Required-when-environment='production': openrouter_api_key, stripe_secret_key, stripe_webhook_secret, twilio_account_sid, twilio_auth_token, twilio_messaging_sid, telegram_bot_token, telegram_webhook_secret, session_secret, allowed_origins.
3. Validator raises `RuntimeError` listing ALL missing keys (not warning), and is invoked at `settings = Settings()` boot.
4. Add tests: prod boot with a missing key → raises with the key name in the message; full .env → boots.

**Gate:** `cd roofing-lead-bot && python3 -m pytest tests/test_config.py -q` (new test file) → passed; plus manual: boot with `ENVIRONMENT=production` and no keys → exits non-zero with `RuntimeError: missing token configuration: OPENROUTER_API_KEY, ...` (CONFIG_FAILFAST_PASS).

## FIX-4 (MED) — Redis scope creep

`docker-compose.yml` adds a Redis service and orchestrator wants Redis history — but plan said compose = app + healthcheck only, and "one state store" per owner directive (history belongs in `state_store`/sqlite, keeping 3rd-party deps minimal). Decision, written in OSS_RESEARCH.md + README + SUMMARY addendum (2 lines max):
- **Drop (recommended):** delete redis service from compose, remove `redis_url` from config + orchestrator if unused, history → state_store. `docker compose config -q` must pass with app + healthcheck only.
- **Keep:** add `redis>=5,<6` to requirements (FIX-1), document why in OSS_RESEARCH.md, healthcheck depends_on redis with condition service_healthy.

**Gate:** `docker compose config -q && echo COMPOSE_VALID`; `grep -rn 'redis' roofing-lead-bot --include=*.py` shows usage only consistent with the decision taken.

## After the fixes

1. `python3 -m pytest tests -q` → all pass (24 + new config tests).
2. All `verify/verify_*.py` → PASS.
3. Commit on fix/audit-2026-09: `fix(post-verify): requirements, orchestrator wiring/removal, real config fail-fast, redis decision` — working tree clean afterward.
4. Do NOT push. Do NOT touch main. Append ≤2 lines to SUMMARY.md if the fix list changes (no rewritten history).
5. Report: gate outputs (fresh venv, config failfast, orchestrator, compose), test count, commit hash.
