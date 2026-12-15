"""The queue builder: approvals, rules and schedule decide each group's status; rows are frozen once handled."""

from datetime import UTC, date, datetime

import pytest
from sqlalchemy import select

from app.config import Settings
from app.engine.queue_builder import build_cycle
from app.models import (
    Approval,
    CrmAccount,
    CrmContact,
    Escalation,
    InventoryCustomer,
    Invoice,
    Promise,
    ReminderEvent,
    ReminderQueue,
    SalesTeamMember,
)

NOW = datetime(
    2026, 12, 9, 5, 0, tzinfo=UTC
)  # Wednesday 13:00 Manila; the week started Monday Dec 7 (Sun 16:00 UTC)
S = Settings()


def seed(db, branches=1, approve=True, owner="CARLA", schedule=None, extra_invoice=False):
    db.add(
        CrmAccount(
            zoho_id="p",
            name="Famous Group",
            name_key="famous group",
            account_level="Parent",
            owner_name=owner,
            collection_schedule=schedule or [],
        )
    )
    db.add(
        CrmContact(
            id="k1",
            account_id="p",
            full_name="Pearl",
            mobile="0917 111 2222",
            email="ar@famous.ph",
            contact_of=["Accounting"],
            is_primary=True,
        )
    )
    for n in range(branches):
        db.add(
            CrmAccount(
                zoho_id=f"b{n}",
                name=f"Branch {n}",
                name_key=f"branch {n}",
                account_level="Branch",
                parent_account="Famous Group",
                parent_account_id="p",
                bill_to_parent=True,
                owner_name=owner,
            )
        )
        db.add(InventoryCustomer(customer_id=f"c{n}", zcrm_account_id=f"b{n}", contact_name=f"Branch {n}"))
        db.add(
            Invoice(
                invoice_id=f"i{n}",
                invoice_number=f"INV-{n}",
                customer_id=f"c{n}",
                customer_name=f"Branch {n}",
                status="overdue",
                invoice_date="2026-10-01",
                due_date="2026-11-01",
                total=1000,
                balance=1000,
                salesperson_name="CARLA",
                raw={},
            )
        )
    if extra_invoice:
        db.add(
            Invoice(
                invoice_id="ix",
                invoice_number="INV-X",
                customer_id="c0",
                customer_name="Branch 0",
                status="overdue",
                invoice_date="2026-10-02",
                due_date="2026-11-02",
                total=500,
                balance=500,
                salesperson_name="CARLA",
                raw={},
            )
        )
    if approve:
        db.add(
            Approval(
                company_key="famous group",
                client_id="FAMOUS GROUP___x",
                client_name="Famous Group",
                approved=True,
                approved_by="AR",
                approved_at=datetime(2026, 12, 9, 1, 0, tzinfo=UTC),
                excluded_invoices=[],
                invoice_plan={},
            )
        )
    db.commit()


def rows(db):
    db.expire_all()
    return {(r.kind, r.status): r for r in db.scalars(select(ReminderQueue))}


def build(db, **kw):
    return build_cycle(db, S, NOW, shadow=kw.pop("shadow", True), dry_run=kw.pop("dry_run", False))


def test_an_approved_group_is_pending_with_a_text_and_a_call_and_only_approved_invoices(db):
    seed(db, branches=2, extra_invoice=True)
    a = db.get(Approval, "famous group")
    a.excluded_invoices = ["INV-X"]
    db.commit()
    out = build(db)
    got = rows(db)
    assert set(got) == {("TEXT", "PENDING"), ("CALL", "PENDING")} and out["groups"] == 1
    text = got[("TEXT", "PENDING")]
    assert text.group_key == "FAMOUS GROUP___639171112222" and text.channel == "email" and text.shadow is True
    assert sorted(i["number"] for i in text.invoice_snapshot["invoices"]) == ["INV-0", "INV-1"]
    assert got[("CALL", "PENDING")].channel == "voice"
    assert text.invoice_snapshot["overdue_total"] == 2000.0


def test_an_approval_from_last_week_does_not_count(db):
    seed(db)
    a = db.get(Approval, "famous group")
    a.approved_at = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)  # Friday Dec 4 23:00 Manila: last week
    db.commit()
    build(db)
    assert {k[1] for k in rows(db)} == {"WAITING_APPROVAL"}


