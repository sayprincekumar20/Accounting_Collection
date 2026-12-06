import json
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app import audit
from app.config import Settings
from app.models import AuditLog, FeatureSwitch
from app.tools import preflight, shadow_report
from app.tools import switch as switch_tool
from tests.fakes import FakeTables

KEY = "k" * 40
OK_SETTINGS = dict(service_api_key=KEY, app_env="staging", n8n_api_key="n8n", database_url="x")
ENTRY = "ZOHO FORM TEST ACCOUNT___x-1"


def n8n_with_test_data():
    return FakeTables(
        {
            "clients": [{"id": 1, "client_id": preflight.TEST_CLIENT_ID}],
            "escalations": [{"id": 118, "entry_id": ENTRY, "ar_note": "kept as is"}],
        }
    )


def by_name(checks):
    return {c.name: c for c in checks}


def test_a_healthy_staging_deployment_passes_every_check(db):
    checks = by_name(preflight.run_checks(db, Settings(**OK_SETTINGS), n8n_with_test_data()))
    assert {c.name: c.status for c in checks.values()} == {
        "outbound lock": "PASS", "service key": "PASS", "API docs": "PASS", "database": "PASS", "switches": "PASS",
        "n8n read access": "PASS", "n8n write access": "SKIP", "statement PDF key": "SKIP",
    }  # fmt: skip
    assert "locked" in checks["outbound lock"].detail


def test_an_unlocked_outbound_is_a_failure(db):
    checks = by_name(
        preflight.run_checks(db, Settings(**OK_SETTINGS, outbound_enabled=True), n8n_with_test_data())
    )
    assert checks["outbound lock"].status == "FAIL"


def test_missing_or_short_keys_and_dev_mode_are_reported(db):
    settings = Settings(**{**OK_SETTINGS, "service_api_key": "", "app_env": "dev"})
    checks = by_name(preflight.run_checks(db, settings, n8n_with_test_data()))
    assert checks["service key"].status == "FAIL" and checks["API docs"].status == "WARN"
    short = by_name(
        preflight.run_checks(
            db, Settings(**{**OK_SETTINGS, "service_api_key": "short"}), n8n_with_test_data()
        )
    )
    assert short["service key"].status == "WARN"


def test_old_migrations_and_a_piece_already_on_core_are_reported(db):
    db.get(FeatureSwitch, "wave1.logs").mode = "core"
    db.commit()
    assert (
        by_name(preflight.run_checks(db, Settings(**OK_SETTINGS), n8n_with_test_data()))["switches"].status
        == "WARN"
    )
    db.execute(preflight.text("update alembic_version set version_num = '0001'"))
    db.commit()
    assert (
        by_name(preflight.run_checks(db, Settings(**OK_SETTINGS), n8n_with_test_data()))["database"].status
        == "FAIL"
    )
    db.execute(preflight.text(f"update alembic_version set version_num = '{preflight._head_revision()}'"))
    db.commit()


def test_n8n_problems_are_reported_not_raised(db):
    assert (
        by_name(preflight.run_checks(db, Settings(**OK_SETTINGS), None))["n8n read access"].status == "FAIL"
    )
    empty = FakeTables({"clients": [], "escalations": []})
    assert (
        by_name(preflight.run_checks(db, Settings(**OK_SETTINGS), empty))["n8n read access"].status == "WARN"
    )


def test_the_write_check_saves_the_same_note_and_changes_nothing(db):
    n8n = n8n_with_test_data()
    checks = by_name(preflight.run_checks(db, Settings(**OK_SETTINGS), n8n, write_entry=ENTRY))
    assert checks["n8n write access"].status == "PASS"
    assert n8n.tables["escalations"][0] == {"id": 118, "entry_id": ENTRY, "ar_note": "kept as is"}
    assert ("update", "escalations", ENTRY) in n8n.calls


def test_the_write_check_fails_when_n8n_refuses_or_the_row_is_missing(db):
    n8n = n8n_with_test_data()
    n8n.fail_on = "update"
    assert (
        by_name(preflight.run_checks(db, Settings(**OK_SETTINGS), n8n, write_entry=ENTRY))[
            "n8n write access"
        ].status
        == "FAIL"
    )
    assert (
        by_name(preflight.run_checks(db, Settings(**OK_SETTINGS), n8n_with_test_data(), write_entry="NOPE"))[
            "n8n write access"
        ].status
        == "FAIL"
    )


def test_the_preflight_report_reads_as_a_list(db):
    text = preflight.render(preflight.run_checks(db, Settings(**OK_SETTINGS), n8n_with_test_data()))
    assert text.splitlines()[0].startswith("[PASS] outbound lock")


# --- the switch tool


def test_the_switch_tool_lists_and_moves_a_piece_to_shadow_with_the_name_in_the_audit_log(db, capsys):
    assert switch_tool.main(["list"]) == 0
    assert "wave1.approvals" in capsys.readouterr().out
    assert switch_tool.main(["set", "wave1.approvals", "shadow", "--by", "Prince Kumar"]) == 0
    assert "now shadow" in capsys.readouterr().out
    assert (
        db.scalars(select(FeatureSwitch).where(FeatureSwitch.key == "wave1.approvals")).one().mode == "shadow"
    )
    log = db.scalars(select(AuditLog).where(AuditLog.action == "switch.changed")).one()
    assert log.actor == "Prince Kumar" and log.detail == {"from": "n8n", "to": "shadow"}


