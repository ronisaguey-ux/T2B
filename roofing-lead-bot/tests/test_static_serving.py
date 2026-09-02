"""Static frontend serving tests: landing, directory-index resolution, traversal guard."""
import os

import pytest

from app import FRONTEND_DIR, app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture(autouse=True)
def _frontend_available():
    if not os.path.isfile(os.path.join(FRONTEND_DIR, "index.html")):
        pytest.skip(f"frontend not present at {FRONTEND_DIR}")


def test_landing_served(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"<html" in res.data.lower()


def test_directory_url_serves_index_html(client):
    """/app/ maps to the app directory — must serve frontend/app/index.html, not 404."""
    res = client.get("/app/")
    assert res.status_code == 200
    assert b"<html" in res.data.lower()


def test_directory_url_without_slash_serves_index(client):
    res = client.get("/app")
    assert res.status_code == 200


def test_missing_file_404(client):
    res = client.get("/nonexistent-xyz.html")
    assert res.status_code == 404


def test_traversal_blocked(client):
    res = client.get("/../config.py")
    assert res.status_code == 404
