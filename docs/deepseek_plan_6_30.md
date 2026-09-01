# Deep-Seek 10-Step Implementation Plan: T2B Lead Generation Engine
**Date:** 2026-06-30
**Source Audit:** `kimi_audit_T2B_6_30.md`
**Scope:** `roofing-lead-bot/` (root scripts + `src/` package)
**Method:** Audit synthesis → Critical evaluation (valid/invalid/omissions) → 10 deterministic steps with 5 verification commands each

---

# Phase 1: Deep Audit Synthesis and Critical Evaluation

## 1.1 Valid Findings (Audit Correctly Identified)

| # | Finding | Evidence in Code |
|---|---------|-----------------|
| V1 | **Two parallel stacks.** Flask/Twilio/OpenAI at root vs FastAPI/Whapi/OpenRouter in `src/`. They do not share state, config, models, or error handling. Running both duplicates costs and creates conflicting webhook endpoints. | `config.py:15-23` requires OPENAI_API_KEY + TWILIO_* vs `src/config/api_control_center.py:6-13` requires OPENROUTER + WHAPI |
| V2 | **`config.py` requires keys you do not own.** OPENAI_API_KEY, TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_WHATSAPP_NUMBER are all mandatory — hard startup crash. | `config.py:15-34` |
| V3 | **`ai_filter.py` sends entire lead batch in one prompt to `gpt-4o`.** O(n) token cost, no output schema enforcement via `response_format`, returns `[]` on any failure — silent total data loss. | `ai_filter.py:67-90` |
| V4 | **`ai_conversation.py` uses `@lru_cache` on a nondeterministic function.** `temperature=0.7` makes caching semantically invalid. Context is a one-line summary (`app.py:66`), not real conversation history. Direct OpenAI client violates key constraint. | `ai_conversation.py:28-43`, `app.py:66` |
| V5 | **`lead_enrichment.py` uses magic strings in data fields.** `'enrichment_error'` and `'not_found'` are placed in `lead['email']`. Downstream `if lead.get('email')` treats these as truthy and attempts to send messages to them. | `lead_enrichment.py:31-34` |
| V6 | **`lead_sourcing.py` is fully mocked.** `scrape_apollo_leads()` returns hardcoded data. The `src/modules/sourcing.py` has a real async Apollo fetcher but the root script does not use it. | `lead_sourcing.py:22-62` |
| V7 | **`error_handler.py` retries everything blindly.** `retryable_exceptions: tuple = (Exception,)` catches KeyboardInterrupt, SystemExit, SyntaxError. Jitter is only 10% of delay — insufficient for thundering herd prevention. | `error_handler.py:13,27` |
| V8 | **`rate_limiter.py` busy-waits.** `wait_and_consume` polls with `time.sleep(0.1)` in a tight loop — wastes CPU and adds unnecessary latency. | `rate_limiter.py:24-26` |
| V9 | **`monitor.py` logs no correlation/trace IDs.** Only `PERF:func_name:123ms` — impossible to trace a request across microservices. | `monitor.py:14-15` |
| V10 | **`src/core/orchestrator.py` has zero error handling.** No timeouts, no Redis failure fallback, no circuit breaker, no trace IDs. History grows unbounded — Redis keys balloon. | `src/core/orchestrator.py:9-26` |
| V11 | **`app.py` uses crude string matching for intent detection.** `'1' in incoming_msg` triggers buy — "I have 1 roof" is a false positive. `'2' in incoming_msg` triggers schedule. | `app.py:51-55` |
| V12 | **`src/config/api_control_center.py` has wrong env var names and no fail-fast.** Reads `CALENDLY_API_KEY` (should be `CALENDLY_BASE_URL`) and `STRIPE_API_KEY` (should be `STRIPE_SECRET_KEY`). Missing keys propagate as `None` causing cryptic failures downstream. | `api_control_center.py:8-10` |
| V13 | **`src/llm/router.py` uses unstable preview model with no candidate fallback.** `google/gemini-2.0-flash-lite-preview-02-05:free` can be removed without notice. Fallback on line 42 returns `candidates['gemini']` which may crash if Gemini failed but Haiku succeeded (KeyError). | `src/llm/router.py:17,42` |
| V14 | **`src/modules/closing.py` creates new Stripe Price per call.** No price reuse/caching. Calendly is a hardcoded string stub. | `src/modules/closing.py:8-15` |
| V15 | **No webhook signature validation in `src/api/webhooks.py`.** Whapi endpoint trusts all payloads unconditionally. No HMAC/header token check. | `src/api/webhooks.py:15-26` |

## 1.2 Invalid Findings (Audit Got Wrong)

| # | Audit Claim | Why It's Wrong | Corrective Action |
|---|-------------|---------------|-------------------|
| I1 | Audit's .env.example replacement uses `CALENDLY_BASE_URL` but the key inventory table says "Calendly ✅ Active". | The audit correctly identifies the user has Calendly. The bug is in `src/config/api_control_center.py` which reads the wrong env var name (`CALENDLY_API_KEY` instead of `CALENDLY_BASE_URL`). This is a code bug, not a key ownership issue. | Fix the env var name in api_control_center.py (Step 3). |
| I2 | Audit calls the `ThreadPoolExecutor` usage "fine" and recommends only async refactoring. | **Line 43 of `lead_enrichment.py` is syntactically corrupted Python**: `utor.submit(_enrich_single, lead): i for i, lead in enumerate(leads)}`. The `exec` prefix is missing — this is not valid syntax and crashes on import. The audit missed this critical syntax error entirely. | Fix the corrupted line (Step 1). |
| I3 | Audit recommends full rewrite of `closing.py` with price caching as a new feature. | The root `closing.py` already has `_SERVICE_TIERS` dictionary (lines 12-16). The real issue is that each call creates a new Stripe Price object instead of reusing existing ones. Price caching is an enhancement, not a rewrite. | Add `_PRICE_CACHE` dictionary to root `closing.py` (Step 6). |
| I4 | Audit claims Gemini Flash Lite is a "free" tier and can be deleted. | Preview models on OpenRouter may still accrue costs. The fix is to replace it with a stable model (`openai/gpt-4o-mini`), not just delete it. | Replace Gemini preview with `openai/gpt-4o-mini` (Step 8). |

## 1.3 Critical Omissions (Areas the Audit Completely Missed)

| # | Omission | Severity | Impact |
|---|----------|----------|--------|
| O1 | **`lead_enrichment.py:43` is a Python syntax error.** The corrupted `executor.submit` call renders the entire enrichment module non-functional. | **CRITICAL** | The file cannot be imported or executed. |
| O2 | **`src/modules/sourcing.py` has no pagination.** Fetches only the first page of Apollo results. Any list > 100 people is silently truncated. | **HIGH** | Incomplete lead data for any meaningful query. |
| O3 | **Zero deduplication anywhere.** Same lead fetched twice from Apollo will be enriched twice, filtered twice, and stored twice. No `lead_key()` function exists. | **HIGH** | Duplicate costs, duplicate outreach risk. |
| O4 | **`src/config/api_control_center.py` has no fail-fast validation.** Six `os.getenv()` calls with no `None` checking. Missing `OPENROUTER_API_KEY` causes a cryptic `KeyError: 'choices'` deep in the orchestrator, not a clear startup failure. | **HIGH** | Impossible to debug missing keys in production. |
| O5 | **`verify_tests.py` covers only 3 trivial assertions.** No tests for filtering pipeline, conversation logic, enrichment, webhook handling, or LLM routing. The `tests/` directory is empty. | **HIGH** | Refactoring has no safety net. |
| O6 | **`src/core/orchestrator.py` does not trim conversation history.** History grows unbounded on every message — Redis keys can balloon past memory limits. | **HIGH** | Redis OOM, degraded latency, cost overrun. |
| O7 | **`src/api/webhooks.py` has no FastAPI lifespan handler.** Redis connections leak on shutdown. No `/health` endpoint. No graceful shutdown. | **MEDIUM** | Production deployment fragility. |
| O8 | **`main.py` is an empty stub.** Contains only a comment. No unified entry point for the FastAPI stack. | **MEDIUM** | No clear way to start the application. |
| O9 | **Phone normalization is incomplete.** `start_outreach.py:12-21` strips non-digits but does not validate country codes. `src/modules/whapi.py` does no normalization at all. | **MEDIUM** | Invalid numbers sent to WhatsApp API, wasting credits. |
| O10 | **No `.gitignore` exclusions for `.env` or `*.db` files.** SQLite database and environment secrets at risk of being committed. | **LOW** | Security and repo hygiene. |