def test_moving_to_core_needs_an_explicit_confirmation_and_unknown_switches_are_refused(db, capsys):
    assert switch_tool.main(["set", "wave1.approvals", "core", "--by", "Prince"]) == 2
    assert "--confirm-live" in capsys.readouterr().err
    assert db.get(FeatureSwitch, "wave1.approvals").mode == "n8n"
    assert switch_tool.main(["set", "nope", "shadow", "--by", "Prince"]) == 2
    assert switch_tool.main(["set", "wave1.approvals", "core", "--by", "Prince", "--confirm-live"]) == 0


# --- the shadow report


def test_the_shadow_report_counts_and_describes_dry_runs(db):
    audit.record(db, actor="Prince Kumar", action="approvals.dry_run", subject_type="batch", subject_id="b1",
                 detail={"approved": 2, "removed": 1, "selection_updated": ["a", "b"], "skipped": []})  # fmt: skip
    audit.record(
        db,
        actor="Ana",
        action="escalation.status_dry_run",
        subject_id="E1",
        detail={"from": None, "to": "DONE", "updated": 1},
    )
    audit.record(
        db, actor="Ana", action="approvals.saved", subject_id="b2", detail={}
    )  # a real action is not a dry run
    db.commit()
    report = shadow_report.build_report(db, datetime.now(UTC) - timedelta(hours=1))
    assert report["counts"] == {
        "approvals.dry_run": 1,
        "escalation.status_dry_run": 1,
        "issue.event_dry_run": 0,
    }
    text = shadow_report.render(report)
    assert (
        "approved 2, removed 1, invoices changed for 2, skipped 0" in text
        and "None -> DONE (rows found: 1)" in text
    )
    assert "approvals.saved" not in text


def test_an_empty_shadow_report_says_so(db):
    text = shadow_report.render(shadow_report.build_report(db, datetime.now(UTC) - timedelta(hours=1)))
    assert "(none yet)" in text and json.dumps(text)


# --- finding the migrations folder (the first real deployment failed here: in the container the code is installed
# --- elsewhere than the migrations folder)


def test_the_migrations_folder_is_found_where_it_really_is_not_next_to_the_installed_code(tmp_path):
    empty = tmp_path / "empty"
    empty.mkdir()
    home = tmp_path / "srv"
    (home / "migrations" / "versions").mkdir(parents=True)
    (home / "alembic.ini").write_text("[alembic]\n")
    assert preflight._find_home([empty, home]) == home
    assert preflight._find_home([empty]) is None


def test_the_head_revision_is_found_through_core_home_even_when_run_from_another_folder(
    monkeypatch, tmp_path
):
    from pathlib import Path

    source = Path(preflight.__file__).resolve().parents[2]
    monkeypatch.setenv("CORE_HOME", str(source))
    monkeypatch.chdir(tmp_path)
    assert preflight._head_revision() == "0016"


def test_an_unfindable_migrations_folder_is_a_warning_and_the_other_checks_still_run(db, monkeypatch):
    monkeypatch.setattr(preflight, "_head_revision", lambda: None)
    checks = by_name(preflight.run_checks(db, Settings(**OK_SETTINGS), n8n_with_test_data()))
    assert checks["database"].status == "WARN" and "not compared" in checks["database"].detail
    assert checks["switches"].status == "PASS" and checks["n8n read access"].status == "PASS"


def test_invoice_parity_compares_numbers_and_balances():
    import json

    from app.tools.invoice_parity import compare, n8n_invoices

    rows = [{"branches_data": json.dumps([{"invoice_details": json.dumps([
        {"invoice_number": "1", "balance": 100}, {"invoice_number": "2", "balance": 50}])}])}]  # fmt: skip
    n8n = n8n_invoices(rows)
    assert n8n == {"1": 100.0, "2": 50.0}
    r = compare(n8n, {"1": 100.0, "2": 40.0, "3": 9.0})
    assert (r["in_both"], r["only_in_n8n"], r["only_in_backend"], r["different_balance"]) == (2, 0, 1, 1)


def test_invoice_parity_explain_shows_why(db):
    import json

    from app.models import Invoice, N8nRow
    from app.tools.invoice_parity import explain

    det = json.dumps(
        [
            {"invoice_number": "1", "balance": 100, "status": "OVERDUE"},
            {"invoice_number": "2", "balance": 5, "status": "OVERDUE"},
        ]
    )
    db.add(
        N8nRow(
            table_name="clients",
            row_key="c",
            data={
                "client_name": "X",
                "branches_data": json.dumps([{"branch_name": "b", "invoice_details": det}]),
            },
        )
    )
    db.add(Invoice(invoice_id="a", invoice_number="1", balance=10, total=100, status="overdue", raw={}))
    db.add(Invoice(invoice_id="z", invoice_number="9", balance=7, total=100, status="sent", raw={}))
    db.commit()
    rows = [r.data for r in db.query(N8nRow).all()]
    db.rollback()
    r = explain(rows)
    assert r["only_n8n_by_n8n_status"] == {"OVERDUE": 1} and r["only_backend_by_status"] == {"sent": 1}
    assert r["different_examples"][0]["backend"]["balance"] == 10.0


def test_invoice_parity_ignores_retired_n8n_rows():
    import json

    from app.tools.invoice_parity import n8n_invoices

    det = json.dumps([{"invoice_number": "1", "balance": 100}])
    live = {"status": "ACTIVE", "branches_data": json.dumps([{"invoice_details": det}])}
    retired = {**live, "status": "INACTIVE"}
    assert n8n_invoices([live]) == {"1": 100.0} and n8n_invoices([retired]) == {}
