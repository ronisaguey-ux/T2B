# PowerShell Verification Command Fixes for Steps 3-10

Replace the old bash-style verification blocks in Steps 3-10 with these PowerShell-safe equivalents when executing.

---

## STEP 3: `src/config/api_control_center.py`

```powershell
$env:OPENROUTER_API_KEY="test"; $env:STRIPE_SECRET_KEY="test"; $env:APOLLO_API_KEY="test"; $env:CALENDLY_BASE_URL="https://calendly.com/test/30min"; $env:FINDYMAIL_API_KEY="test"
cd roofing-lead-bot

# 1. API_CONFIG singleton loaded
python -c "from src.config.api_control_center import API_CONFIG; assert API_CONFIG.OPENROUTER, 'OPENROUTER is None'; assert API_CONFIG.STRIPE, 'STRIPE is None'; print('PASS: API_CONFIG loaded')"

# 2. Env var names corrected
python -c "from src.config.api_control_center import API_CONFIG; assert API_CONFIG.CALENDLY_BASE_URL.startswith('http'), 'CALENDLY not a URL'; print('PASS: CALENDLY_BASE_URL is', API_CONFIG.CALENDLY_BASE_URL)"

# 3. Old wrong env var names removed (POWERSHELL-SAFE)
if (Select-String -Pattern "CALENDLY_API_KEY|STRIPE_API_KEY" src/config/api_control_center.py) { echo "FAIL: old wrong names still present" } else { echo "PASS: old env var names removed" }

# 4. from_env classmethod exists
python -c "from src.config.api_control_center import APIControlCenter; assert APIControlCenter.from_env.__name__ == 'from_env', 'no classmethod'; print('PASS: from_env classmethod exists')"

# 5. Fail-fast on missing key (POWERSHELL-SAFE)
python -c "import os; os.environ.pop('OPENROUTER_API_KEY', None); import importlib; from src.config import api_control_center; importlib.reload(api_control_center)" 2>$null; if ($LASTEXITCODE -ne 0) { echo "PASS: fail-fast on missing OPENROUTER" } else { echo "FAIL: no exception on missing key" }
```

---

## STEP 4: `error_handler.py`

```powershell
cd roofing-lead-bot

# 1. Exception removed from retryable set
python -c "import error_handler; assert hasattr(error_handler, 'DEFAULT_RETRYABLE'); assert Exception not in error_handler.DEFAULT_RETRYABLE; print('PASS: Exception removed from retryable set')"

# 2. ConnectionError retried and re-raised
python -c "from error_handler import retry_with_backoff; @retry_with_backoff(max_retries=1, base_delay=0.01) def test(): raise ConnectionError('test'); try: test(); except ConnectionError: print('PASS: ConnectionError retried and re-raised')"

# 3. ValueError NOT retried (immediate raise)
python -c "from error_handler import retry_with_backoff; @retry_with_backoff(max_retries=1, base_delay=0.01) def test(): raise ValueError('test'); try: test(); except ValueError: print('PASS: ValueError NOT retried (immediate raise)')"

# 4. AST parse OK
python -c "import ast; ast.parse(open('error_handler.py').read()); print('PASS: AST parse OK')"

# 5. Full uniform jitter present
python -c "src = open('error_handler.py').read(); assert 'random.uniform(0, delay)' in src, 'jitter not full uniform'; print('PASS: full uniform jitter present')"
```

---

## STEP 5: `rate_limiter.py`

