from datetime import date

from sqlalchemy import func, select

from app.models import ClientMessage, Escalation, N8nRow, Promise
from app.tools.import_n8n_history import run_import

CID = "ACME___a@x.ph"


def land(db, table, key, data):
    db.add(N8nRow(table_name=table, row_key=key, data=data))


def seed(db):
    land(
        db,
        "conversations",
        "1",
        {
            "turn_id": "t1",
            "client_id": CID,
            "client_name": "ACME",
            "channel": "email",
            "direction": "inbound",
            "message_text": "we will pay Friday",
            "timestamp": "2026-11-20T02:00:00.000Z",
        },
    )
    land(
        db,
        "conversations",
        "2",
        {
            "turn_id": "t2",
            "client_id": "UNKNOWN___z",
            "channel": "sms",
            "direction": "outbound",
            "message_text": "x",
            "timestamp": "2026-11-20T02:00:00Z",
        },
    )
    land(
        db,
        "promise_history",
        "1",
        {
            "entry_id": "p1",
            "client_id": CID,
            "channel": "email",
            "promise_date": "2026-11-27T00:00:00+08:00",
            "reason": "payment_promise",
            "timestamp": "2026-11-20T02:01:00Z",
        },
    )
    land(
        db,
        "escalations",
        "1",
        {
            "entry_id": "e1",
            "ref": "ACME-20261120-020200",
            "client_id": CID,
            "client_name": "ACME",
            "channel": "email",
            "reason": "dispute",
            "message": "five sections",
            "status": "handled",
            "handled_by": "Ana",
            "timestamp": "2026-11-20T02:02:00Z",
        },
    )
    db.commit()


def test_import_inserts_and_maps(db):
    seed(db)
    out = run_import(db, known_clients={CID: "ACME"})
    assert out["messages"] == {"read": 2, "inserted": 1, "duplicates": 0, "skipped": 1}
    assert out["promises"]["inserted"] == 1 and out["escalations"]["inserted"] == 1
    m = db.scalar(select(ClientMessage))
    assert m.direction == "in" and m.source == "n8n_import" and m.external_id == "n8n-conversations-t1"
    assert db.scalar(select(Promise.promise_date)) == date(2026, 11, 27)
    e = db.scalar(select(Escalation))
    assert e.status == "resolved" and e.assigned_to == "Ana" and e.ref == "ACME-20261120-020200"


def test_second_run_adds_nothing(db):
    seed(db)
    run_import(db, known_clients={CID: "ACME"})
    out = run_import(db, known_clients={CID: "ACME"})
    assert out["messages"]["inserted"] == 0 and out["messages"]["duplicates"] == 1
    assert out["promises"]["duplicates"] == 1 and out["escalations"]["duplicates"] == 1
    assert db.scalar(select(func.count()).select_from(ClientMessage)) == 1


def test_dry_run_writes_nothing(db):
    seed(db)
    out = run_import(db, known_clients={CID: "ACME"}, dry_run=True)
    assert out["messages"]["inserted"] == 1
    assert db.scalar(select(func.count()).select_from(ClientMessage)) == 0
    assert db.scalar(select(func.count()).select_from(Promise)) == 0