def test_an_approval_made_on_the_weekend_before_counts_for_this_week(db):
    seed(db)
    a = db.get(Approval, "famous group")
    a.approved_at = datetime(2026, 12, 5, 2, 0, tzinfo=UTC)  # Saturday Dec 5 10:00 Manila
    db.commit()
    build(db)
    assert {k[1] for k in rows(db)} == {"PENDING"}


def test_no_approval_means_waiting_for_approval_with_nothing_frozen(db):
    seed(db, approve=False)
    build(db)
    r = rows(db)[("TEXT", "WAITING_APPROVAL")]
    assert r.invoice_snapshot == {} and r.reason_code == "NO_APPROVAL"


@pytest.mark.parametrize(
    "branches, owner, extra, want",
    [(5, "CARLA", None, "PDF_ONLY"), (1, "SOMEONE ELSE", None, "NOT_SALES_TEAM")],
)
def test_rules_skip_with_a_reason_code(db, branches, owner, extra, want):
    seed(db, branches=branches, owner=owner)
    db.add(SalesTeamMember(name_key="carla", full_name="Carla", user_id="u1"))
    db.commit()
    build(db)
    statuses = {(k[1], r.reason_code) for k, r in rows(db).items()}
    assert statuses == {("SKIPPED", want)}


def test_an_employee_owned_account_is_skipped_even_when_the_owner_is_in_the_sales_team(db):
    seed(db, owner="MARK  YAP")
    db.add(SalesTeamMember(name_key="mark yap", full_name="Mark Yap", user_id="u9"))
    db.commit()
    assert Settings().employee_owners == "mark yap"  # the default
    build(db)
    statuses = {(k[1], r.reason_code) for k, r in rows(db).items()}
    assert statuses == {("SKIPPED", "EMPLOYEE")}


def test_an_open_promise_suppresses_and_a_wrong_weekday_waits(db):
    seed(db)
    db.add(
        Promise(
            client_id="FAMOUS GROUP___x",
            company_key="famous group",
            promise_date=date(2026, 12, 12),
            reason="PROMISE",
            status="open",
        )
    )
    db.commit()
    build(db)
    assert {k[1] for k in rows(db)} == {"SUPPRESSED"}


def test_the_collection_day_decides_waiting_schedule(db):
    seed(db, schedule=["Friday"])
    build(db)
    assert {k[1] for k in rows(db)} == {"WAITING_SCHEDULE"}


def test_any_day_and_todays_weekday_are_pending(db):
    seed(db, schedule=["Any Day"])
    build(db)
    assert {k[1] for k in rows(db)} == {"PENDING"}


def test_rebuilding_changes_nothing_and_creates_no_duplicate(db):
    seed(db)
    first = build(db)
    second = build(db)
    assert first["rows_created"] == 2 and second["rows_created"] == 0 and second["rows_updated"] == 0
    assert db.query(ReminderQueue).count() == 2


def test_a_handled_row_is_frozen_even_if_the_approval_changes(db):
    seed(db, branches=2)
    build(db)
    text = db.scalars(select(ReminderQueue).where(ReminderQueue.kind == "TEXT")).one()
    text.status, text.attempts = "SENT", 1
    db.get(Approval, "famous group").excluded_invoices = ["INV-1"]
    db.commit()
    out = build(db)
    db.expire_all()
    frozen = db.scalars(select(ReminderQueue).where(ReminderQueue.kind == "TEXT")).one()
    assert frozen.status == "SENT" and len(frozen.invoice_snapshot["invoices"]) == 2 and out["frozen"] >= 1


def test_a_changed_approval_updates_a_pending_row_and_logs_the_change(db):
    seed(db, branches=2)
    build(db)
    db.get(Approval, "famous group").approved = False
    db.commit()
    out = build(db)
    assert out["rows_updated"] == 2 and {k[1] for k in rows(db)} == {"WAITING_APPROVAL"}
    events = [e.event for e in db.scalars(select(ReminderEvent).order_by(ReminderEvent.id))]
    assert events.count("QUEUED") == 2 and events.count("STATUS_CHANGED") == 2