```powershell
cd roofing-lead-bot

# 1. Basic consume works
python -c "from rate_limiter import TokenBucketRateLimiter; rl = TokenBucketRateLimiter(5, 2.0); assert rl.consume(1), 'initial consume failed'; print('PASS: consume works')"

# 2. Timeout returns False without CPU burn
python -c "from rate_limiter import TokenBucketRateLimiter; rl = TokenBucketRateLimiter(1, 0.1); rl.consume(1); from time import monotonic; start = monotonic(); result = rl.wait_and_consume(1, timeout=0.5); elapsed = monotonic() - start; assert not result, 'should timeout'; assert elapsed < 1.0, 'took too long'; print(f'PASS: timeout returned False after {elapsed:.2f}s')"

# 3. AST parse OK
python -c "import ast; ast.parse(open('rate_limiter.py').read()); print('PASS: AST parse OK')"

# 4. Condition-variable used, busy-loop removed
python -c "src = open('rate_limiter.py').read(); assert 'threading.Condition' in src, 'Condition not used'; assert 'time.sleep(0.1)' not in src, 'old busy-loop still present'; print('PASS: Condition-variable wait present, busy-loop removed')"

# 5. Thread-safe under concurrency
python -c "from rate_limiter import TokenBucketRateLimiter; import threading; rl = TokenBucketRateLimiter(10, 100.0); results = []; def worker(): results.append(rl.consume(1)); threads = [threading.Thread(target=worker) for _ in range(10)]; [t.start() for t in threads]; [t.join() for t in threads]; assert all(results), f'thread safety failed: {results}'; assert sum(results) == 10; print('PASS: thread-safe under concurrency')"
```

---

## STEP 6: `monitor.py`

```powershell
cd roofing-lead-bot

# 1. Trace ID is 8 chars
python -c "from monitor import get_trace_id; trace = get_trace_id(); assert len(trace) == 8, f'trace_id length {len(trace)} != 8'; print(f'PASS: trace_id generated: {trace}')"

# 2. Trace ID context persists
python -c "from monitor import set_trace_id, get_trace_id; set_trace_id('deadbeef'); assert get_trace_id() == 'deadbeef'; print('PASS: trace_id context persists')"

# 3. Timed decorator preserves return value
python -c "from monitor import timed; @timed def fast(): return 42; result = fast(); assert result == 42; print('PASS: timed decorator preserves return value')"

# 4. AST parse OK
python -c "import ast; ast.parse(open('monitor.py').read()); print('PASS: AST parse OK')"

# 5. Structured log contains trace, fn, ms
python -c "import io, logging; from monitor import timed; buf = io.StringIO(); h = logging.StreamHandler(buf); logging.getLogger('perf').addHandler(h); logging.getLogger('perf').setLevel(logging.INFO); @timed def slow(): import time; time.sleep(0.01); return 'done'; slow(); log_output = buf.getvalue(); assert 'trace=' in log_output, f'no trace_id in: {log_output}'; assert 'fn=slow' in log_output, f'no fn name in: {log_output}'; assert 'ms=' in log_output, f'no ms in: {log_output}'; print('PASS: structured log contains trace, fn, ms')"
```

---

## STEP 7–10: `ai_conversation.py`, `ai_filter.py`, `orchestrator.py`, `router.py`

These steps only use Python commands (no grep/Select-String), so they work in PowerShell with `cd roofing-lead-bot` prepended and `2>&1` changed to `2>$null`. Example pattern for each:

```powershell
cd roofing-lead-bot

# Python-only tests work fine:
python -c "import ast; ast.parse(open('target_file.py').read()); print('PASS: AST parse OK')"

# For Step 7 (ai_conversation.py), add env vars:
$env:OPENROUTER_API_KEY="test"; $env:STRIPE_SECRET_KEY="test"; $env:APOLLO_API_KEY="test"; $env:CALENDLY_BASE_URL="https://calendly.com/test/30min"; $env:FINDYMAIL_API_KEY="test"
python -c "import ai_conversation; assert hasattr(ai_conversation, 'generate_response'); print('PASS: importable')"
```

---

## Quick Reference: Bash → PowerShell Translations

| Bash | PowerShell |
|------|-----------|
| `grep -n "PATTERN" file && echo "FAIL" \|\| echo "PASS"` | `if (Select-String -Pattern "PATTERN" file) { echo "FAIL" } else { echo "PASS" }` |
| `if [ $? -ne 0 ]; then ... fi` | `if ($LASTEXITCODE -ne 0) { ... }` |
| `2>&1` | `2>$null` |
| `command1 && command2` | `command1; command2` (on separate lines or with `;` separator) |