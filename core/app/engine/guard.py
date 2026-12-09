"""The one check every sender of the reminder engine calls right before a provider call (and again when it claims a row).

Layers, in order: the environment lock (OUTBOUND_ENABLED), the state being readable, kill_all, kill_voice (voice only) and the
channel pause. It never returns when anything blocks, and it fails closed: unreadable state means blocked."""

from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.engine.control import ControlUnreadable, kill_state
from app.outbound import CHANNELS, OutboundDisabled, ensure_allowed


class SendBlocked(RuntimeError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


def check_send(session: Session, channel: str, settings: Settings | None = None) -> None:
    if channel not in CHANNELS:
        raise ValueError(f"unknown channel: {channel}")
    settings = settings or get_settings()
    try:
        ensure_allowed(channel, settings)
    except OutboundDisabled as exc:
        raise SendBlocked("OUTBOUND_LOCKED", str(exc)) from exc
    try:
        state = kill_state(session)
    except ControlUnreadable as exc:
        raise SendBlocked(
            "STATE_UNREADABLE", f"kill switch state unreadable, nothing is sent: {exc}"
        ) from exc
    if state["all"]:
        raise SendBlocked("KILL_ALL", "global kill switch is on")
    if channel == "voice" and state["voice"]:
        raise SendBlocked("KILL_VOICE", "voice kill switch is on")
    if state["paused"][channel]:
        raise SendBlocked("CHANNEL_PAUSED", f"{channel} is paused")