def test_a_dry_run_writes_nothing_and_shadow_false_is_recorded(db):
    seed(db)
    out = build(db, dry_run=True)
    assert (
        out["dry_run"] is True and out["by_status"] == {"PENDING": 2} and db.query(ReminderQueue).count() == 0
    )
    build(db, shadow=False)
    assert all(r.shadow is False for r in db.scalars(select(ReminderQueue)))


def test_contacts_to_fix_are_reported(db):
    seed(db)
    db.add(
        CrmAccount(
            zoho_id="lone",
            name="Lonely Co",
            name_key="lonely co",
            account_level="Standalone",
            owner_name="CARLA",
        )
    )
    db.add(InventoryCustomer(customer_id="cl", zcrm_account_id="lone", contact_name="Lonely"))
    db.add(
        Invoice(
            invoice_id="il",
            invoice_number="INV-L",
            customer_id="cl",
            customer_name="Lonely",
            status="overdue",
            invoice_date="2026-10-01",
            due_date="2026-11-01",
            total=100,
            balance=100,
            salesperson_name="CARLA",
            raw={},
        )
    )
    db.commit()
    out = build(db, dry_run=True)
    assert [(f["code"], f["payer_name"]) for f in out["fix"]] == [("NO_CONTACT", "Lonely Co")]


def test_a_client_with_only_current_invoices_gets_the_text_by_sms_not_viber(db):
    seed(db)
    for c in db.scalars(select(CrmContact)):
        c.email = ""  # mobile only: email would go first otherwise
    for inv in db.scalars(select(Invoice)):
        inv.due_date, inv.invoice_date = "2027-01-30", "2026-12-01"
    db.commit()
    build(db)
    assert rows(db)[("TEXT", "PENDING")].channel == "sms"


def test_a_5_plus_group_is_contacted_only_when_accounting_unlocked_it_this_cycle(db):
    seed(db, branches=5)
    db.add(SalesTeamMember(name_key="carla", full_name="Carla", user_id="u1"))
    db.commit()
    build(db)
    assert {(k[1], r.reason_code) for k, r in rows(db).items()} == {("SKIPPED", "PDF_ONLY")}
    a = db.get(Approval, "famous group")
    a.allow_multibranch = True
    db.commit()
    build(db)
    assert {k for k in rows(db)} >= {("TEXT", "PENDING"), ("CALL", "PENDING")}
    assert ("TEXT", "SKIPPED") not in rows(db)


def test_an_unlock_from_last_week_does_not_count(db):
    seed(db, branches=5)
    db.add(SalesTeamMember(name_key="carla", full_name="Carla", user_id="u1"))
    a = db.get(Approval, "famous group")
    a.allow_multibranch = True
    a.approved_at = datetime(2026, 12, 4, 15, 0, tzinfo=UTC)  # Friday Dec 4 23:00 Manila: last week
    db.commit()
    build(db)
    assert {r.reason_code for r in rows(db).values()} == {"PDF_ONLY"}


def test_the_snapshot_carries_the_counter_date_and_credit_terms_for_grace(db):
    seed(db)
    db.get(Invoice, "i0").raw = {"cf_date_counter": "2026-10-05"}
    db.get(InventoryCustomer, "c0").payment_terms_label = "Net 7"
    db.commit()
    build(db)
    inv = rows(db)[("TEXT", "PENDING")].invoice_snapshot["invoices"][0]
    assert inv["counter_date"] == "2026-10-05" and inv["credit_terms"] == "Net 7"


def test_an_invoice_without_a_counter_date_or_terms_has_empty_values(db):
    seed(db)
    build(db)
    inv = rows(db)[("TEXT", "PENDING")].invoice_snapshot["invoices"][0]
    assert inv["counter_date"] == "" and inv["credit_terms"] == ""


def escalate(db, when=datetime(2026, 12, 9, 2, 0, tzinfo=UTC), status="open"):
    db.add(
        Escalation(
            ref=f"famous-{when:%d%H}", client_id="FAMOUS GROUP___x", company_key="famous group", reason="dispute",
            status=status, created_at=when,
        )
    )  # fmt: skip
    db.commit()


