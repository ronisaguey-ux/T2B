import os
import sys
import ast

_target_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "roofing-lead-bot"))
if not os.path.exists(_target_dir):
    _target_dir = "c:/Users/ronis/Desktop/tomer_algorithm_local/roofing-lead-bot"
os.chdir(_target_dir)
sys.path.insert(0, ".")

assert os.path.exists('circuit_breaker.py')
from circuit_breaker import CircuitBreaker, CircuitState, CircuitBreakerOpenError

cb = CircuitBreaker('test', failure_threshold=2, recovery_timeout=60)
for _ in range(3):
    try:
        cb.call(lambda: (_ for _ in ()).throw(Exception("fail")))
    except Exception:
        pass
assert cb.state.value == 'open'

with open("ai_conversation.py", "r") as f:
    content = f.read()

assert '_loop_thread is not None and not _loop_thread.is_alive()' in content or 'is_alive' in content

ast.parse(open('circuit_breaker.py').read())
ast.parse(open('ai_conversation.py').read())
ast.parse(open('ai_filter.py').read())

print("Step 10 OK")
