"""Slice 8: the shadow comparison of the engine's queue against what n8n queued (read-only), and the go-live readiness check."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select, text

from app.config import Settings
from app.engine import scheduler
from app.engine.alerts import raise_alert
from app.engine.compare import compare_queues, shadow_compare
from app.engine.readiness import REQUIRED_JOBS, check_readiness
from app.models import (
    EngineCycle,
    EngineRun,
    EngineSchedule,
    FeatureSwitch,
    N8nRow,
    ReminderQueue,
)
from tests.test_engine_queue_api import H

NOW = datetime(2026, 12, 12, 12, 0, tzinfo=UTC)


def n(name, channel="VIBER", status="SENT", amount=1000.0):
    return {
        "client_name": name,
        "preferred_channel": channel,
        "queue_status": status,
        "collection_amount": amount,
    }


def c(payer, channel="viber", status="PENDING", total=1000.0, reason=None):
    return {"payer": payer, "channel": channel, "status": status, "overdue_total": total, "reason": reason}


def kinds(out):
    return {d["client"]: d["kind"] for d in out["differences"]}


# ---- comparison ------------------------------------------------------------------------------------------------


def test_identical_queues_agree_completely():
    out = compare_queues([n("Famous Group"), n("Acme")], [c("Famous Group"), c("ACME")])
    assert out["differences"] == [] and out["agree"] == 2 and out["agreement_pct"] == 100.0


def test_a_client_only_one_side_would_contact_is_listed_with_the_reason():
    out = compare_queues(
        [n("Only N8n"), n("Both")],
        [
            c("Both"),
            c("Only Core"),
            c("Held Back", status="SUPPRESSED", reason="an open payment promise pauses reminders"),
        ],
    )
    assert kinds(out) == {"Only N8n": "only_in_n8n", "Only Core": "only_in_core"}
    assert out["counts"] == {"only_in_n8n": 1, "only_in_core": 1, "channel_differs": 0, "amount_differs": 0}


def test_a_client_n8n_skipped_but_core_would_contact_is_a_difference_and_the_reverse():
    out = compare_queues(
        [n("A", status="SKIPPED_MULTIBRANCH"), n("B")],
        [c("A"), c("B", status="SKIPPED", reason="5+ branches")],
    )
    assert kinds(out) == {"A": "only_in_core", "B": "only_in_n8n"}
    assert [d["core_reason"] for d in out["differences"] if d["client"] == "B"] == ["5+ branches"]


def test_channel_and_amount_differences_are_found_but_rounding_is_not_one():
    out = compare_queues(
        [n("A", channel="SMS"), n("B", amount=1000.0), n("C", amount=1000.004)],
        [c("A", channel="viber"), c("B", total=1500.0), c("C", total=1000.0)],
    )
    assert kinds(out) == {"A": "channel_differs", "B": "amount_differs"}


def test_names_match_ignoring_case_and_spacing():
    out = compare_queues([n("  famous   GROUP ")], [c("Famous Group")])
    assert out["differences"] == []


def test_the_core_rows_that_would_not_contact_anyone_are_not_counted_as_contacting():
    out = compare_queues([], [c("X", status="WAITING_APPROVAL"), c("Y", status="STALE")])
    assert out["differences"] == [] and out["agree"] == 0


def test_shadow_compare_uses_the_latest_n8n_row_of_this_cycle_only(db):
    cyc = EngineCycle(
        start_at=datetime(2026, 12, 9, 16, tzinfo=UTC) - timedelta(days=1),
        end_at=NOW + timedelta(days=5),
        status="open",
    )
    db.add(cyc)
    db.flush()
    db.add(
        ReminderQueue(
            cycle_id=cyc.id,
            group_key="g",
            parent_key="famous group",
            kind="TEXT",
            channel="viber",
            status="PENDING",
            overdue_total=1000,
            invoice_snapshot={"payer": "Famous Group"},
            shadow=True,
        )
    )
    old = n("Famous Group", status="SENT") | {"created_date": "2026-11-01"}
    new = n("Famous Group", status="SENT") | {"created_date": "2026-12-09"}
    for i, row in enumerate((old, new, n("Stale Co") | {"created_date": "2026-10-01"})):
        db.add(N8nRow(table_name="reminder_queue", row_key=str(i), data=row))
    db.commit()
    out = shadow_compare(db)
    assert out["n8n_rows"] == 1 and out["differences"] == [] and out["cycle_id"] == cyc.id


def test_shadow_compare_without_a_cycle_says_so(db):
    assert shadow_compare(db) == {"error": "no cycle built yet"}


def test_the_comparison_endpoint_is_read_only_and_available_in_any_mode(client, db):
    r = client.get("/v1/engine/shadow-compare", headers=H)
    assert r.status_code == 200 and r.json() == {"error": "no cycle built yet"}


# ---- readiness -------------------------------------------------------------------------------------------------


def set_mode(db, mode):
    db.get(FeatureSwitch, "wave4.reminders").mode = mode
    db.commit()


def closed_cycle(db, week, *, extra=None, run_failed=False):
    start = datetime(2026, 11, 25, 16, tzinfo=UTC) + timedelta(days=7 * week)
    cyc = EngineCycle(
        start_at=start,
        end_at=start + timedelta(days=7),
        status="closed",
        closed_at=start + timedelta(days=2, hours=3),
    )
    db.add(cyc)
    db.flush()
    db.add(ReminderQueue(cycle_id=cyc.id, group_key="g", kind="TEXT", status=extra or "SENT", shadow=True))
    if run_failed:
        db.add(EngineRun(job="voice_pump", started_at=start + timedelta(days=1), ok=False, error="boom"))
    db.commit()
    return cyc


def checks(db, **kw):
    out = check_readiness(db, Settings(), NOW)
    return out, {c["id"]: c for c in out["checks"]}


def enable_jobs(db):
    scheduler._seed(db)
    for r in db.scalars(select(EngineSchedule)):
        r.enabled = True
    db.commit()


def test_no_cycles_means_not_ready_and_the_go_is_always_the_owners(db):
    set_mode(db, "shadow")
    out, by = checks(db)
    assert out["ready_for_review"] is False and out["explicit_go_required"] is True
    assert by["clean_cycles"]["ok"] is False and "0 of 2" in by["clean_cycles"]["detail"]
    assert out["manual"] and all(isinstance(m, str) for m in out["manual"])


def test_two_clean_closed_cycles_with_everything_else_green_is_ready_for_review(db):
    set_mode(db, "shadow")
    enable_jobs(db)
    closed_cycle(db, 0)
    closed_cycle(db, 1)
    out, by = checks(db)
    assert by["clean_cycles"]["ok"] is True, by["clean_cycles"]
    assert all(c["ok"] for c in out["checks"]), [c for c in out["checks"] if not c["ok"]]
    assert out["ready_for_review"] is True


def test_a_cycle_with_a_stuck_or_failed_row_or_a_failed_job_is_not_clean(db):
    set_mode(db, "shadow")
    closed_cycle(db, 0, extra="PROCESSING")
    closed_cycle(db, 1, extra="FAILED")
    closed_cycle(db, 2, run_failed=True)
    closed_cycle(db, 3)
    _, by = checks(db)
    assert "1 of 2" in by["clean_cycles"]["detail"] and by["clean_cycles"]["ok"] is False


def test_an_open_cycle_does_not_count(db):
    set_mode(db, "shadow")
    closed_cycle(db, 0)
    cyc = closed_cycle(db, 1)
    cyc.closed_at, cyc.status = None, "open"
    db.commit()
    _, by = checks(db)
    assert "1 of 2" in by["clean_cycles"]["detail"]


def test_each_blocker_is_reported_on_its_own(db):
    set_mode(db, "n8n")
    raise_alert(db, key="x", severity="urgent", category="health", title="bad")
    db.execute(text("update engine_controls set value='{\"on\": true}'::jsonb where key='kill_all'"))
    db.commit()
    _, by = checks(db)
    assert by["mode"]["ok"] is False
    assert by["no_urgent_alerts"]["ok"] is False
    assert by["kill_switch_off"]["ok"] is False
    assert by["jobs_enabled"]["ok"] is False and set(REQUIRED_JOBS) <= set(
        by["jobs_enabled"]["detail"].split(": ")[-1].split(", ")
    )


def test_outbound_must_still_be_locked_until_the_owner_says_go(db):
    set_mode(db, "shadow")
    _, by = checks(db)
    assert by["outbound_locked"]["ok"] is True
    out = check_readiness(db, Settings(outbound_enabled=True), NOW)
    assert {c["id"]: c for c in out["checks"]}["outbound_locked"]["ok"] is False


def test_the_readiness_endpoint_changes_nothing(client, db):
    set_mode(db, "shadow")
    r = client.get("/v1/engine/readiness", headers=H)
    assert r.status_code == 200 and r.json()["ready_for_review"] is False
    db.expire_all()
    assert db.get(FeatureSwitch, "wave4.reminders").mode == "shadow"
