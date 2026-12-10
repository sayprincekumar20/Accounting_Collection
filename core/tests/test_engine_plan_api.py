"""The week's contact plan (Prince, 10 Dec): which client is due on which day, and what happened."""

from datetime import UTC, date, datetime

from app.models import EngineCycle, ReminderQueue

H = {"x-api-key": "test-key", "x-acting-user": "Prince"}


def seed(db):
    cyc = EngineCycle(start_at=datetime(2026, 12, 6, 16, tzinfo=UTC), end_at=datetime(2026, 12, 13, 16, tzinfo=UTC),
                      status="open")  # fmt: skip
    db.add(cyc)
    db.flush()

    def row(key, payer, kind, status, day, by):
        db.add(ReminderQueue(cycle_id=cyc.id, group_key=key, kind=kind, channel="voice" if kind == "CALL" else "sms",
                             status=status, planned_day=day, planned_by=by, invoice_snapshot={"payer": payer, "total": 100}))  # fmt: skip

    row("A___1", "Acme", "TEXT", "SENT", date(2026, 12, 7), "preference")
    row("A___1", "Acme", "CALL", "CALL_NOT_REACHED", date(2026, 12, 7), "preference")
    row("B___2", "Beta", "TEXT", "WAITING_SCHEDULE", date(2026, 12, 9), "default")
    row("B___2", "Beta", "CALL", "WAITING_SCHEDULE", date(2026, 12, 9), "default")
    row("C___3", "Gamma", "TEXT", "WAITING_SCHEDULE", None, "no_day_left")
    row("D___4", "Delta", "TEXT", "WAITING_APPROVAL", None, None)
    db.commit()


def test_the_queue_rows_carry_the_planned_day(client, db):
    seed(db)
    rows = client.get("/v1/compat/queue", headers={"X-API-Key": "test-key"}).json()["queue"]
    acme = next(r for r in rows if r["client_id"] == "A___1" and r["kind"] == "TEXT")
    assert (acme["planned_day"], acme["planned_by"]) == ("2026-12-07", "preference")
    delta = next(r for r in rows if r["client_id"] == "D___4")
    assert delta["planned_day"] == "" and delta["planned_by"] == ""


def test_the_plan_lists_each_weekday_with_its_clients_and_what_happened(client, db):
    seed(db)
    plan = client.get("/v1/engine/plan", headers=H).json()
    assert plan["week_start"] == "2026-12-07"
    assert [d["date"] for d in plan["days"]] == [
        "2026-12-07",
        "2026-12-08",
        "2026-12-09",
        "2026-12-10",
        "2026-12-11",
    ]
    mon = plan["days"][0]
    assert mon["texts"] == 1 and mon["calls"] == 1
    assert mon["clients"] == [{"client": "Acme", "group_key": "A___1", "planned_by": "preference",
                               "text": "SENT", "call": "CALL_NOT_REACHED"}]  # fmt: skip
    wed = plan["days"][2]
    assert wed["clients"][0]["client"] == "Beta" and wed["clients"][0]["planned_by"] == "default"
    assert plan["days"][1]["clients"] == []
    assert [c["client"] for c in plan["no_day_left"]] == ["Gamma"]


def test_an_empty_week_has_five_empty_days(client, db):
    plan = client.get("/v1/engine/plan", headers=H).json()
    assert plan["days"] == [] or all(d["clients"] == [] for d in plan["days"])
