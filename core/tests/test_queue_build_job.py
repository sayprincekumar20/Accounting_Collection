"""The scheduled queue build: approvals made during the week move rows from WAITING_APPROVAL to PENDING by themselves."""

from app.engine import jobs
from app.models import FeatureSwitch


def set_mode(db, mode):
    db.get(FeatureSwitch, "wave4.reminders").mode = mode
    db.commit()


def spy(monkeypatch):
    calls = []

    def fake(session, settings, now, *, shadow, dry_run):
        calls.append((shadow, dry_run))
        return {"rows_created": 2, "rows_updated": 1, "frozen": 0, "by_status": {"PENDING": 3}, "groups": 3}

    monkeypatch.setattr(jobs, "build_cycle", fake)
    return calls


def test_in_n8n_mode_the_job_does_nothing(db, monkeypatch):
    calls = spy(monkeypatch)
    set_mode(db, "n8n")
    assert jobs.queue_build_job(db) == {"skipped": "mode n8n"} and calls == []


def test_in_shadow_mode_it_builds_shadow_rows(db, monkeypatch):
    calls = spy(monkeypatch)
    set_mode(db, "shadow")
    out = jobs.queue_build_job(db)
    assert calls == [(True, False)] and out["rows_created"] == 2 and out["by_status"] == {"PENDING": 3}


def test_in_core_mode_it_builds_real_rows(db, monkeypatch):
    calls = spy(monkeypatch)
    set_mode(db, "core")
    jobs.queue_build_job(db)
    assert calls == [(False, False)]