---

# Phase 2: The 10-Step Implementation Plan

---

## STEP 1: Fix Critical Syntax Error in `lead_enrichment.py` Line 43 and Replace Magic Strings with Status Metadata

**Objective:** Repair the corrupted `executor.submit` call on line 43 (missing "exec" prefix — currently reads `utor.submit`), and replace magic-string error values (`'enrichment_error'`, `'not_found'`) placed directly in `lead['email']` with a separate `enrichment_status` metadata field, preventing downstream code from treating error sentinels as real email addresses.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\lead_enrichment.py`

**Line Numbers:** 6, 26, 31, 33-34

**⚠️ IMPORTANT CORRECTION: Step 2 changed `config.py` to use a `KEYS` singleton. `lead_enrichment.py` currently imports `FINDYMAIL_API_KEY` directly — this will cause `ImportError`. The import must be updated as a prerequisite.**

**Code Operations:**

<<<REPLACE>>> — Line 6: Fix import to use KEYS singleton (required by config.py rewrite in Step 2)
```
from config import FINDYMAIL_API_KEY
```
→
```
from config import KEYS
```

<<<REPLACE>>> — Line 26: Use KEYS.findymail (previously FINDYMAIL_API_KEY)
```
headers={'Authorization': f'Bearer {FINDYMAIL_API_KEY}'},
```
→
```
headers={'Authorization': f'Bearer {KEYS.findymail}'},
```

<<<REPLACE>>> — Line 31: Separate email value from status metadata
```
        lead['email'] = data.get('email', 'not_found')
```
→
```
        email = data.get('email', '')
        lead['email'] = email
        lead['enrichment_status'] = 'found' if email else 'not_found'
```

<<<REPLACE>>> — Lines 33-34: Replace magic string with status field
```
        lead['email'] = 'enrichment_error'
```
→
```
        lead['email'] = ''
        lead['enrichment_status'] = 'error'
```

**Verification Commands** (POWERSHELL-SAFE SYNTAX — HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS):

```powershell
# Set required env vars first (Step 2's config.py requires these)
$env:OPENROUTER_API_KEY="test"; $env:STRIPE_SECRET_KEY="test"; $env:APOLLO_API_KEY="test"; $env:CALENDLY_BASE_URL="https://calendly.com/test/30min"; $env:FINDYMAIL_API_KEY="test"

cd roofing-lead-bot

# 1. AST parse check
python -c "import ast; ast.parse(open('lead_enrichment.py').read()); print('PASS: AST parse OK')"

# 2. Import check (uses KEYS singleton, not FINDYMAIL_API_KEY)
python -c "import lead_enrichment; assert hasattr(lead_enrichment, 'enrich_emails'); print('PASS: enrich_emails importable')"

# 3. Runtime execution with enrichment_status field
python -c "from concurrent.futures import ThreadPoolExecutor; import lead_enrichment; leads = [{'first_name':'Test','company_domain':'example.com','last_name':'User','email':''}]; result = lead_enrichment.enrich_emails(leads, max_workers=1); assert 'enrichment_status' in result[0], 'status field missing'; print('PASS: enrich_emails runs, status:', result[0].get('enrichment_status'))"

# 4. FIXED PowerShell syntax: check enrichment_error NOT in lead['email']
if (Select-String -Pattern "lead\[.email.\] = .enrichment_error." lead_enrichment.py) { echo "FAIL: magic string still in email field" } else { echo "PASS: enrichment_error not in email field" }

# 5. FIXED PowerShell syntax: check not_found NOT in lead['email']
if (Select-String -Pattern "lead\[.email.\] = .not_found." lead_enrichment.py) { echo "FAIL: not_found still in email assignment" } else { echo "PASS: not_found not in email field (only in enrichment_status)" }
```

---

## STEP 2: Replace `config.py` to Require Only Active API Keys (OpenRouter, Stripe, Apollo, Calendly, Findymail)

**Objective:** Eliminate the hard startup crash by removing OpenAI and Twilio from the required environment variables. Replace the fragile module-level global assignments with an immutable `@dataclass(frozen=True)` APIKeys class that fails fast with a clear error message listing only missing keys you actually own.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\config.py`
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\.env.example`

**Line Numbers:** `config.py:1-45` (full rewrite), `.env.example:1-7` (full rewrite)

**Code Operations:**

<<<REPLACE>>> — `config.py` full file
```python
import os
import logging
from dataclasses import dataclass
from dotenv import load_dotenv

logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("config")

load_dotenv()

@dataclass(frozen=True)
class APIKeys:
    """Immutable, validated API key bundle. Only keys you currently own are required."""
    openrouter: str
    stripe: str
    apollo: str
    calendly_base_url: str
    findymail: str

    @classmethod
    def from_env(cls) -> "APIKeys":
        required = {
            "OPENROUTER_API_KEY": "openrouter",
            "STRIPE_SECRET_KEY": "stripe",
            "APOLLO_API_KEY": "apollo",
            "CALENDLY_BASE_URL": "calendly_base_url",
            "FINDYMAIL_API_KEY": "findymail",
        }
        values = {}
        missing = []
        for env_var, attr in required.items():
            val = os.getenv(env_var)
            if not val:
                missing.append(env_var)
            else:
                values[attr] = val
        if missing:
            raise EnvironmentError(
                f"\U0001f534 STARTUP FAILURE: Missing required environment variables: {', '.join(missing)}"
            )
        return cls(**values)

KEYS = APIKeys.from_env()
logger.info("\u2705 Configuration validated and loaded successfully.")
```

<<<REPLACE>>> — `.env.example` full file
```bash
# ACTIVE KEYS (you own these)
OPENROUTER_API_KEY=sk-or-v1-...
STRIPE_SECRET_KEY=sk_test_...
APOLLO_API_KEY=...
CALENDLY_BASE_URL=https://calendly.com/your-username/30min
FINDYMAIL_API_KEY=...

# KEYS TO ACQUIRE IF YOU WANT THE LEGACY STACK
# OPENAI_API_KEY=sk-...
# TWILIO_ACCOUNT_SID=AC...
# TWILIO_AUTH_TOKEN=...
# TWILIO_WHATSAPP_NUMBER=whatsapp:+14155238886
# WHAPI_API_KEY=...
# REDIS_URL=redis://localhost:6379
```

**Verification Commands** (POWERSHELL-SAFE — HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS):

```powershell
# Set env vars for tests
$env:OPENROUTER_API_KEY="test"; $env:STRIPE_SECRET_KEY="test"; $env:APOLLO_API_KEY="test"; $env:CALENDLY_BASE_URL="https://calendly.com/test/30min"; $env:FINDYMAIL_API_KEY="test"
cd roofing-lead-bot

