import pytest
import json
from app import app
from api.leads import mask_phone, mask_email, mask_name
from state_store import _get_conn
from security.sessions import create_session_token


@pytest.fixture
def auth_client():
    app.config["TESTING"] = True
    conn = _get_conn()
    # Seed contractor and test leads
    contractor_id = "test_contractor_leads"
    with conn:
        conn.execute(
            """INSERT OR REPLACE INTO contractor_account 
               (contractor_id, email, password_hash, phone, business_name, credit_balance)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (contractor_id, "leadtest@t2b.com", "hash", "+13055551111", "Lead Test Co", 2)
        )
        # 1 locked lead, 1 unlocked lead
        conn.execute(
            """INSERT OR REPLACE INTO lead 
               (lead_id, tenant_id, vertical, lead_data, quality_score, status, price_tier, is_unlocked)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            ("locked_001", contractor_id, "roofing", json.dumps({
                "company": "Skyline Towers", "contact": "Alice Walker",
                "phone": "+19545551234", "email": "alice@skyline.org", "service": "Roof inspection"
            }), 0.90, "qualified", "premium", 0)
        )
        conn.execute(
            """INSERT OR REPLACE INTO lead 
               (lead_id, tenant_id, vertical, lead_data, quality_score, status, price_tier, is_unlocked)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?)""",
            ("unlocked_002", contractor_id, "roofing", json.dumps({
                "company": "Harbor View Condos", "contact": "Bob Smith",
                "phone": "+13055559876", "email": "bob@harborview.com", "service": "Leak repair"
            }), 0.85, "qualified", "standard", 1)
        )

    token = create_session_token({"contractor_id": contractor_id, "tenant_id": contractor_id})
    from security.csrf import issue_csrf_token
    csrf_token = issue_csrf_token()
    with app.test_client() as client:
        client.set_cookie("t2b_session", token)
        client.set_cookie("t2b_csrf", csrf_token)
        client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf_token
        yield client, contractor_id


def test_masking_functions():
    p = mask_phone("+19545551234")
    assert "•••" in p and p.endswith("234")

    e = mask_email("alice@skyline.org")
    assert "•••" in e and e.startswith("a")

    n = mask_name("Alice Walker")
    assert n == "A. Walker"


def test_leads_paywall_and_teaser(auth_client):
    client, contractor_id = auth_client

    # 1. Get locked lead: should be masked
    res = client.get("/api/leads/locked_001")
    assert res.status_code == 200
    data = res.get_json()
    assert data["is_unlocked"] is False
    assert "•••" in data["phone"]
    assert "•••" in data["email"]

    # 2. Get unlocked lead: full data exposed
    res2 = client.get("/api/leads/unlocked_002")
    assert res2.status_code == 200
    data2 = res2.get_json()
    assert data2["is_unlocked"] is True
    assert data2["phone"] == "+13055559876"


def test_lead_atomic_unlock(auth_client):
    client, contractor_id = auth_client

    # Unlock locked lead
    res = client.post("/api/leads/locked_001/unlock")
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["lead"]["is_unlocked"] is True
    assert data["lead"]["phone"] == "+19545551234"

    # Verify credit balance decremented
    conn = _get_conn()
    balance = conn.execute("SELECT credit_balance FROM contractor_account WHERE contractor_id = ?", (contractor_id,)).fetchone()[0]
    assert balance == 1  # was 2, decremented by 1


def test_lead_dispute_refund(auth_client):
    client, contractor_id = auth_client

    # Dispute unlocked lead
    res = client.post("/api/leads/unlocked_002/dispute", json={"reason": "wrong_number"})
    assert res.status_code == 200
    data = res.get_json()
    assert data["success"] is True
    assert data["status"] == "disputed"

    # Verify credit balance incremented
    conn = _get_conn()
    balance = conn.execute("SELECT credit_balance FROM contractor_account WHERE contractor_id = ?", (contractor_id,)).fetchone()[0]
    assert balance == 3  # was 2, refunded 1 credit

    # Verify is_unlocked was revoked to 0
    is_unlocked = conn.execute("SELECT is_unlocked FROM lead WHERE lead_id = 'unlocked_002'").fetchone()[0]
    assert is_unlocked == 0

    # Verify attempting to unlock a disputed lead returns 409
    res_reunlock = client.post("/api/leads/unlocked_002/unlock")
    assert res_reunlock.status_code == 409


def test_export_downloads_only_unlocked_leads(auth_client):
    """The export endpoint delivers a real file, and only the leads the
    contractor has paid to unlock — a locked lead stays masked and is excluded."""
    client, contractor_id = auth_client

    res = client.get("/api/leads/export?format=csv")
    assert res.status_code == 200
    assert res.mimetype == "text/csv"
    assert "attachment" in res.headers.get("Content-Disposition", "")

    body = res.data.decode("utf-8-sig")
    assert "Harbor View Condos" in body, "unlocked lead must be present"
    assert "Bob" in body and "Smith" in body  # contact name split into first/last
    assert "bob@harborview.com" in body
    assert "Skyline Towers" not in body, "locked lead must NOT leak into export"
    assert "Alice Walker" not in body


def test_export_xlsx_is_a_spreadsheet(auth_client):
    client, contractor_id = auth_client
    res = client.get("/api/leads/export?format=xlsx")
    assert res.status_code == 200
    assert res.mimetype.startswith("application/vnd.openxmlformats")
    assert res.data[:2] == b"PK", "xlsx must be a ZIP archive"


def test_export_rejects_unknown_format(auth_client):
    client, contractor_id = auth_client
    res = client.get("/api/leads/export?format=pdf")
    assert res.status_code == 400
    assert "unsupported format" in res.get_json()["error"].lower()
