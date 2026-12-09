"""Engine foundations schema (migration 0020): tables, seed rows and the one-reminder-per-kind rule."""

import subprocess
import sys

import pytest
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

from app.models import EngineControl, FeatureSwitch, ReminderQueue

TABLES = {
    "engine_controls",
    "engine_schedule",
    "engine_runs",
    "engine_cycles",
    "reminder_queue",
    "reminder_attempts",
    "reminder_events",
}


def test_tables_exist_with_seed(db):
    assert TABLES <= set(inspect(db.get_bind()).get_table_names())
    assert db.get(FeatureSwitch, "wave4.reminders").mode == "n8n"
    rows = {r.key: r.value for r in db.scalars(select(EngineControl))}
    assert rows["kill_all"] == {"on": False} and rows["kill_voice"] == {"on": False}
    assert {k for k in rows if k.startswith("pause.")} == {
        f"pause.{c}" for c in ("sms", "viber", "whatsapp", "email", "voice")
    }


def test_a_second_row_for_the_same_cycle_client_and_kind_is_refused(db):
    db.execute(
        text("insert into engine_cycles (id, start_at, end_at, status) values (1, now(), now(), 'open')")
    )
    base = dict(cycle_id=1, group_key="ACME___639171234567", kind="TEXT", channel="sms", status="PENDING")
    db.add(ReminderQueue(**base))
    db.commit()
    db.add(ReminderQueue(**base))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(ReminderQueue(**{**base, "kind": "CALL"}))  # the call is the second reminder of the week
    db.commit()


def test_downgrade_removes_them(migrated_db):
    import os
    from pathlib import Path

    core = Path(__file__).resolve().parent.parent
    env = {**os.environ, "DATABASE_URL": migrated_db}
    try:
        subprocess.run([sys.executable, "-m", "alembic", "downgrade", "0019"], cwd=core, env=env, check=True)
        from sqlalchemy import create_engine

        with create_engine(migrated_db).connect() as c:
            assert not TABLES & set(inspect(c).get_table_names())
            assert (
                c.execute(text("select count(*) from feature_switches where key='wave4.reminders'")).scalar()
                == 0
            )
    finally:
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=core, env=env, check=True)
