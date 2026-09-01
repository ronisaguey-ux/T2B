import ast
import os
import sys

_target_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "roofing-lead-bot"))
if not os.path.exists(_target_dir):
    _target_dir = "c:/Users/ronis/Desktop/tomer_algorithm_local/roofing-lead-bot"
os.chdir(_target_dir)
sys.path.insert(0, ".")

with open("supervisor_handoff.py", "r") as f:
    content = f.read()

assert "__import__('datetime')" not in content
assert "from datetime import datetime" in content

tree = ast.parse(content)
calls = [n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and hasattr(n.func, 'id')]
assert "datetime" in calls

from supervisor_handoff import trigger_supervisor_handoff
print("Step 3 OK")
