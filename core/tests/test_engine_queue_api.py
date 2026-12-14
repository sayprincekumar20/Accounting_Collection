"""Queue API: build (dry-run or real), list the queue, list the contacts to fix."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.models import (
    Approval,
    CrmAccount,
    CrmContact,
    FeatureSwitch,
    InventoryCustomer,
    Invoice,
    ReminderQueue,
)

H = {"x-api-key": "test-key", "x-acting-user": "Prince"}


def seed(db):
    db.add(
        CrmAccount(
            zoho_id="p", name="Famous Group", name_key="famous group", account_level="Parent", owner_name="C"
        )
    )
    db.add(
        CrmContact(
            id="k1", account_id="p", full_name="Pearl", mobile="0917 111 2222", email="a@f.ph",
            contact_of=["Accounting"], is_primary=True,
        )
    )  # fmt: skip
    db.add(
        CrmAccount(
            zoho_id="b0", name="Branch 0", name_key="branch 0", account_level="Branch",
            parent_account="Famous Group", parent_account_id="p", bill_to_parent=True, owner_name="C",
        )
    )  # fmt: skip
    db.add(InventoryCustomer(customer_id="c0", zcrm_account_id="b0", contact_name="Branch 0"))
    db.add(
        Invoice(
            invoice_id="i0", invoice_number="INV-0", customer_id="c0", customer_name="Branch 0", status="overdue",
            invoice_date="2026-10-01", due_date="2026-11-01", total=1000, balance=1000, salesperson_name="C", raw={},
        )
    )  # fmt: skip
    db.add(
        Approval(
            company_key="famous group",
            client_id="FAMOUS GROUP___x",
            client_name="Famous Group",
            approved=True,
            approved_by="AR",
            approved_at=datetime.now(UTC),
        )
    )
    db.commit()


def set_mode(db, mode):
    db.get(FeatureSwitch, "wave4.reminders").mode = mode
    db.commit()


def test_a_real_build_is_refused_while_the_engine_is_still_on_n8n(client, db):
    seed(db)
    r = client.post("/v1/engine/cycles/build", headers=H, json={"dry_run": False})
    assert r.status_code == 409
    assert db.scalars(select(ReminderQueue)).all() == []


def test_a_dry_run_works_in_any_mode_and_writes_nothing(client, db):
    seed(db)
    r = client.post("/v1/engine/cycles/build", headers=H, json={"dry_run": True})
    assert r.status_code == 200 and r.json()["dry_run"] is True and r.json()["rows_created"] >= 1
    assert db.scalars(select(ReminderQueue)).all() == []


def test_in_shadow_mode_a_build_fills_the_queue_and_the_list_filters(client, db):
    seed(db)
    set_mode(db, "shadow")
    assert client.post("/v1/engine/cycles/build", headers=H, json={"dry_run": False}).status_code == 200
    rows = client.get("/v1/engine/queue", headers=H).json()["rows"]
    assert {r["kind"] for r in rows} == {"TEXT", "CALL"} and all(r["shadow"] for r in rows)
    assert rows[0]["payer"] == "Famous Group" and rows[0]["invoice_count"] == 1
    calls = client.get("/v1/engine/queue?kind=CALL", headers=H).json()["rows"]
    assert [r["kind"] for r in calls] == ["CALL"]
    assert client.get("/v1/engine/queue?status=SKIPPED", headers=H).json()["rows"] == []
    assert len(client.get("/v1/engine/queue?q=famous", headers=H).json()["rows"]) == 2
    assert client.get("/v1/engine/queue?q=zzz", headers=H).json()["rows"] == []


def test_contacts_to_fix_lists_payers_nobody_can_reach(client, db):
    seed(db)
    db.add(
        CrmAccount(
            zoho_id="l", name="Lonely Co", name_key="lonely co", account_level="Standalone", owner_name="C"
        )
    )
    db.add(InventoryCustomer(customer_id="cl", zcrm_account_id="l", contact_name="Lonely"))
    db.add(
        Invoice(
            invoice_id="il", invoice_number="INV-L", customer_id="cl", customer_name="Lonely Co", status="overdue",
            invoice_date="2026-10-01", due_date="2026-11-01", total=10, balance=10, salesperson_name="C", raw={},
        )
    )  # fmt: skip
    db.commit()
    fix = client.get("/v1/engine/contacts-to-fix", headers=H).json()["items"]
    assert ("NO_CONTACT", "Lonely Co") in {(i["code"], i["payer_name"]) for i in fix}
    assert db.scalars(select(ReminderQueue)).all() == []


def test_preview_shows_the_exact_text_and_statement_name_without_sending(client, db):
    seed(db)
    set_mode(db, "shadow")
    client.post("/v1/engine/cycles/build", headers=H, json={"dry_run": False})
    text_row = next(r for r in client.get("/v1/engine/queue?kind=TEXT", headers=H).json()["rows"])
    p = client.get(f"/v1/engine/queue/{text_row['id']}/preview", headers=H).json()
    # email first (the client has an email and a mobile): every invoice line, and it says the PDF is attached
    assert (
        p["channel"] == "email" and "Branch Name : Branch 0" in p["text"] and "attached as a PDF" in p["text"]
    )
    assert p["statement_filename"].startswith("(Branch 0) Famous Group - Statement - 20")
    assert client.get("/v1/engine/queue/999999/preview", headers=H).status_code == 404
    call_row = next(r for r in client.get("/v1/engine/queue?kind=CALL", headers=H).json()["rows"])
    assert client.get(f"/v1/engine/queue/{call_row['id']}/preview", headers=H).json()["text"] is None


def test_the_log_of_a_row_lists_every_event_and_attempt_and_receipts_update_it(client, db):
    from app.config import Settings
    from app.engine.delivery import DryRunTransport, deliver_text

    seed(db)
    set_mode(db, "shadow")
    client.post("/v1/engine/cycles/build", headers=H, json={"dry_run": False})
    text_row = db.scalars(select(ReminderQueue).where(ReminderQueue.kind == "TEXT")).one()
    text_row.status = "PROCESSING"
    db.commit()
    deliver_text(db, text_row, Settings(), datetime.now(UTC), DryRunTransport())
    log = client.get(f"/v1/engine/queue/{text_row.id}/log", headers=H).json()
    assert [e["event"] for e in log["events"]][-1] == "DRY_RUN_SENT"
    assert log["attempts"][0]["outcome"] == "DRY_RUN" and log["attempts"][0]["dry_run"] is True
    assert client.get("/v1/engine/queue/999999/log", headers=H).status_code == 404
    r = client.post(
        "/v1/engine/receipts", headers=H, json={"provider_message_id": "nope", "status": "delivered"}
    )
    assert r.json() == {"result": "UNKNOWN_MESSAGE"}
    mid = log["attempts"][0]["provider_message_id"]
    assert client.post(
        "/v1/engine/receipts", headers=H, json={"provider_message_id": mid, "status": "delivered"}
    ).json() == {"result": "DELIVERED"}
    assert (
        client.post(
            "/v1/engine/receipts", headers=H, json={"provider_message_id": mid, "status": "bogus"}
        ).status_code
        == 422
    )