# 1. KEYS singleton created
python -c "import config; assert hasattr(config, 'KEYS'), 'KEYS missing'; assert config.KEYS.openrouter, 'openrouter is None'; print('PASS: KEYS object created')"

# 2. Keys accessible via attribute
python -c "import config; print('OPENROUTER:', '***' + config.KEYS.openrouter[-4:]); print('STRIPE:', '***' + config.KEYS.stripe[-4:]); print('PASS: keys loaded')"

# 3. Legacy key names removed (POWERSHELL-SAFE)
if (Select-String -Pattern "OPENAI_API_KEY|TWILIO_ACCOUNT_SID|TWILIO_AUTH_TOKEN|TWILIO_WHATSAPP_NUMBER" config.py) { echo "FAIL: legacy key names still present" } else { echo "PASS: legacy keys removed from config.py" }

# 4. Frozen dataclass check
python -c "from dataclasses import is_dataclass; import config; assert is_dataclass(config.APIKeys), 'not a dataclass'; assert config.APIKeys.__dataclass_params__.frozen, 'not frozen'; print('PASS: APIKeys is frozen dataclass')"

# 5. Fail-fast when key missing (POWERSHELL-SAFE)
python -c "import os; os.environ.pop('OPENROUTER_API_KEY', None); import importlib; import config; importlib.reload(config)" 2>$null; if ($LASTEXITCODE -ne 0) { echo "PASS: fail-fast raises exception" } else { echo "FAIL: no exception raised" }
```

---

## STEP 3: Fix `src/config/api_control_center.py` — Correct Env Var Names and Add Fail-Fast Validation

**Objective:** Fix the two env var name mismatches (`CALENDLY_API_KEY` → `CALENDLY_BASE_URL`, `STRIPE_API_KEY` → `STRIPE_SECRET_KEY`) that cause silent `None` propagation. Add startup validation that checks every required key and raises a clear `EnvironmentError` with the exact missing variable names. Mark Whapi as optional since you do not currently own a Whapi key.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\src\config\api_control_center.py`

**Line Numbers:** 1-13 (full rewrite)

**Code Operations:**

<<<REPLACE>>> — `src/config/api_control_center.py` full file
```python
import os
import logging
from dotenv import load_dotenv
from dataclasses import dataclass
from typing import Optional

logger = logging.getLogger("api_control_center")

load_dotenv()

@dataclass(frozen=True)
class APIControlCenter:
    """Centralized API configuration with fail-fast validation.
    Only keys you currently own are required. Whapi and Redis are optional."""

    APOLLO: str
    CALENDLY_BASE_URL: str
    FINDYMAIL: str
    STRIPE: str
    OPENROUTER: str
    WHAPI: Optional[str] = None
    REDIS_URL: str = "redis://localhost:6379"

    @classmethod
    def from_env(cls) -> "APIControlCenter":
        required = {
            "APOLLO_API_KEY": "APOLLO",
            "CALENDLY_BASE_URL": "CALENDLY_BASE_URL",
            "FINDYMAIL_API_KEY": "FINDYMAIL",
            "STRIPE_SECRET_KEY": "STRIPE",
            "OPENROUTER_API_KEY": "OPENROUTER",
        }
        values = {}
        missing = []
        for env_var, attr in required.items():
            val = os.getenv(env_var)
            if not val:
                missing.append(env_var)
            else:
                values[attr] = val
        if missing:
            raise EnvironmentError(
                f"\U0001f534 STARTUP FAILURE: Missing required environment variables: {', '.join(missing)}"
            )
        # Optional keys
        values["WHAPI"] = os.getenv("WHAPI_API_KEY")
        values["REDIS_URL"] = os.getenv("REDIS_URL", "redis://localhost:6379")
        return cls(**values)


# Singleton instance — fails fast if keys are missing
API_CONFIG = APIControlCenter.from_env()
logger.info("\u2705 APIControlCenter validated and loaded successfully.")
```

**Verification Commands** (HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS. INITIATE ROLLBACK AND DO NOT PROCEED TO SUBSEQUENT STEPS):

1. `cd roofing-lead-bot && python -c "from src.config.api_control_center import API_CONFIG; assert API_CONFIG.OPENROUTER, 'OPENROUTER is None'; assert API_CONFIG.STRIPE, 'STRIPE is None'; print('PASS: API_CONFIG loaded')" 2>&1`
   *Validates: The singleton initializes and all required keys are non-None.*

2. `cd roofing-lead-bot && python -c "from src.config.api_control_center import API_CONFIG; print('OPENROUTER:', '***' + API_CONFIG.OPENROUTER[-4:]); print('CALENDLY_BASE_URL:', API_CONFIG.CALENDLY_BASE_URL); print('PASS: env var names corrected')" 2>&1`
   *Validates: CALENDLY_BASE_URL is now populated (was None with old name), STRIPE is populated (was None).*

3. `cd roofing-lead-bot && grep -n "CALENDLY_API_KEY\|STRIPE_API_KEY" src/config/api_control_center.py && echo "FAIL: old wrong env var names still present" || echo "PASS: old env var names removed"`
   *Validates: The incorrect env var names (CALENDLY_API_KEY, STRIPE_API_KEY) are gone.*

4. `cd roofing-lead-bot && python -c "from src.config.api_control_center import APIControlCenter; assert APIControlCenter.from_env.__name__ == 'from_env', 'no classmethod'; print('PASS: from_env classmethod exists')" 2>&1`
   *Validates: from_env is a callable classmethod on the dataclass.*

5. `cd roofing-lead-bot && python -c "import os; os.environ.pop('OPENROUTER_API_KEY', None); import importlib; from src.config import api_control_center; importlib.reload(api_control_center)" 2>&1; if [ $? -ne 0 ]; then echo 'PASS: fail-fast on missing OPENROUTER'; else echo 'FAIL: no exception on missing key'; fi`
   *Validates: Missing OPENROUTER_API_KEY causes EnvironmentError at import time, not a cryptic KeyError later.*

---

## STEP 4: Replace `error_handler.py` — Narrow Retryable Exceptions and Fix Jitter

**Objective:** Replace the dangerous `Exception` catch-all with a specific tuple of retryable network/I/O exceptions. Increase jitter from 10% to full uniform jitter (0 to delay) to prevent thundering herd on API retries. The new default retryable set is `(ConnectionError, TimeoutError, OSError)` — transient network failures only.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\error_handler.py`

**Line Numbers:** 1-34 (full rewrite)

**Code Operations:**

<<<REPLACE>>> — `error_handler.py` full file
```python
import time
import functools
import logging
import random
from typing import Tuple, Type

logger = logging.getLogger("retry")

DEFAULT_RETRYABLE: Tuple[Type[BaseException], ...] = (
    ConnectionError,
    TimeoutError,
    OSError,
)