def test_an_escalation_this_cycle_pauses_the_text_and_the_call(db):
    seed(db)
    escalate(db)
    build(db)
    got = rows(db)
    assert set(got) == {("TEXT", "SUPPRESSED"), ("CALL", "SUPPRESSED")}
    assert {r.reason_code for r in got.values()} == {"ESCALATION"}


def test_an_escalation_the_ar_already_resolved_still_pauses_this_cycle(db):
    seed(db)
    escalate(db, status="resolved")
    build(db)
    assert {k[1] for k in rows(db)} == {"SUPPRESSED"}


def test_an_escalation_from_an_earlier_cycle_does_not_pause(db):
    seed(db)
    escalate(db, when=datetime(2026, 12, 1, 2, 0, tzinfo=UTC))
    build(db)
    assert {k[1] for k in rows(db)} == {"PENDING"}


def test_unsent_shadow_rows_become_real_when_the_engine_goes_to_core_and_back_again(db):
    seed(db, branches=2)
    build(db)  # built in shadow
    text = db.scalars(select(ReminderQueue).where(ReminderQueue.kind == "TEXT")).one()
    call = db.scalars(select(ReminderQueue).where(ReminderQueue.kind == "CALL")).one()
    text.status, text.attempts = "SENT", 1  # already handled: stays as it was
    db.commit()
    build(db, shadow=False)
    db.expire_all()
    assert db.get(ReminderQueue, call.id).shadow is False and db.get(ReminderQueue, text.id).shadow is True
    build(db, shadow=True)  # rolled back to shadow: nothing unsent can send for real
    db.expire_all()
    assert db.get(ReminderQueue, call.id).shadow is True


def test_a_dry_run_never_changes_shadow(db):
    seed(db)
    build(db)
    build(db, shadow=False, dry_run=True)
    assert all(r.shadow is True for r in db.scalars(select(ReminderQueue)))


def test_each_row_carries_its_planned_day_and_waits_for_it(db):
    seed(db, schedule=["Thursday"])  # approved Wednesday 09:00 Manila
    build(db)
    got = rows(db)
    assert {k[1] for k in got} == {"WAITING_SCHEDULE"}
    r = got[("TEXT", "WAITING_SCHEDULE")]
    assert (str(r.planned_day), r.planned_by) == ("2026-12-10", "preference")
    assert "Thursday" in r.reason


def test_a_preferred_day_already_passed_falls_back_to_wednesday_to_friday(db):
    seed(db, schedule=["Monday"])  # approved Wednesday: Monday is gone, so today (Wednesday) by default
    build(db)
    r = rows(db)[("TEXT", "PENDING")]
    assert (str(r.planned_day), r.planned_by) == ("2026-12-09", "default")


def test_a_client_waiting_for_approval_has_no_planned_day(db):
    seed(db, approve=False)
    build(db)
    assert rows(db)[("TEXT", "WAITING_APPROVAL")].planned_day is None


def test_the_week_already_open_since_wednesday_is_reused_and_moved_to_monday(db):
    """Deployed mid-week: the cycle the old rule opened on Wednesday Dec 9 becomes this Monday-Sunday week (no second
    cycle, no second set of rows for a client)."""
    from datetime import timedelta

    from app.models import EngineCycle

    old = datetime(2026, 12, 8, 16, 0, tzinfo=UTC)  # Wednesday Dec 9 00:00 Manila
    db.add(EngineCycle(start_at=old, end_at=old + timedelta(days=7), status="open", built_at=old))
    db.commit()
    seed(db)
    build(db)
    cycles = db.scalars(select(EngineCycle)).all()
    assert len(cycles) == 1
    assert cycles[0].start_at == datetime(2026, 12, 6, 16, 0, tzinfo=UTC)  # Monday Dec 7 00:00 Manila
    assert cycles[0].end_at == datetime(2026, 12, 13, 16, 0, tzinfo=UTC)
    build(db)
    assert len(db.scalars(select(ReminderQueue)).all()) == 2  # one text and one call, still


