"""The lead marketplace and the sales funnel.

Two capabilities the product could not do before:

* A website lead is written with no `tenant_id`, and every lead endpoint filtered on
  `tenant_id = ? OR contractor_id = ?` — so a submitted lead was invisible to every
  contractor and could not be listed, opened or claimed by anyone. There was no
  marketplace route at all.

* The reply asked a fixed next question regardless of what the customer had already
  said, so someone who sent everything in one message was still interrogated. The
  funnel asks only what is missing and closes when the job is known.
"""
import json

import pytest

import state_store
from app import app
from security.sessions import create_session_token


@pytest.fixture
def client():
    app.config["TESTING"] = True
    with app.test_client() as client:
        yield client


@pytest.fixture
def two_contractors():
    ids = ("ct_mk_a", "ct_mk_b")
    conn = state_store._get_conn()
    for cid in ids:
        conn.execute(
            "INSERT OR REPLACE INTO contractor_account (contractor_id, email, credit_balance, business_name) "
            "VALUES (?, ?, 5, 'Roofing')",
            (cid, f"{cid}@test.com"),
        )
    conn.commit()
    yield ids
    conn = state_store._get_conn()
    conn.execute("DELETE FROM contractor_account WHERE contractor_id IN (?, ?)", ids)
    conn.commit()


def _auth(cid):
    token = create_session_token({"contractor_id": cid, "email": f"{cid}@test.com"})
    return {"Authorization": f"Bearer {token}"}


def _make_unassigned_lead(lead_id="lead_mk_1"):
    conn = state_store._get_conn()
    conn.execute(
        "INSERT OR REPLACE INTO lead (lead_id, tenant_id, contractor_id, vertical, lead_data, "
        "quality_score, status, price_tier, phone_e164, is_unlocked) "
        "VALUES (?, NULL, NULL, 'roofing', ?, 53.0, 'new', 'standard', '+14155552671', 0)",
        (lead_id, json.dumps({"issue": "storm damage", "roof_size": "2000", "zip": "33139",
                              "phone": "+14155552671"})),
    )
    conn.commit()
    return lead_id


def test_available_lists_unassigned_leads_without_contact_details(client, two_contractors):
    lead_id = _make_unassigned_lead("lead_mk_avail")
    res = client.get("/api/leads/available", headers=_auth(two_contractors[0]))
    assert res.status_code == 200
    body = res.get_json()
    ids = [l["lead_id"] for l in body["leads"]]
    assert lead_id in ids, "an unassigned lead was invisible to contractors"
    entry = next(l for l in body["leads"] if l["lead_id"] == lead_id)
    assert "phone" not in entry, "the phone number was exposed before purchase"


def test_first_contractor_claims_and_the_second_is_refused(client, two_contractors):
    lead_id = _make_unassigned_lead("lead_mk_race")
    a, b = two_contractors

    first = client.post(f"/api/leads/{lead_id}/unlock", headers=_auth(a))
    assert first.status_code == 200, first.get_json()
    assert first.get_json()["lead"]["phone"] == "+14155552671", "the buyer did not receive the contact"

    second = client.post(f"/api/leads/{lead_id}/unlock", headers=_auth(b))
    assert second.status_code == 409
    assert second.get_json()["code"] == "LEAD_ALREADY_CLAIMED"


def test_claiming_charges_exactly_one_credit(client, two_contractors):
    lead_id = _make_unassigned_lead("lead_mk_credit")
    a = two_contractors[0]
    conn = state_store._get_conn()
    before = conn.execute("SELECT credit_balance FROM contractor_account WHERE contractor_id = ?", (a,)).fetchone()[0]

    client.post(f"/api/leads/{lead_id}/unlock", headers=_auth(a))
    after = conn.execute("SELECT credit_balance FROM contractor_account WHERE contractor_id = ?", (a,)).fetchone()[0]
    assert after == before - 1

    # A refused second attempt must not charge again.
    b = two_contractors[1]
    client.post(f"/api/leads/{lead_id}/unlock", headers=_auth(b))
    b_balance = conn.execute("SELECT credit_balance FROM contractor_account WHERE contractor_id = ?", (b,)).fetchone()[0]
    assert b_balance == 5, "the losing contractor was charged for a lead they did not get"


def test_the_claimed_lead_is_owned_by_exactly_one_contractor(client, two_contractors):
    lead_id = _make_unassigned_lead("lead_mk_owner")
    a = two_contractors[0]
    client.post(f"/api/leads/{lead_id}/unlock", headers=_auth(a))
    row = state_store._get_conn().execute(
        "SELECT tenant_id, contractor_id, is_unlocked FROM lead WHERE lead_id = ?", (lead_id,)
    ).fetchone()
    assert row[0] == a and row[1] == a and row[2] == 1


# ── the funnel ────────────────────────────────────────────────────────────────

class _Slot:
    def __init__(self, value):
        self.value = value


class _Extraction:
    def __init__(self, **kw):
        for k, v in kw.items():
            setattr(self, k, _Slot(v))


def test_one_shot_submission_goes_straight_to_the_close():
    """Everything supplied in one message must NOT be answered with more questions."""
    from sales_funnel import build_funnel_reply

    ext = _Extraction(damage_type="leak", sqft=2200, roof_age=15, leak_now=False)
    reply = build_funnel_reply(ext, intent="leak")
    assert "estimator" in reply.lower() or "visit" in reply.lower()
    assert "?" in reply, "the close should ask for the appointment"
    assert "square feet" not in reply, "it re-asked a question the customer had answered"


def test_a_missing_slot_is_asked_for_exactly_once():
    from sales_funnel import build_funnel_reply, missing_slots

    ext = _Extraction(damage_type="leak")
    assert "sqft" in missing_slots(ext)
    reply = build_funnel_reply(ext, intent="leak")
    assert reply.count("?") == 1, "the funnel asked more than one question in a message"


def test_an_emergency_is_acknowledged_as_one():
    from sales_funnel import build_funnel_reply

    ext = _Extraction(damage_type="leak", leak_now=True)
    reply = build_funnel_reply(ext, intent="emergency")
    assert "emergency" in reply.lower() or "standby" in reply.lower()


def test_funnel_state_reports_the_stage():
    from sales_funnel import funnel_state

    assert funnel_state(_Extraction(damage_type="leak", sqft=2000))["stage"] == "close"
    assert funnel_state(_Extraction(damage_type="leak"))["stage"] == "capture"


def test_the_script_is_in_the_conversation_system_prompt():
    """The funnel must be the assistant's instructions, not a comment nobody reads."""
    import ai_conversation

    prompt = ai_conversation._build_system_prompt()
    assert "one step at a time" in prompt
    assert "Never stack questions" in prompt