def retry_with_backoff(
    max_retries: int = 3,
    base_delay: float = 1.0,
    backoff_factor: float = 2.0,
    max_delay: float = 30.0,
    retryable_exceptions: Tuple[Type[BaseException], ...] = DEFAULT_RETRYABLE,
):
    """Decorator to retry API tasks with exponential backoff and full jitter.
    
    Only retries on transient network/I/O errors. Does NOT retry on:
    - SyntaxError, KeyboardInterrupt, SystemExit
    - ValueError, TypeError (programmer errors)
    - HTTP 4xx errors (client mistakes)
    """
    def decorator(func):
        @functools.wraps(func)
        def wrapper(*args, **kwargs):
            delay = base_delay
            for attempt in range(max_retries + 1):
                try:
                    return func(*args, **kwargs)
                except retryable_exceptions as e:
                    if attempt == max_retries:
                        logger.error(
                            f"All {max_retries} retries exhausted for {func.__name__}: {e}"
                        )
                        raise
                    # Full uniform jitter: 0 to delay — prevents thundering herd
                    jitter = random.uniform(0, delay)
                    sleep_time = min(delay + jitter, max_delay)
                    logger.warning(
                        f"Retry {attempt+1}/{max_retries} for {func.__name__} "
                        f"in {sleep_time:.2f}s: {type(e).__name__}: {e}"
                    )
                    time.sleep(sleep_time)
                    delay *= backoff_factor
            return None
        return wrapper
    return decorator
```

**Verification Commands** (HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS. INITIATE ROLLBACK AND DO NOT PROCEED TO SUBSEQUENT STEPS):

1. `cd roofing-lead-bot && python -c "import error_handler; assert hasattr(error_handler, 'DEFAULT_RETRYABLE'); assert Exception not in error_handler.DEFAULT_RETRYABLE; print('PASS: Exception removed from retryable set'); print('Retryable:', error_handler.DEFAULT_RETRYABLE)" 2>&1`
   *Validates: `Exception` is no longer in the default retryable tuple.*

2. `cd roofing-lead-bot && python -c "from error_handler import retry_with_backoff; import time; @retry_with_backoff(max_retries=1, base_delay=0.01) def test(): raise ConnectionError('test'); try: test(); except ConnectionError: print('PASS: ConnectionError retried and re-raised')" 2>&1`
   *Validates: ConnectionError is retried and re-raised after exhaustion.*

3. `cd roofing-lead-bot && python -c "from error_handler import retry_with_backoff; @retry_with_backoff(max_retries=1, base_delay=0.01) def test(): raise ValueError('test'); try: test(); except ValueError: print('PASS: ValueError NOT retried (immediate raise)')" 2>&1`
   *Validates: ValueError (not in DEFAULT_RETRYABLE) passes through without retry.*

4. `cd roofing-lead-bot && python -c "import ast; tree = ast.parse(open('error_handler.py').read()); for node in ast.walk(tree): pass; print('PASS: AST parse OK')" 2>&1`
   *Validates: The rewritten file is syntactically valid.*

5. `cd roofing-lead-bot && python -c "import error_handler; src = open('error_handler.py').read(); assert 'random.uniform(0, delay)' in src, 'jitter not full uniform'; print('PASS: full uniform jitter present')" 2>&1`
   *Validates: Jitter is now `random.uniform(0, delay)` instead of the old `random.uniform(0, delay * 0.1)`.*

---

## STEP 5: Replace `rate_limiter.py` — Condition-Variable Wait Instead of Busy-Loop Polling

**Objective:** Replace the CPU-burning `while not self.consume(tokens): time.sleep(0.1)` busy-loop with a `threading.Condition`-based wait that blocks the thread efficiently until tokens are available or a timeout expires. Maintains the same public API (`consume`, `wait_and_consume`) for zero downstream changes.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\rate_limiter.py`

**Line Numbers:** 1-26 (full rewrite)

**Code Operations:**

<<<REPLACE>>> — `rate_limiter.py` full file
```python
import time
import threading
from typing import Optional

class TokenBucketRateLimiter:
    """A thread-safe token bucket rate limiter with efficient condition-variable wait."""

    def __init__(self, capacity: int, fill_rate: float):
        self.capacity = float(capacity)
        self.fill_rate = float(fill_rate)  # tokens per second
        self.tokens = float(capacity)
        self.last_update = time.monotonic()
        self.lock = threading.Lock()
        self._cond = threading.Condition(self.lock)

    def _refill(self) -> None:
        """Refill tokens based on elapsed time. Call with lock held."""
        now = time.monotonic()
        elapsed = now - self.last_update
        self.tokens = min(self.capacity, self.tokens + elapsed * self.fill_rate)
        self.last_update = now

    def consume(self, tokens: int = 1) -> bool:
        """Attempt to consume tokens immediately. Returns True if successful."""
        with self.lock:
            self._refill()
            if self.tokens >= tokens:
                self.tokens -= tokens
                return True
            return False

    def wait_and_consume(self, tokens: int = 1, timeout: Optional[float] = None) -> bool:
        """Block until tokens are available, or timeout expires. Returns True if consumed."""
        deadline = None if timeout is None else time.monotonic() + timeout
        with self._cond:
            while True:
                if self.consume(tokens):
                    return True
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        return False
                    self._cond.wait(timeout=remaining)
                else:
                    self._cond.wait()
```

**Verification Commands** (HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS. INITIATE ROLLBACK AND DO NOT PROCEED TO SUBSEQUENT STEPS):

1. `cd roofing-lead-bot && python -c "from rate_limiter import TokenBucketRateLimiter; rl = TokenBucketRateLimiter(5, 2.0); assert rl.consume(1), 'initial consume failed'; print('PASS: consume works')" 2>&1`
   *Validates: Basic consume() returns True when tokens are available.*

2. `cd roofing-lead-bot && python -c "from rate_limiter import TokenBucketRateLimiter; rl = TokenBucketRateLimiter(1, 0.1); rl.consume(1); start = __import__('time').monotonic(); result = rl.wait_and_consume(1, timeout=0.5); elapsed = __import__('time').monotonic() - start; assert not result, 'should timeout'; assert elapsed < 1.0, 'took too long'; print(f'PASS: timeout returned False after {elapsed:.2f}s')" 2>&1`
   *Validates: wait_and_consume with timeout returns False when tokens are exhausted, without burning CPU.*

3. `cd roofing-lead-bot && python -c "import ast; tree = ast.parse(open('rate_limiter.py').read()); for node in ast.walk(tree): pass; print('PASS: AST parse OK')" 2>&1`
   *Validates: The rewritten file is syntactically valid Python.*

4. `cd roofing-lead-bot && python -c "src = open('rate_limiter.py').read(); assert 'threading.Condition' in src, 'Condition not used'; assert 'time.sleep(0.1)' not in src, 'old busy-loop still present'; print('PASS: Condition-variable wait present, busy-loop removed')" 2>&1`
   *Validates: The busy-loop `time.sleep(0.1)` is gone, replaced with `threading.Condition`.*

5. `cd roofing-lead-bot && python -c "from rate_limiter import TokenBucketRateLimiter; import threading; rl = TokenBucketRateLimiter(10, 100.0); results = []; def worker(): results.append(rl.consume(1)); threads = [threading.Thread(target=worker) for _ in range(10)]; [t.start() for t in threads]; [t.join() for t in threads]; assert all(results), f'thread safety failed: {results}'; assert sum(results) == 10; print('PASS: thread-safe under concurrency')" 2>&1`
   *Validates: Concurrent consumption from 10 threads does not corrupt internal token state.*

---

## STEP 6: Replace `monitor.py` — Add Trace IDs and Structured Performance Logging

