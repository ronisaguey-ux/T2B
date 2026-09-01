import json
import logging
import tempfile
import os

logging.basicConfig(level=logging.INFO)

# Redirect DB_FILE for state_store to a temporary location to prevent live state contamination
import state_store
temp_db = os.path.join(tempfile.gettempdir(), "test_verify_user_state.db")
state_store.DB_FILE = temp_db

# Clean up temporary database files if present
for ext in ["", "-wal", "-shm"]:
    path = temp_db + ext
    if os.path.exists(path):
        try:
            os.remove(path)
        except Exception:
            pass

# Test 1: Start Outreach allow-list protection
import start_outreach
assert start_outreach.ALLOWED_TEST_NUMBERS == {'+1234567890'}, "Safety allow-list verification failed!"
print("Test 1 Passed: Safety allow-list verified.")

# Test 2: Persistent State Store
state_store.save_state({'test_key': 'val'})
assert state_store.load_state()['test_key'] == 'val', "State store persistence failed!"
print("Test 2 Passed: Persistent state store verified.")

# Test 3: AI Filter JSON extraction
import ai_filter
text = 'Some conversational text... ```json [{"company": "Miami Roofers"}] ``` and trailing text.'
extracted = ai_filter.extract_json(text)
parsed = json.loads(extracted)
assert len(parsed) == 1, "AI Filter robust JSON extraction failed!"
assert parsed[0]['company'] == 'Miami Roofers', "Extracted data content mismatch!"
print("Test 3 Passed: AI Filter robust JSON extraction verified.")

# Teardown database connection and remove temp files
state_store.cleanup_connections()
for ext in ["", "-wal", "-shm"]:
    path = temp_db + ext
    if os.path.exists(path):
        try:
            os.remove(path)
        except Exception:
            pass

print("ALL TESTS PASSED SUCCESSFULLY.")
