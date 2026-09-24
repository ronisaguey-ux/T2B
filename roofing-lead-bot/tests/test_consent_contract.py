"""CONV-03 — consent must be reachable and recorded, and the shipped UI must
honour the /api/consent contract.

The consent endpoint requires a `checkbox` field: it accepts {phone, checkbox}
and rejects its absence. The orphaned sms_optin.js sent {phone, consent_type:
'marketing_sms'} — no checkbox — so any consent it captured was silently
discarded with a 400. The canonical surface is step 1's intake form
(consumer.html / consumer.js), which sends the consent checkbox to
/api/leads/intake; sms_optin.js is deleted and sms_optin.html stays as the
static policy page.

Test 2 fails while any shipped script posts to /api/consent without a checkbox
field — i.e. against the pre-fix sms_optin.js.
"""
import glob
import os

import pytest

import state_store
from app import app


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


def _cleanup_consent(phone: str):
    conn = state_store._get_conn()
    conn.execute("DELETE FROM consent_record WHERE phone = ?", (phone,))
    conn.commit()


def test_consent_accepts_checkbox_and_rejects_absence(client):
    phone = "+15125550198"
    try:
        # With the checkbox field: accepted (200) and a record is written.
        res = client.post("/api/consent", json={"phone": phone, "checkbox": True})
        assert res.status_code == 200, res.get_json()
        assert res.get_json().get("status") == "success"

        conn = state_store._get_conn()
        row = conn.execute(
            "SELECT 1 FROM consent_record WHERE phone = ?", (phone,)
        ).fetchone()
        assert row is not None, "a consent_record row must exist after a 200"

        # Without the checkbox field: rejected (400), and no record is written.
        res2 = client.post("/api/consent", json={"phone": "+15125550199"})
        assert res2.status_code == 400, res2.get_json()
        assert res2.get_json().get("missing_element") == "checkbox"
    finally:
        _cleanup_consent(phone)


def test_no_shipped_ui_sends_consent_without_checkbox():
    """CONV-03: every shipped frontend script that posts to /api/consent must
    send the checkbox field. The orphaned sms_optin.js sent consent_type
    instead, so consent was collected and discarded. It must not exist."""
    repo_root = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
    js_files = glob.glob(os.path.join(repo_root, "frontend", "**", "*.js"), recursive=True)

    offenders = []
    for f in js_files:
        text = open(f, encoding="utf-8", errors="ignore").read()
        if "/api/consent" in text and "checkbox" not in text:
            offenders.append(f)

    assert offenders == [], (
        "shipped UI posts to /api/consent without a checkbox field (consent would be "
        f"discarded): {offenders}"
    )


def test_invalid_phone_400_leaks_no_raw_exception(client):
    """LENS-2 fix: the parse-failure branch must not return `details: str(e)`.

    A raw exception string from `phonenumbers` used to reach the browser here,
    the only backend payload of that shape in the app. The sibling intake route
    wraps the same parse cleanly, so this asserts parity.
    """
    for junk in ("not-a-phone", "123", "+0"):
        res = client.post('/api/consent', json={"phone": junk, "checkbox": True})
        assert res.status_code == 400, (junk, res.status_code, res.get_json())
        body = res.get_json()
        assert "details" not in body, (junk, body)
        assert body.get("missing_element") == "phone_format", (junk, body)
