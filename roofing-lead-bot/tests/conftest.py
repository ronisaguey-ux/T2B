import os
import pytest
import tempfile

os.environ.setdefault("ENVIRONMENT", "development")
os.environ.setdefault("SESSION_SECRET", "test-session-secret-32-chars-long!")
os.environ.setdefault("CSRF_SECRET", "test-csrf-secret-32-chars-long!!")
os.environ.setdefault("ALLOW_MOCK_WEBHOOKS", "1")
os.environ.setdefault("T2B_TG_NOTIFY", "0")

import state_store

@pytest.fixture(autouse=True)
def setup_test_db(monkeypatch):
    """Automatically redirects user_state database target to temp directory during testing."""
    temp_dir = tempfile.gettempdir()
    test_db = os.path.join(temp_dir, "test_user_state.db")
    
    # Close any pre-existing connection before switching DB_FILE
    state_store.cleanup_connections()
    monkeypatch.setattr(state_store, "DB_FILE", test_db)
    
    # Remove existing db if dirty
    for ext in ["", "-wal", "-shm"]:
        path = test_db + ext
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass

    yield test_db

    # Teardown connection cleanup
    state_store.cleanup_connections()
    for ext in ["", "-wal", "-shm"]:
        path = test_db + ext
        if os.path.exists(path):
            try:
                os.remove(path)
            except Exception:
                pass


@pytest.fixture
def client():
    from app import app
    app.config["TESTING"] = True
    with app.test_client() as c:
        yield c