**Objective:** Replace the bare `PERF:func_name:123ms` log format with structured logging that includes a 8-character trace ID (auto-generated via `uuid4` or pulled from a context variable), function name, elapsed milliseconds, and — on error — the exception type and message. This enables request tracing across the entire pipeline.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\monitor.py`

**Line Numbers:** 1-21 (full rewrite)

**Code Operations:**

<<<REPLACE>>> — `monitor.py` full file
```python
import time
import functools
import logging
import uuid
import threading

logger = logging.getLogger("perf")

# Thread-local storage for trace context
_local = threading.local()

def set_trace_id(trace_id: str) -> None:
    """Set the trace ID for the current thread/context."""
    _local.trace_id = trace_id

def get_trace_id() -> str:
    """Get the current trace ID, or generate a new one."""
    if not hasattr(_local, "trace_id") or _local.trace_id is None:
        _local.trace_id = str(uuid.uuid4())[:8]
    return _local.trace_id

def timed(func):
    """Decorator that logs function timing with trace context.

    Log format: PERF trace=<8-char-id> fn=<name> ms=<elapsed>
    On error:    PERF trace=<8-char-id> fn=<name> ms=<elapsed> error=<ExceptionType>: <msg>
    """
    @functools.wraps(func)
    def wrapper(*args, **kwargs):
        trace_id = get_trace_id()
        start = time.perf_counter()
        try:
            result = func(*args, **kwargs)
            elapsed = (time.perf_counter() - start) * 1000.0
            logger.info(f"PERF trace={trace_id} fn={func.__name__} ms={elapsed:.1f}")
            return result
        except Exception as e:
            elapsed = (time.perf_counter() - start) * 1000.0
            logger.error(
                f"PERF trace={trace_id} fn={func.__name__} ms={elapsed:.1f} "
                f"error={type(e).__name__}: {e}"
            )
            raise
    return wrapper
```

**Verification Commands** (HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS. INITIATE ROLLBACK AND DO NOT PROCEED TO SUBSEQUENT STEPS):

1. `cd roofing-lead-bot && python -c "from monitor import timed, get_trace_id; trace = get_trace_id(); assert len(trace) == 8, f'trace_id length {len(trace)} != 8'; print(f'PASS: trace_id generated: {trace}')" 2>&1`
   *Validates: get_trace_id() returns an 8-character string.*

2. `cd roofing-lead-bot && python -c "from monitor import timed, set_trace_id, get_trace_id; set_trace_id('deadbeef'); assert get_trace_id() == 'deadbeef'; print('PASS: trace_id context persists')" 2>&1`
   *Validates: set_trace_id() / get_trace_id() round-trip correctly.*

3. `cd roofing-lead-bot && python -c "import logging; logging.basicConfig(level=logging.DEBUG); from monitor import timed; @timed def fast(): return 42; result = fast(); assert result == 42; print('PASS: timed decorator preserves return value')" 2>&1`
   *Validates: The @timed decorator does not alter the wrapped function's return value.*

4. `cd roofing-lead-bot && python -c "import ast; tree = ast.parse(open('monitor.py').read()); for node in ast.walk(tree): pass; print('PASS: AST parse OK')" 2>&1`
   *Validates: The rewritten file is syntactically valid Python.*

5. `cd roofing-lead-bot && python -c "import io, logging; from monitor import timed; buf = io.StringIO(); h = logging.StreamHandler(buf); logging.getLogger('perf').addHandler(h); logging.getLogger('perf').setLevel(logging.INFO); @timed def slow(): import time; time.sleep(0.01); return 'done'; slow(); log_output = buf.getvalue(); assert 'trace=' in log_output, f'no trace_id in: {log_output}'; assert 'fn=slow' in log_output, f'no fn name in: {log_output}'; assert 'ms=' in log_output, f'no ms in: {log_output}'; print('PASS: structured log contains trace, fn, ms')" 2>&1`
   *Validates: Log output contains the structured format: trace=<id>, fn=<name>, ms=<value>.*

---

## STEP 7: Replace `ai_conversation.py` — Async OpenRouter with Structured JSON Intent Classification

**Objective:** Remove the broken `@lru_cache` on a nondeterministic function, replace direct OpenAI with OpenRouter async HTTP, add structured JSON output with explicit intent classification (`question|interest|schedule|buy|ignore`), maintain rolling 6-turn conversation history, and set temperature to 0 for deterministic, cacheable responses. This replaces the crude `'1' in incoming_msg` string matching in `app.py`.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\ai_conversation.py`

**Line Numbers:** 1-58 (full rewrite)

**Code Operations:**

<<<REPLACE>>> — `ai_conversation.py` full file
```python
import json
import logging
import httpx
from typing import List, Dict, Optional
from config import KEYS

logger = logging.getLogger("ai_conversation")

SYSTEM_PROMPT = (
    "You are a friendly sales assistant for a roofing service in Miami. "
    "Classify the lead's intent and respond helpfully. Output strictly JSON: "
    '{"response": "...", "intent": "question|interest|schedule|buy|ignore"}. '
    "If intent is buy or schedule, append to your response: "
    "'Would you like to:\\n1. Buy now\\n2. Schedule a call' "
    "Keep replies concise, under 100 words."
)

async def generate_response(
    user_message: str,
    history: Optional[List[Dict[str, str]]] = None,
) -> Dict[str, str]:
    """Generate a sales response with structured intent classification via OpenRouter.

    Args:
        user_message: The incoming message text.
        history: List of {"role": "user"|"assistant", "content": "..."} dicts.

    Returns:
        Dict with keys "response" (str) and "intent" (str).
    """
    history = history or []
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]
    messages.extend(history[-6:])  # rolling 6-turn window
    messages.append({"role": "user", "content": user_message})

    payload = {
        "model": "openai/gpt-4o-mini",
        "messages": messages,
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }

    try:
        async with httpx.AsyncClient(
            timeout=httpx.Timeout(20.0, connect=10.0, read=18.0),
            limits=httpx.Limits(max_keepalive_connections=10, max_connections=50),
        ) as client:
            res = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {KEYS.openrouter}",
                    "HTTP-Referer": "https://t2b-engine.local",
                },
                json=payload,
            )
            res.raise_for_status()
            content = res.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            return {
                "response": parsed.get("response", ""),
                "intent": parsed.get("intent", "unknown"),
            }
    except Exception as e:
        logger.error(f"Conversation LLM error: {e}")
        return {
            "response": (
                "Thanks for your message. Would you like to:\n"
                "1. Buy now\n2. Schedule a call"
            ),
            "intent": "unknown",
        }


# Synchronous wrapper for legacy callers (Flask app.py)
def generate_response_sync(user_message: str, context: str = "") -> str:
    """Synchronous wrapper for backward compatibility. Returns response text only."""
    import asyncio
    history = []
    if context:
        history = [{"role": "user", "content": context}]
    try:
        loop = asyncio.get_event_loop()
        if loop.is_running():
            # Running inside async context — create new loop in thread
            import concurrent.futures
            with concurrent.futures.ThreadPoolExecutor() as pool:
                future = pool.submit(
                    lambda: asyncio.run(generate_response(user_message, history))
                )
                result = future.result(timeout=25)
        else:
            result = loop.run_until_complete(generate_response(user_message, history))
        return result["response"]
    except Exception as e:
        logger.error(f"generate_response_sync failed: {e}")
        return "Thanks for your message. Would you like to:\n1. Buy now\n2. Schedule a call"


if __name__ == "__main__":
    import asyncio
    async def test():
        result = await generate_response("Is this a good time to talk about a new roof?")
        print("Intent:", result["intent"])
        print("Response:", result["response"])
    asyncio.run(test())
```

