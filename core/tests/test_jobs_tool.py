from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import AuditLog, EngineSchedule
from app.tools import jobs as jobs_tool


def enabled() -> dict[str, bool]:
    with Session(get_engine()) as s:
        return {r.job: r.enabled for r in s.scalars(select(EngineSchedule))}


def test_list_shows_every_job_switched_off_by_default(db, capsys):
    assert jobs_tool.main(["list"]) == 0
    out = capsys.readouterr().out
    assert "text_release" in out and "voice_pump" in out and "off" in out
    assert not any(enabled().values()) or enabled()["heartbeat"]


def test_on_and_off_change_one_job_and_write_the_name_to_the_audit_log(db, capsys):
    assert jobs_tool.main(["on", "text_release", "--by", "Prince Kumar"]) == 0
    assert "text_release is now ON" in capsys.readouterr().out
    assert enabled()["text_release"] is True and enabled()["voice_pump"] is False
    assert jobs_tool.main(["off", "text_release", "--by", "Prince Kumar"]) == 0
    assert enabled()["text_release"] is False
    log = db.scalars(select(AuditLog).where(AuditLog.action == "job.switched").order_by(AuditLog.id)).all()
    assert [(a.actor, a.detail) for a in log] == [
        ("Prince Kumar", {"job": "text_release", "enabled": True}),
        ("Prince Kumar", {"job": "text_release", "enabled": False}),
    ]


def test_an_unknown_job_is_refused(db, capsys):
    assert jobs_tool.main(["on", "nope", "--by", "Prince"]) == 2
    assert "unknown job" in capsys.readouterr().err


def test_on_can_set_how_often_the_job_runs(db, capsys):
    assert jobs_tool.main(["on", "text_release", "--every", "10", "--by", "Prince"]) == 0
    with Session(get_engine()) as s:
        row = s.get(EngineSchedule, "text_release")
        assert row.enabled is True and row.every_minutes == 10
    assert jobs_tool.main(["on", "text_release", "--every", "0", "--by", "Prince"]) == 2
