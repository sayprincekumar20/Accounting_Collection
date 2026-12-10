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


def test_issue_log_history_is_carried_into_issue_events_once(db):
    from app.models import IssueEvent

    for i in (1, 2):
        land(db, "issue_log", str(i), {
            "issue_id": f"ref-{i}", "issue_kind": "ESCALATION", "ref": f"ref-{i}", "event": "RESOLVED",
            "summary": "handled by AR", "detail": "", "actor": "Ana", "timestamp": "2026-11-20T02:00:00Z",
        })  # fmt: skip
    db.commit()
    out = run_import(db, known_clients={}, dry_run=False)
    assert out["issue_events"] == {"read": 2, "inserted": 2, "duplicates": 0, "skipped": 0}
    again = run_import(db, known_clients={}, dry_run=False)
    assert again["issue_events"]["inserted"] == 0 and again["issue_events"]["duplicates"] == 2
    assert db.scalar(select(func.count()).select_from(IssueEvent)) == 2


def test_old_weekly_remarks_are_carried_in_once(db):
    from app.models import WeeklyRemark

    land(db, "weekly_remarks", "1", {"client_id": CID, "invoice_number": "INV-1", "as_of": "2026-11-23",
                                      "remarks": "NO ACTION THIS WEEK"})  # fmt: skip
    db.commit()
    out = run_import(db, known_clients={}, dry_run=False)
    assert out["weekly_remarks"]["inserted"] == 1
    assert run_import(db, known_clients={}, dry_run=False)["weekly_remarks"]["duplicates"] == 1
    assert db.scalar(select(func.count()).select_from(WeeklyRemark)) == 1


def test_old_approval_batches_are_carried_in_once(db):
    from app.models import ApprovalBatch

    land(db, "approval_batches", "1", {
        "batch_id": "2026-11-12T03:00:00Z|prince", "approved_at": "2026-11-12T03:00:00Z", "approved_by": "prince",
        "source": "dashboard", "client_count": 1, "balance_at_approval": 300, "overdue_at_approval": 300, "note": "",
        "clients_json": '[{"client_id": "ACME___x", "invoices": [["INV-1", 300, "O"]]}]',
    })  # fmt: skip
    land(db, "approval_batches", "2", {"batch_id": "", "approved_at": "bad"})
    db.commit()
    out = run_import(db, known_clients={}, dry_run=False)
    assert out["approval_batches"] == {"read": 2, "inserted": 1, "duplicates": 0, "skipped": 1}
    assert run_import(db, known_clients={}, dry_run=False)["approval_batches"]["duplicates"] == 1
    b = db.scalar(select(ApprovalBatch))
    assert b.approved_by == "prince" and b.clients[0]["invoices"] == [["INV-1", 300, "O"]]