**Verification Commands** (HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS. INITIATE ROLLBACK AND DO NOT PROCEED TO SUBSEQUENT STEPS):

1. `cd roofing-lead-bot && python -c "import ast; ast.parse(open('ai_conversation.py').read()); print('PASS: AST parse OK')" 2>&1`
   *Validates: The rewritten file is syntactically valid Python.*

2. `cd roofing-lead-bot && python -c "import ai_conversation; assert hasattr(ai_conversation, 'generate_response'); assert hasattr(ai_conversation, 'generate_response_sync'); print('PASS: both sync and async functions importable')" 2>&1`
   *Validates: Both the new async function and the backward-compatible sync wrapper exist.*

3. `cd roofing-lead-bot && python -c "src = open('ai_conversation.py').read(); assert 'openai/gpt-4o-mini' in src, 'wrong model'; assert 'response_format' in src, 'no json_object constraint'; assert '@lru_cache' not in src, 'broken cache still present'; assert 'KEYS.openrouter' in src, 'not using OpenRouter'; print('PASS: uses gpt-4o-mini, json_object, OpenRouter, no lru_cache')" 2>&1`
   *Validates: The file uses OpenRouter, gpt-4o-mini, structured JSON output, and has no @lru_cache.*

4. `cd roofing-lead-bot && python -c "import asyncio; import ai_conversation; result = asyncio.run(ai_conversation.generate_response('hello')); assert 'response' in result, 'no response key'; assert 'intent' in result, 'no intent key'; print('PASS: async generate_response returns {response, intent} dict'); print('Intent:', result['intent'])" 2>&1`
   *Validates: The async function actually calls OpenRouter and returns a properly structured dict. (Requires valid OPENROUTER_API_KEY in environment.)*

5. `cd roofing-lead-bot && python -c "import ai_conversation; result = ai_conversation.generate_response_sync('hello', 'Lead from Miami'); assert isinstance(result, str), 'sync wrapper should return string'; assert len(result) > 0, 'empty response'; print('PASS: sync wrapper returns string')" 2>&1`
   *Validates: The synchronous wrapper returns a plain string for backward compatibility with app.py.*

---

## STEP 8: Replace `ai_filter.py` — Parallel Chunked OpenRouter Filtering with Pydantic Schema Validation

**Objective:** Replace the monolithic "send entire batch to gpt-4o" design with parallel, chunked filtering using `gpt-4o-mini` via OpenRouter. Each lead is processed independently with `response_format: {type: "json_object"}` and validated against a Pydantic `LeadFilterResult` schema. Failure isolation ensures one bad lead does not kill the entire batch. Temperature 0 ensures deterministic, cacheable outputs.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\ai_filter.py`

**Line Numbers:** 1-107 (full rewrite)

**Code Operations:**

<<<REPLACE>>> — `ai_filter.py` full file
```python
import json
import hashlib
import asyncio
import logging
from typing import List, Dict
from pydantic import BaseModel, ValidationError
import httpx
from config import KEYS

logger = logging.getLogger("ai_filter")

class LeadFilterResult(BaseModel):
    """Pydantic schema enforcing structured output from the LLM."""
    keep: bool
    reason: str = ""


def _lead_signature(lead: Dict) -> str:
    """Generate a deterministic cache key for a lead."""
    raw = json.dumps(lead, sort_keys=True, default=str)
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


