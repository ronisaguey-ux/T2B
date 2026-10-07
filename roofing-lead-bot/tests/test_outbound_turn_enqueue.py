"""The deep-pipeline turn must actually be enqueued.

This is the highest-consequence bug the readiness audit found, and the reason the
suite stayed green while production was dead.

A live database created by an earlier revision declared `body TEXT NOT NULL` with
no default. `CREATE TABLE IF NOT EXISTS` cannot alter an existing table, so the
constraint survived the schema fix, and `enqueue_inbound_turn` inserted the Layer-3
turn with `INSERT OR IGNORE` and no `body` — which turns the NOT NULL violation
into a SILENT no-op. No exception, no row. The Layer-2 ack still went out, so a
lead received one canned message and then nothing. Measured on the live database:
350 of 350 rows were acks and ZERO were turns.

Every test passed because a fresh test database never had the constraint. So these
tests build the OLD schema on purpose — that is the whole point. A test against a
fresh table cannot fail this way.
"""
import sqlite3

import pytest

import state_store


def _make_legacy_db(path):
    """A database exactly as an older revision created it: body NOT NULL, no default."""
    conn = sqlite3.connect(path)
    conn.execute(
        "CREATE TABLE outbound_messages ("
        "  id INTEGER PRIMARY KEY AUTOINCREMENT, user_number TEXT NOT NULL, body TEXT NOT NULL,"
        "  created_at TEXT DEFAULT (datetime('now')), sent_at TEXT, status TEXT DEFAULT 'pending',"
        "  retry_count INTEGER DEFAULT 0, error_message TEXT, turn_id TEXT, channel TEXT DEFAULT 'sms',"
        "  incoming_msg TEXT, started_at REAL, worker_pid INTEGER)"
    )
    # A pre-existing row, so we can prove the migration carries data across.
    conn.execute("INSERT INTO outbound_messages (user_number, body, status) VALUES ('+15550000001', 'old ack', 'sent')")
    conn.commit()
    conn.close()


@pytest.fixture
def legacy_db(monkeypatch, tmp_path):
    path = str(tmp_path / "legacy_user_state.db")
    _make_legacy_db(path)
    state_store.cleanup_connections()
    monkeypatch.setattr(state_store, "DB_FILE", path)
    yield path
    state_store.cleanup_connections()


def test_legacy_not_null_on_body_is_migrated_without_losing_rows(legacy_db):
    conn = state_store._get_conn()
    schema = conn.execute("SELECT sql FROM sqlite_master WHERE name='outbound_messages'").fetchone()[0]
    assert "body TEXT NOT NULL" not in schema, "the NOT NULL constraint is still there"
    # The pre-existing row must survive the rebuild.
    assert conn.execute("SELECT COUNT(*) FROM outbound_messages").fetchone()[0] == 1
    assert conn.execute("SELECT body FROM outbound_messages").fetchone()[0] == "old ack"


def test_enqueue_creates_a_turn_row_on_the_legacy_schema(legacy_db):
    """The regression: this silently did nothing before the fix."""
    from worker import enqueue_inbound_turn

    turn_id = enqueue_inbound_turn("sms", "+15550000002", "my roof is leaking")
    conn = state_store._get_conn()
    row = conn.execute(
        "SELECT status, incoming_msg FROM outbound_messages WHERE turn_id = ?", (turn_id,)
    ).fetchone()
    assert row is not None, "the turn was not enqueued — the reply would never be sent"
    assert row[0] == "pending"
    assert row[1] == "my roof is leaking"


def test_enqueue_raises_rather_than_reporting_a_phantom_turn(legacy_db, monkeypatch):
    """A silent INSERT OR IGNORE must never be reported as success.

    If a future schema change reintroduces a constraint that drops the row, the
    caller has to hear about it — otherwise a lead is told a reply is coming and
    none is.
    """
    import worker

    conn = state_store._get_conn()
    # Force the insert to be ignored by removing the table's ability to accept the row.
    monkeypatch.setattr(
        worker, "_get_conn", lambda: _RefusingConn(conn), raising=False
    )
    with pytest.raises(RuntimeError):
        worker.enqueue_inbound_turn("sms", "+15550000003", "hello")


class _RefusingConn:
    """Wraps a connection so the turn INSERT is silently dropped, like NOT NULL was."""

    def __init__(self, real):
        self._real = real

    def execute(self, sql, params=()):
        if "INSERT OR IGNORE INTO outbound_messages" in sql and "'pending'" in sql:
            return self._real.execute("SELECT 1")  # pretend, insert nothing
        return self._real.execute(sql, params)

    def __enter__(self):
        return self._real.__enter__()

    def __exit__(self, *a):
        return self._real.__exit__(*a)

    def __getattr__(self, name):
        return getattr(self._real, name)
