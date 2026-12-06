"""Per channel mode for the reply agent. Default is 'review' (a person approves every reply). 'auto' lets the agent send
its own reply when the guards pass, and still never sends while the outbound lock is on."""

from sqlalchemy.orm import Session

from app import audit
from app.models import ChannelMode
from app.senders.dispatch import AUTO_CHANNELS

MODES = ("review", "auto")


def get_mode(session: Session, channel: str) -> str:
    row = session.get(ChannelMode, channel)
    return row.mode if row else "review"


def all_modes(session: Session) -> dict[str, str]:
    return {c: get_mode(session, c) for c in AUTO_CHANNELS}


def set_mode(session: Session, *, channel: str, mode: str, who: str) -> str:
    if channel not in AUTO_CHANNELS:
        raise ValueError(f"no automatic replies on {channel}")
    if mode not in MODES:
        raise ValueError("mode must be review or auto")
    row = session.get(ChannelMode, channel)
    if row is None:
        row = ChannelMode(channel=channel, mode=mode, updated_by=who)
        session.add(row)
    else:
        row.mode, row.updated_by = mode, who
    audit.record(session, actor=who, action="agent.channel_mode", subject_type="channel", subject_id=channel,
                 detail={"mode": mode})  # fmt: skip
    session.commit()
    return mode
