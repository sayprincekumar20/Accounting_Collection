"""The send guard: every layer that can stop a send, and fail closed when the state cannot be read."""

import pytest

from app.config import Settings
from app.engine import guard
from app.engine.control import ControlUnreadable, set_control
from app.engine.guard import SendBlocked, check_send

ON = Settings(outbound_enabled=True)
OFF = Settings(outbound_enabled=False)


def code(db, channel, settings):
    with pytest.raises(SendBlocked) as exc:
        check_send(db, channel, settings)
    return exc.value.code


def test_locked_environment_blocks_first(db):
    assert code(db, "sms", OFF) == "OUTBOUND_LOCKED"


def test_unlocked_and_clean_allows_every_channel(db):
    for channel in ("sms", "viber", "whatsapp", "email", "voice"):
        check_send(db, channel, ON)


def test_kill_all_blocks_every_channel(db):
    set_control(db, key="kill_all", on=True, reason="stop", actor="P")
    assert code(db, "email", ON) == "KILL_ALL"
    assert code(db, "voice", ON) == "KILL_ALL"


def test_kill_voice_blocks_calls_but_not_texts(db):
    set_control(db, key="kill_voice", on=True, reason="stop calls", actor="P")
    assert code(db, "voice", ON) == "KILL_VOICE"
    check_send(db, "sms", ON)


def test_a_paused_channel_blocks_only_itself(db):
    set_control(db, key="pause.viber", on=True, reason="route down", actor="P")
    assert code(db, "viber", ON) == "CHANNEL_PAUSED"
    check_send(db, "sms", ON)


def test_unreadable_state_blocks_even_when_the_environment_is_unlocked(db, monkeypatch):
    def boom(_session):
        raise ControlUnreadable("db down")

    monkeypatch.setattr(guard, "kill_state", boom)
    assert code(db, "sms", ON) == "STATE_UNREADABLE"


def test_unknown_channel_is_a_programming_error(db):
    with pytest.raises(ValueError):
        check_send(db, "pigeon", ON)


def test_pausing_voice_blocks_with_the_pause_code_not_the_kill_code(db):
    set_control(db, key="pause.voice", on=True, reason="pause", actor="P")
    assert code(db, "voice", ON) == "CHANNEL_PAUSED"
