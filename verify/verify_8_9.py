import os
import sys
import ast

_target_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "roofing-lead-bot"))
if not os.path.exists(_target_dir):
    _target_dir = "c:/Users/ronis/Desktop/tomer_algorithm_local/roofing-lead-bot"
os.chdir(_target_dir)
sys.path.insert(0, ".")

# Step 8 Verification — rate limiting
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

# Step 9 Verification — the payment link path.
#
# This used to assert the literal strings 'if payment_url:' and
# 'payment system is temporarily unavailable' were present in app.py. That
# coupled the check to WHERE the code lived, so when the inbound turn moved into
# worker.py the strings disappeared, the check failed, and the real question —
# can a contractor actually start a payment — went unanswered. It was right to
# flag the failure; the fix is to assert the CAPABILITY, wherever it lives.
with open("closing.py", "r") as f:
    closing_content = f.read()

assert 'return None' in closing_content
assert 'stripe_error_url' not in closing_content

with open("worker.py", "r") as f:
    worker_content = f.read()

assert 'create_stripe_payment_link' in worker_content, "the SMS billing path is unwired again"
assert 'payment system is temporarily unavailable' in worker_content
assert 'CRITICAL: Failed to persist state' in worker_content

import worker
# The reply path must exist, and must refuse to mint a link for a non-contractor.
assert callable(getattr(worker, "_contractor_billing_reply", None)), "billing reply helper missing"
assert worker._contractor_billing_reply("+10000000000", "renew") is None
# A renewal request must be recognised as a billing intent.
assert worker._BILLING_BUY_RE.search("renewal") is not None

# The portal must have an endpoint to POST to.
import app as app_module
routes = {str(r) for r in app_module.app.url_map.iter_rules()}
assert "/api/billing/checkout" in routes, "checkout endpoint missing — the portal cannot pay"

ast.parse(app_content)
ast.parse(closing_content)
ast.parse(worker_content)

print("Steps 8 and 9 OK")
