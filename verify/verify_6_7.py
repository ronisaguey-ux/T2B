import os
import sys
import ast

os.chdir("c:/Users/ronis/Desktop/tomer_algorithm_local/roofing-lead-bot")
sys.path.insert(0, ".")

# Step 6 Verification
with open("error_handler.py", "r") as f:
    e_content = f.read()

assert 'OSError' not in e_content
assert 'ConnectionError' in e_content
assert 'TimeoutError' in e_content

ast.parse(e_content)
import error_handler

# Step 7 Verification
with open("state_store.py", "r") as f:
    s_content = f.read()

assert 'BEGIN IMMEDIATE' in s_content
assert 'idx_user_state_updated_at' in s_content

ast.parse(s_content)
import state_store

print("Steps 6 and 7 OK")
