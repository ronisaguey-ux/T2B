import os
import sys

_target_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "roofing-lead-bot"))
if not os.path.exists(_target_dir):
    _target_dir = "c:/Users/ronis/Desktop/tomer_algorithm_local/roofing-lead-bot"
os.chdir(_target_dir)
sys.path.insert(0, ".")

# Step 4 Verification
with open("referral.py", "r") as f:
    r_content = f.read()

assert 'Cannot apply your own referral code' in r_content
assert 'BEGIN IMMEDIATE' in r_content
assert 'conn.rollback()' in r_content

import referral
import ast
ast.parse(r_content)

# Step 5 Verification
with open("free_tier.py", "r") as f:
    f_content = f.read()

assert 'except (ValueError, TypeError)' in f_content
assert 'Corrupted free_tier_expires_at' in f_content

import free_tier
ast.parse(f_content)

print("Steps 4 and 5 OK")
