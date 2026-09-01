import os
import sys
import ast

_target_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "roofing-lead-bot"))
if not os.path.exists(_target_dir):
    _target_dir = "c:/Users/ronis/Desktop/tomer_algorithm_local/roofing-lead-bot"
os.chdir(_target_dir)
sys.path.insert(0, ".")

# Step 8 Verification
with open("app.py", "r") as f:
    app_content = f.read()

assert 'from rate_limiter import TokenBucketRateLimiter' in app_content
assert 'user_limiter.consume(1)' in app_content
assert 'rate_limited' in app_content
assert '429' in app_content

from rate_limiter import TokenBucketRateLimiter
rl = TokenBucketRateLimiter(capacity=10, fill_rate=1.0)
results = [rl.consume(1) for _ in range(10)]
assert all(results)
assert not rl.consume(1)

# Step 9 Verification
with open("closing.py", "r") as f:
    closing_content = f.read()

assert 'return None' in closing_content
assert 'stripe_error_url' not in closing_content

assert 'if payment_url:' in app_content
assert 'payment system is temporarily unavailable' in app_content
assert 'CRITICAL: Failed to persist state' in app_content

ast.parse(app_content)
ast.parse(closing_content)

print("Steps 8 and 9 OK")
