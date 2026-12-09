"""Changing a switch (n8n / shadow / core): one place, used by the API and by the command-line tool."""

from sqlalchemy.orm import Session

from app import audit
from app.models import FeatureSwitch

MODES = ("n8n", "shadow", "core")


class UnknownSwitch(LookupError):
    pass


def change_switch(session: Session, *, key: str, mode: str, actor: str, note: str = "") -> FeatureSwitch:
    row = session.get(FeatureSwitch, key)
    if row is None:
        raise UnknownSwitch(key)
    before = row.mode
    row.mode = mode
    row.updated_by = actor
    if note:
        row.note = note
    audit.record(
        session,
        actor=actor,
        action="switch.changed",
        subject_type="switch",
        subject_id=key,
        detail={"from": before, "to": mode},
    )
    session.commit()
    session.refresh(row)
    return row
