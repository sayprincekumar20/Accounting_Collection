from sqlalchemy import select

from app.config import Settings
from app.models import AuditLog, FeatureSwitch
from app.tools import preflight
from app.tools import switch as switch_tool

KEY = "k" * 40
OK_SETTINGS = dict(service_api_key=KEY, app_env="staging", database_url="x")
ENTRY = "ZOHO FORM TEST ACCOUNT___x-1"


def by_name(checks):
    return {c.name: c for c in checks}


def test_a_healthy_staging_deployment_passes_every_check(db):
    checks = by_name(preflight.run_checks(db, Settings(**OK_SETTINGS)))
    assert {c.name: c.status for c in checks.values()} == {
        "outbound lock": "PASS", "service key": "PASS", "API docs": "PASS", "database": "PASS", "switches": "PASS",
    }  # fmt: skip
    assert "locked" in checks["outbound lock"].detail


def test_an_unlocked_outbound_is_a_failure(db):
    checks = by_name(preflight.run_checks(db, Settings(**OK_SETTINGS, outbound_enabled=True)))
    assert checks["outbound lock"].status == "FAIL"


def test_missing_or_short_keys_and_dev_mode_are_reported(db):
    settings = Settings(**{**OK_SETTINGS, "service_api_key": "", "app_env": "dev"})
    checks = by_name(preflight.run_checks(db, settings))
    assert checks["service key"].status == "FAIL" and checks["API docs"].status == "WARN"
    short = by_name(preflight.run_checks(db, Settings(**{**OK_SETTINGS, "service_api_key": "short"})))
    assert short["service key"].status == "WARN"


def test_old_migrations_and_a_piece_already_on_core_are_reported(db):
    db.get(FeatureSwitch, "wave1.logs").mode = "core"
    db.commit()
    assert by_name(preflight.run_checks(db, Settings(**OK_SETTINGS)))["switches"].status == "WARN"
    db.execute(preflight.text("update alembic_version set version_num = '0001'"))
    db.commit()
    assert by_name(preflight.run_checks(db, Settings(**OK_SETTINGS)))["database"].status == "FAIL"
    db.execute(preflight.text(f"update alembic_version set version_num = '{preflight._head_revision()}'"))
    db.commit()


def test_the_preflight_report_reads_as_a_list(db):
    text = preflight.render(preflight.run_checks(db, Settings(**OK_SETTINGS)))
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
    assert preflight._head_revision() == "0036"


def test_an_unfindable_migrations_folder_is_a_warning_and_the_other_checks_still_run(db, monkeypatch):
    monkeypatch.setattr(preflight, "_head_revision", lambda: None)
    checks = by_name(preflight.run_checks(db, Settings(**OK_SETTINGS)))
    assert checks["database"].status == "WARN" and "not compared" in checks["database"].detail
    assert checks["switches"].status == "PASS"