def _statement(db, at, version=1):
    from app.models import Statement

    st = Statement(client_id="FAMOUS GROUP___x", company_key="famous group", client_name="Famous Group", version=version,
                   content_hash="h", file_key=f"k{version}", size_bytes=10, invoice_numbers=["INV-0"], overdue="1",
                   current="0", total="1", as_of="2026-12-09", confirmed_by="AR", confirmed_at=at, source="approval")  # fmt: skip
    db.add(st)
    db.commit()
    return st.id


def test_the_reminder_carries_the_statement_made_at_this_weeks_approval(db):
    seed(db)
    _statement(db, datetime(2026, 11, 30, 2, 0, tzinfo=UTC), version=1)  # last week's
    this_week = _statement(db, datetime(2026, 12, 9, 1, 5, tzinfo=UTC), version=2)
    build(db)
    got = rows(db)
    assert got[("TEXT", "PENDING")].statement_id == this_week
    assert got[("CALL", "PENDING")].statement_id == this_week


def test_approved_again_with_unchanged_invoices_the_reminder_carries_the_earlier_pdf(db):
    """When approving this week made no new PDF, the last one Accounting confirmed still goes with this week's
    reminders instead of none (Prince, 14 Dec)."""
    seed(db)
    last_week = _statement(db, datetime(2026, 11, 30, 2, 0, tzinfo=UTC))
    build(db)
    got = rows(db)
    assert got[("TEXT", "PENDING")].statement_id == last_week
    assert got[("CALL", "PENDING")].statement_id == last_week


def test_without_any_statement_the_reminder_has_none(db):
    seed(db)
    build(db)
    assert rows(db)[("TEXT", "PENDING")].statement_id is None


def test_a_client_not_approved_this_week_gets_no_pdf(db):
    seed(db, approve=False)
    _statement(db, datetime(2026, 11, 30, 2, 0, tzinfo=UTC))
    build(db)
    assert rows(db)[("TEXT", "WAITING_APPROVAL")].statement_id is None


def test_with_an_email_and_a_mobile_the_reminder_goes_by_email_and_grace_still_calls(db):
    seed(db)
    build(db)
    got = rows(db)
    assert got[("TEXT", "PENDING")].channel == "email" and got[("CALL", "PENDING")].channel == "voice"


def test_a_bounced_email_is_not_used_so_the_reminder_goes_by_viber(db):
    from app.models import EmailBounce

    seed(db)
    db.add(EmailBounce(message_id="m1", address="ar@famous.ph", reason_code="not_found", reason="Address not found",
                       subject="", detail="", bounced_at=datetime(2026, 12, 1, tzinfo=UTC)))  # fmt: skip
    db.commit()
    build(db)
    assert rows(db)[("TEXT", "PENDING")].channel == "viber"


def test_a_manual_contact_this_week_does_not_stop_the_automations_text_and_call(db):
    """AR texted the client by hand (Clients -> Contact): the weekly reminder is still built, and the manual row is left
    as it is (Prince, 15 Dec)."""
    seed(db)
    build(db)
    auto = rows(db)
    key = auto[("TEXT", "PENDING")].group_key
    cycle_id = auto[("TEXT", "PENDING")].cycle_id
    db.query(ReminderEvent).delete()
    db.query(ReminderQueue).delete()
    db.add(ReminderQueue(cycle_id=cycle_id, group_key=key, kind="TEXT", channel="sms", status="SENT", manual=True,
                         requested_by="Ana"))  # fmt: skip
    db.commit()
    build(db)
    got = db.scalars(select(ReminderQueue).where(ReminderQueue.manual.is_(False))).all()
    assert sorted((r.kind, r.status) for r in got) == [("CALL", "PENDING"), ("TEXT", "PENDING")]
    manual = db.scalars(select(ReminderQueue).where(ReminderQueue.manual.is_(True))).one()
    assert manual.status == "SENT"


def test_the_reminder_snapshot_carries_the_payers_credit_limit_and_terms_for_grace(db):
    seed(db)
    acct = db.get(CrmAccount, "p")
    acct.credit_limit, acct.credit_terms = 50000, "Net 30"
    db.commit()
    build(db)
    snap = rows(db)[("CALL", "PENDING")].invoice_snapshot
    assert snap["credit_limit"] == 50000 and snap["credit_terms"] == "Net 30"
