import ast
import re
import sys
import os

_target_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "roofing-lead-bot"))
if not os.path.exists(_target_dir):
    _target_dir = "c:/Users/ronis/Desktop/tomer_algorithm_local/roofing-lead-bot"
os.chdir(_target_dir)
sys.path.insert(0, ".")

with open("ai_filter.py", "r") as f:
    content = f.read()

# Step 1
tree = ast.parse(content)
imports = [n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import)]
froms = [n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
assert "threading" not in imports and "threading" not in str(froms)

funcs = [n.name for n in ast.walk(tree) if isinstance(n, ast.AsyncFunctionDef)]
assert "_get_cached_decision" in funcs
assert "_set_cached_decision" in funcs
assert "threading.Lock" not in content
print("Step 1 OK")

# Step 2
assert "replace('{'" not in content
assert "replace('}'" not in content
assert r"\x7f-\x9f" in content

from ai_filter import _sanitize_for_llm
result = _sanitize_for_llm('{"company":"Bob Roofing"}')
assert "{" in result and "}" in result
assert "\\{" not in result
result2 = _sanitize_for_llm("test\x00\x08\x7f\x9f")
assert "\x00" not in result2
assert "\x7f" not in result2
print("Step 2 OK")
