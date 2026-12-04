from datetime import UTC, datetime

import pytest
from sqlalchemy.exc import IntegrityError

from app.models import ClientMessage, Escalation

NOW = datetime(2026, 12, 4, tzinfo=UTC)


def message(**over):
    base = dict(
        client_id="A___a@x.ph",
        company_key="a",
        channel="email",
        direction="in",
        body="hi",
        occurred_at=NOW,
        cycle_start=NOW,
        invoice_numbers=[],
        source="live",
    )
    return ClientMessage(**(base | over))


def test_duplicate_external_id_rejected(db):
    db.add(message(external_id="e1"))
    db.commit()
    db.add(message(external_id="e1"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_null_external_ids_allowed_many_times(db):
    db.add_all([message(), message()])
    db.commit()


def test_escalation_ref_unique(db):
    def esc():
        return Escalation(
            ref="A-20261204-100000",
            client_id="A",
            company_key="a",
            client_name="A",
            channel="email",
            reason="r",
            summary="s",
            status="open",
        )

    db.add(esc())
    db.commit()
    db.add(esc())
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_migration_downgrade_upgrade(db):
    import os
    import subprocess
    import sys
    from pathlib import Path

    from sqlalchemy import text

    core = Path(__file__).resolve().parent.parent
    env = {**os.environ}
    db.close()
    for args in (["downgrade", "0013"], ["upgrade", "head"]):
        subprocess.run(
            [sys.executable, "-m", "alembic", *args], cwd=core, env=env, check=True, capture_output=True
        )
    names = {r[0] for r in db.execute(text("select tablename from pg_tables where schemaname='public'"))}
    assert {"client_messages", "promises", "escalations", "client_notes"} <= names