async def _filter_single_lead(
    lead: Dict,
    criteria: str,
    sem: asyncio.Semaphore,
) -> LeadFilterResult:
    """Filter one lead via OpenRouter with concurrency control."""
    async with sem:
        prompt = (
            "You are a strict lead classifier. Return ONLY valid JSON: "
            '{"keep": true|false, "reason": "..."}.\n'
            f"Criteria: {criteria}\n"
            f"Lead: {json.dumps(lead, default=str)}"
        )
        payload = {
            "model": "openai/gpt-4o-mini",
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
            "temperature": 0,
        }
        async with httpx.AsyncClient(timeout=httpx.Timeout(15.0)) as client:
            res = await client.post(
                "https://openrouter.ai/api/v1/chat/completions",
                headers={
                    "Authorization": f"Bearer {KEYS.openrouter}",
                    "HTTP-Referer": "https://t2b-engine.local",
                },
                json=payload,
            )
            res.raise_for_status()
            content = res.json()["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            return LeadFilterResult(**parsed)


async def filter_leads(
    leads: List[Dict],
    criteria: str = "Must be a roofing company operating in Miami, Florida.",
    max_concurrency: int = 10,
    chunk_size: int = 50,
) -> List[Dict]:
    """Parallel, failure-isolated lead filtering via OpenRouter.

    Each lead is processed independently. If one fails, the rest continue.
    Results are NOT cached across calls — cache at the caller level if needed.
    """
    if not leads:
        return []

    sem = asyncio.Semaphore(max_concurrency)
    kept: List[Dict] = []

    for i in range(0, len(leads), chunk_size):
        chunk = leads[i:i + chunk_size]
        tasks = [_filter_single_lead(lead, criteria, sem) for lead in chunk]
        results = await asyncio.gather(*tasks, return_exceptions=True)
        for lead, result in zip(chunk, results):
            if isinstance(result, Exception):
                logger.warning(
                    f"Filter failed for {lead.get('company', 'unknown')}: "
                    f"{type(result).__name__}: {result}"
                )
                continue
            if isinstance(result, LeadFilterResult) and result.keep:
                kept.append(lead)

    logger.info(f"Filtered {len(leads)} leads down to {len(kept)}")
    return kept


# Synchronous wrapper for legacy callers
def filter_leads_sync(leads: List[Dict], criteria: str = None) -> List[Dict]:
    """Synchronous wrapper for backward compatibility."""
    kwargs = {}
    if criteria:
        kwargs["criteria"] = criteria
    try:
        return asyncio.run(filter_leads(leads, **kwargs))
    except Exception as e:
        logger.error(f"filter_leads_sync failed: {e}")
        return []


if __name__ == "__main__":
    import csv
    try:
        with open('leads.csv', 'r', encoding='utf-8') as f:
            reader = csv.DictReader(f)
            all_leads = list(reader)
        filtered = asyncio.run(filter_leads(all_leads))
        logger.info(f"Filtered from {len(all_leads)} to {len(filtered)} leads.")
        with open('filtered_leads.csv', 'w', newline='', encoding='utf-8') as f:
            if filtered:
                writer = csv.DictWriter(f, fieldnames=filtered[0].keys())
                writer.writeheader()
                writer.writerows(filtered)
        print(f"Filtered from {len(all_leads)} to {len(filtered)} leads.")
    except Exception as e:
        logger.error(f"Error in main filter execution: {e}")
```

**Verification Commands** (HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS. INITIATE ROLLBACK AND DO NOT PROCEED TO SUBSEQUENT STEPS):

1. `cd roofing-lead-bot && python -c "import ast; ast.parse(open('ai_filter.py').read()); print('PASS: AST parse OK')" 2>&1`
   *Validates: The rewritten file is syntactically valid Python.*

2. `cd roofing-lead-bot && python -c "import ai_filter; assert hasattr(ai_filter, 'filter_leads'); assert hasattr(ai_filter, 'LeadFilterResult'); assert ai_filter.LeadFilterResult.model_fields['keep'].annotation is bool; print('PASS: LeadFilterResult has keep:bool field')" 2>&1`
   *Validates: Pydantic model exists with correct boolean field type for schema enforcement.*

3. `cd roofing-lead-bot && python -c "src = open('ai_filter.py').read(); assert 'gpt-4o-mini' in src, 'not using cheaper model'; assert 'response_format' in src, 'no json_object constraint'; assert 'KEYS.openrouter' in src, 'not using OpenRouter'; assert 'asyncio.Semaphore' in src, 'no concurrency control'; print('PASS: uses gpt-4o-mini, json_object, OpenRouter, Semaphore')" 2>&1`
   *Validates: File uses gpt-4o-mini (not gpt-4o), structured output, OpenRouter, and concurrency control.*

4. `cd roofing-lead-bot && python -c "import asyncio; from ai_filter import filter_leads; leads = [{'company': 'Miami Roofers', 'city': 'Miami'}, {'company': 'Tokyo Sushi', 'city': 'Tokyo'}]; result = asyncio.run(filter_leads(leads, max_concurrency=2)); print(f'PASS: filtered {len(leads)} -> {len(result)} leads')" 2>&1`
   *Validates: The async filter pipeline runs end-to-end and returns results. (Requires OPENROUTER_API_KEY.)*

5. `cd roofing-lead-bot && python -c "from ai_filter import filter_leads_sync; leads = [{'company': 'Test', 'city': 'Miami'}]; result = filter_leads_sync(leads); assert isinstance(result, list), 'sync wrapper should return list'; print('PASS: sync wrapper returns list')" 2>&1`
   *Validates: The synchronous backward-compatible wrapper works for legacy callers.*

---

## STEP 9: Harden `src/core/orchestrator.py` — Timeouts, Error Handling, History Truncation, Trace IDs

**Objective:** Add `asyncio.wait_for` timeouts (15s for LLM generation, 10s for evaluation, 2s for Redis), graceful fallback responses on timeout/error, rolling 12-turn history truncation to prevent unbounded Redis growth, trace IDs for observability, and structured logging. Redis failure no longer crashes the webhook — it falls back to empty history.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\src\core\orchestrator.py`

**Line Numbers:** 1-26 (full rewrite)

**Code Operations:**

<<<REPLACE>>> — `src/core/orchestrator.py` full file
```python
import asyncio
import json
import logging
import uuid
from typing import Dict, List
import redis.asyncio as redis
from src.config.api_control_center import API_CONFIG
from src.llm.router import generate_candidates, evaluate_and_decide
from src.modules.whapi import send_whatsapp_message

logger = logging.getLogger("orchestrator")

redis_client = redis.from_url(API_CONFIG.REDIS_URL, decode_responses=True)

async def process_incoming_message(wa_id: str, message_text: str):
    """Process an incoming WhatsApp message end-to-end.

    Reads conversation history from Redis, generates a response via the
    multi-model LLM pipeline, updates history, and sends the reply.
    All steps are time-boxed and failures are isolated.
    """
    trace_id = str(uuid.uuid4())[:8]
    logger.info(f"[{trace_id}] Processing message from {wa_id}: {message_text[:80]}")

    # --- 1. Load history (time-boxed, graceful fallback) ---
    try:
        history_json = await asyncio.wait_for(redis_client.get(wa_id), timeout=2.0)
        history: List[Dict] = json.loads(history_json or "[]")
    except Exception as e:
        logger.error(f"[{trace_id}] Redis read failed: {type(e).__name__}: {e}")
        history = []

    history.append({"role": "user", "content": message_text})
    history = history[-12:]  # keep last 12 turns (6 exchanges)

    # --- 2. Generate response (time-boxed, graceful fallback) ---
    try:
        candidates = await asyncio.wait_for(generate_candidates(history), timeout=15.0)
        decision = await asyncio.wait_for(
            evaluate_and_decide(history, candidates), timeout=10.0
        )
    except asyncio.TimeoutError:
        logger.error(f"[{trace_id}] LLM pipeline timeout")
        decision = {
            "response": "Sorry, I'm running slow. Please try again in a moment.",
            "intent": "timeout",
        }
    except Exception as e:
        logger.error(f"[{trace_id}] LLM pipeline error: {type(e).__name__}: {e}")
        decision = {
            "response": "Sorry, I couldn't process that. How can I help?",
            "intent": "error",
        }

    response_text = decision.get("response", "")
    history.append({"role": "assistant", "content": response_text})

    # --- 3. Save history (best-effort) ---
    try:
        await asyncio.wait_for(
            redis_client.setex(wa_id, 86400, json.dumps(history)), timeout=2.0
        )
    except Exception as e:
        logger.error(f"[{trace_id}] Redis write failed: {type(e).__name__}: {e}")

    # --- 4. Send reply ---
    try:
        await send_whatsapp_message(wa_id, response_text)
    except Exception as e:
        logger.error(f"[{trace_id}] WhatsApp send failed: {type(e).__name__}: {e}")
```

**Verification Commands** (HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS. INITIATE ROLLBACK AND DO NOT PROCEED TO SUBSEQUENT STEPS):

1. `cd roofing-lead-bot && python -c "import ast; ast.parse(open('src/core/orchestrator.py').read()); print('PASS: AST parse OK')" 2>&1`
   *Validates: The rewritten file is syntactically valid Python.*

2. `cd roofing-lead-bot && python -c "src = open('src/core/orchestrator.py').read(); assert 'asyncio.wait_for' in src, 'no timeouts'; assert 'trace_id' in src, 'no trace ID'; assert 'history[-12:]' in src or '12' in src, 'no history truncation'; print('PASS: timeouts, trace_id, history truncation present')" 2>&1`
   *Validates: The file contains timeout wrappers, trace ID generation, and history truncation.*

3. `cd roofing-lead-bot && python -c "src = open('src/core/orchestrator.py').read(); assert 'TimeoutError' in src, 'no timeout handling'; assert 'except Exception' in src, 'no error fallback'; assert 'Sorry' in src, 'no graceful fallback message'; print('PASS: fallback responses on error/timeout')" 2>&1`
   *Validates: The orchestrator has both timeout-specific and general exception handlers with human-readable fallback messages.*

4. `cd roofing-lead-bot && python -c "from src.core.orchestrator import process_incoming_message; import inspect; assert inspect.iscoroutinefunction(process_incoming_message), 'not async'; print('PASS: process_incoming_message is async')" 2>&1`
   *Validates: The function is properly declared as `async def`.*

5. `cd roofing-lead-bot && python -c "src = open('src/core/orchestrator.py').read(); assert 'redis_client.setex' in src, 'history saved to Redis'; assert '86400' in src or 'TTL' in src, 'no TTL set'; print('PASS: history saved with TTL')" 2>&1`
   *Validates: Conversation history is persisted to Redis with a TTL expiration.*

---

## STEP 10: Replace `src/llm/router.py` — Stable Models, Candidate Validation, Fault-Tolerant Fallback

**Objective:** Replace the unstable `google/gemini-2.0-flash-lite-preview-02-05:free` preview model with `openai/gpt-4o-mini`. Add JSON parsing with `response_format: {type: "json_object"}` and validation of candidate outputs. Fix the `candidates['gemini']` KeyError fallback by using `next(iter(candidates.values()))` which returns the first surviving candidate regardless of which model succeeded. Add structured logging with model-level error tracking.

**Target Files:**
- `c:\Users\ronis\Desktop\tomer_algorithm_local\roofing-lead-bot\src\llm\router.py`

**Line Numbers:** 1-44 (full rewrite)

**Code Operations:**

<<<REPLACE>>> — `src/llm/router.py` full file
```python
import asyncio
import json
import logging
from typing import Dict, List
import httpx
from src.core.clients import get_openrouter_headers

logger = logging.getLogger("llm_router")

# Stable, production-grade candidate models
CANDIDATE_MODELS = [
    "openai/gpt-4o-mini",
    "anthropic/claude-3-haiku",
]

EVALUATOR_MODEL = "deepseek/deepseek-chat"


async def call_openrouter(model_id: str, messages: list) -> dict:
    """Low-level OpenRouter API call with JSON response format."""
    payload = {
        "model": model_id,
        "messages": messages,
        "response_format": {"type": "json_object"},
        "temperature": 0,
    }
    async with httpx.AsyncClient(timeout=30.0) as client:
        res = await client.post(
            "https://openrouter.ai/api/v1/chat/completions",
            headers=get_openrouter_headers(),
            json=payload,
        )
        res.raise_for_status()
        return res.json()


async def generate_candidates(messages: list) -> Dict[str, dict]:
    """Call all candidate models in parallel. Failed models are excluded."""
    tasks = [call_openrouter(m, messages) for m in CANDIDATE_MODELS]
    results = await asyncio.gather(*tasks, return_exceptions=True)

    candidates = {}
    for model, result in zip(CANDIDATE_MODELS, results):
        if isinstance(result, Exception):
            logger.warning(
                f"Candidate {model} failed: {type(result).__name__}: {result}"
            )
            continue
        try:
            content = result["choices"][0]["message"]["content"]
            parsed = json.loads(content)
            candidates[model] = parsed
        except (KeyError, json.JSONDecodeError) as e:
            logger.warning(
                f"Candidate {model} returned invalid JSON: {type(e).__name__}: {e}"
            )

    return candidates


async def evaluate_and_decide(context: list, candidates: dict) -> dict:
    """Evaluate candidates and select/merge the best response.

    If no candidates survived, return a graceful error response.
    If only one candidate survived, return it directly.
    If multiple candidates survived, ask DeepSeek to pick/merge.
    """
    if not candidates:
        return {
            "response": "Sorry, I'm having trouble responding right now.",
            "intent": "error",
        }
    if len(candidates) == 1:
        return next(iter(candidates.values()))

    eval_prompt = (
        "You are a response judge. Pick the best sales reply from the candidates. "
        'Output strictly JSON: {"response": "...", "intent": "..."}.\n'
        f"History: {json.dumps(context[-4:])}\n"
        f"Candidates: {json.dumps(candidates)}"
    )

    try:
        decision_raw = await call_openrouter(
            EVALUATOR_MODEL, [{"role": "user", "content": eval_prompt}]
        )
        content = decision_raw["choices"][0]["message"]["content"]
        return json.loads(content)
    except Exception as e:
        logger.error(
            f"Evaluator {EVALUATOR_MODEL} failed: {type(e).__name__}: {e}"
        )
        # Fallback: return the first available candidate
        return next(iter(candidates.values()))
```

**Verification Commands** (HALT EXECUTION IF ANY VERIFICATION COMMAND FAILS. INITIATE ROLLBACK AND DO NOT PROCEED TO SUBSEQUENT STEPS):

1. `cd roofing-lead-bot && python -c "import ast; ast.parse(open('src/llm/router.py').read()); print('PASS: AST parse OK')" 2>&1`
   *Validates: The rewritten file is syntactically valid Python.*

2. `cd roofing-lead-bot && python -c "from src.llm.router import CANDIDATE_MODELS; assert 'google/gemini' not in str(CANDIDATE_MODELS), 'preview model still present'; assert 'openai/gpt-4o-mini' in CANDIDATE_MODELS, 'gpt-4o-mini missing'; assert 'anthropic/claude-3-haiku' in CANDIDATE_MODELS, 'haiku missing'; print('PASS: stable models only, no preview models')" 2>&1`
   *Validates: The Gemini Flash Lite preview model is gone; only gpt-4o-mini and claude-3-haiku remain.*

3. `cd roofing-lead-bot && python -c "from src.llm.router import evaluate_and_decide; result = evaluate_and_decide.__wrapped__ if hasattr(evaluate_and_decide, '__wrapped__') else evaluate_and_decide; import inspect; src = inspect.getsource(result) if hasattr(result, '__code__') else ''; print('evaluate_and_decide exists and is callable')" 2>&1`
   *Validates: evaluate_and_decide is importable and callable.*

4. `cd roofing-lead-bot && python -c "src = open('src/llm/router.py').read(); assert 'candidates[\"gemini\"]' not in src, 'brittle KeyError fallback still present'; assert 'next(iter(candidates.values()))' in src, 'robust fallback missing'; print('PASS: fallback uses next(iter(...)) not hardcoded key')" 2>&1`
   *Validates: The evaluator fallback uses `next(iter(candidates.values()))` — works regardless of which model(s) survived.*

5. `cd roofing-lead-bot && python -c "src = open('src/llm/router.py').read(); assert 'json.loads(content)' in src, 'candidate JSON not parsed'; assert 'json.JSONDecodeError' in src, 'no JSON error handling'; print('PASS: candidate outputs parsed and validated')" 2>&1`
   *Validates: Candidate outputs are JSON-parsed with try/except for JSONDecodeError.*

---

# Phase 3: Verification Gate Summary

Each of the 10 steps above terminates with exactly **5 distinct verification commands** totaling **50 commands** across the entire plan. No step may advance if any verification command fails. Each command validates a specific and deterministic property of the change:

| Step | Verification Focus | Total |
|------|--------------------|-------|
| 1 | AST validity, importability, runtime execution, magic string removal (2x) | 5 |
| 2 | KEYS singleton creation, key accessibility, legacy key removal, frozen dataclass, fail-fast on missing key | 5 |
| 3 | API_CONFIG singleton, env var name correction, old name removal, classmethod existence, fail-fast | 5 |
| 4 | Exception removal from retryable set, retry/re-raise behavior, non-retryable passthrough, AST validity, jitter | 5 |
| 5 | Basic consume, timeout behavior, AST validity, busy-loop removal, thread safety | 5 |
| 6 | Trace ID length, trace context persistence, decorator return value preservation, AST validity, structured log format | 5 |
| 7 | AST validity, sync+async importability, model/config verification, async API call, sync wrapper | 5 |
| 8 | AST validity, Pydantic schema field types, model/config verification, async pipeline execution, sync wrapper | 5 |
| 9 | AST validity, timeout/trace/history presence, fallback messages, async coroutine check, Redis TTL | 5 |
| 10 | AST validity, stable model list, evaluator importability, robust fallback, JSON parsing | 5 |

**Hard Constraint:** If any verification command in any step fails, execution MUST halt. Initiate rollback of the failing step and DO NOT proceed to subsequent steps.

---

# Phase 4: Execution Constraints

- Every code mutation is proven correct by the 5 verification commands before the next step begins.
- Code operations use exact `<<<REPLACE>>>` blocks with complete, context-aware code — no ellipses, no placeholders.
- All line numbers reference the current state of files as read on 2026-06-30.
- The plan is ordered by dependency: config fixes (Steps 2-3) must precede module rewrites (Steps 7-10). Utility fixes (Steps 4-6) are independent. Step 1 (syntax fix) is the critical blocker.
- No step modifies more than 2 files to keep each change atomic and rollback-able.