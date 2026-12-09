"""Kill switch state: what is on, who changed it and why, and what happens when it cannot be read."""

import pytest
from sqlalchemy import delete, select

from app.engine.control import ControlUnreadable, kill_state, set_control
from app.models import AuditLog, EngineControl


def test_default_state_is_all_off(db):
    state = kill_state(db)
    assert state["all"] is False and state["voice"] is False
    assert state["paused"] == dict.fromkeys(("sms", "viber", "whatsapp", "email", "voice"), False)


def test_turning_everything_off_is_recorded_with_who_and_why(db):
    set_control(db, key="kill_all", on=True, reason="wrong client list", actor="Prince")
    assert kill_state(db)["all"] is True
    row = db.scalars(select(AuditLog).where(AuditLog.action == "engine.control")).one()
    assert row.actor == "Prince" and row.detail == {
        "key": "kill_all",
        "on": True,
        "reason": "wrong client list",
    }


def test_a_channel_pause_only_affects_that_channel(db):
    set_control(db, key="pause.sms", on=True, reason="provider down", actor="Prince")
    state = kill_state(db)
    assert state["paused"]["sms"] is True and state["paused"]["viber"] is False and state["all"] is False


@pytest.mark.parametrize("reason", ["", "   ", "x" * 301])
def test_a_reason_is_required(db, reason):
    with pytest.raises(ValueError):
        set_control(db, key="kill_all", on=True, reason=reason, actor="Prince")
    assert kill_state(db)["all"] is False


def test_unknown_keys_are_refused(db):
    with pytest.raises(ValueError):
        set_control(db, key="kill_everything", on=True, reason="x", actor="Prince")


def test_a_missing_seed_row_means_unreadable_not_off(db):
    db.execute(delete(EngineControl).where(EngineControl.key == "kill_all"))
    db.commit()
    with pytest.raises(ControlUnreadable):
        kill_state(db)


def test_pausing_the_voice_channel_is_not_the_voice_kill_switch(db):
    set_control(db, key="pause.voice", on=True, reason="pause", actor="P")
    state = kill_state(db)
    assert state["paused"]["voice"] is True and state["voice"] is False
