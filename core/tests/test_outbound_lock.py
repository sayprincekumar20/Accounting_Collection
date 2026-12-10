"""The outbound lock: this backend cannot send a message or place a call unless the owner switches it on."""

import re
from pathlib import Path

import pytest

from app.config import Settings, get_settings
from app.outbound import CHANNELS, OutboundDisabled, ensure_allowed


def test_it_is_locked_by_default_for_every_channel():
    assert Settings().outbound_enabled is False
    for channel in CHANNELS:
        with pytest.raises(OutboundDisabled):
            ensure_allowed(channel, Settings())


def test_only_an_explicit_setting_unlocks_it_and_unknown_channels_are_refused():
    ensure_allowed("sms", Settings(outbound_enabled=True))
    with pytest.raises(ValueError):
        ensure_allowed("pigeon", Settings(outbound_enabled=True))


def test_the_test_environment_is_locked(monkeypatch):
    monkeypatch.delenv("OUTBOUND_ENABLED", raising=False)
    get_settings.cache_clear()
    try:
        with pytest.raises(OutboundDisabled):
            ensure_allowed("voice")
    finally:
        get_settings.cache_clear()


def test_there_is_no_sending_code_in_the_backend_yet():
    """Today no module can reach a client. When a sender is added in a later wave it must call ensure_allowed first,
    and this guard is updated on purpose in the same change."""
    app_dir = Path(__file__).resolve().parent.parent / "app"
    forbidden = re.compile(
        r"api\.twilio\.com|api\.telerivet\.com|api\.vapi\.ai|smtplib|sendgrid|gmail\.googleapis|Messages\.json"
        r"|/messages/send|calls/start|/call/phone",
        re.I,
    )
    offenders = [
        p.name
        for p in app_dir.rglob("*.py")
        # vapi_repoint.py changes Grace's webhook addresses at the provider; it never calls or messages anyone
        if p.name not in ("outbound.py", "gmail.py", "telerivet.py", "vapi_repoint.py")
        and p.parent.name != "senders"
        and forbidden.search(p.read_text(encoding="utf-8"))
    ]
    assert offenders == []


def test_the_gmail_intake_can_only_read():
    """app/intake/gmail.py is the one module allowed to talk to Gmail, and only to read. It must never gain a send,
    modify, label, trash or drafts call (changing this is a decision for the owner, made on purpose)."""
    text = (Path(__file__).resolve().parent.parent / "app" / "intake" / "gmail.py").read_text(
        encoding="utf-8"
    )
    assert not re.search(r"/send|/modify|/trash|/drafts|batchModify|/labels|\.insert\(", text, re.I)
    assert (
        "self.http.get(" in text and text.count("self.http.post(") == 1
    )  # the single POST is the token request


def test_the_media_reader_can_only_download():
    """app/intake/media.py fetches a client's attachment from Twilio's own https addresses and nothing else. It must
    never gain a POST, PUT or DELETE (changing this is a decision for the owner, made on purpose)."""
    text = (Path(__file__).resolve().parent.parent / "app" / "intake" / "media.py").read_text(
        encoding="utf-8"
    )
    assert not re.search(r"\.(post|put|delete|patch)\(|Messages\.json|api\.twilio", text, re.I)
    assert text.count("client.get(") == 2


def test_the_telerivet_reader_can_only_read():
    """app/intake/telerivet.py looks up whether a contact is in a group. It must never gain a POST, PUT or DELETE, and
    never reach the messages or services endpoints (a decision for the owner, made on purpose)."""
    text = (Path(__file__).resolve().parent.parent / "app" / "intake" / "telerivet.py").read_text(
        encoding="utf-8"
    )
    assert not re.search(r"\.(post|put|delete|patch)\(|/messages|/services|/send", text, re.I)
    assert text.count("self.http.get(") == 3


def test_every_sender_checks_the_lock_before_any_request():
    """In app/senders each public function must call ensure_allowed before it makes a request or calls a private helper
    (the folder is the only place allowed to hold the providers' sending addresses)."""
    import ast

    folder = Path(__file__).resolve().parent.parent / "app" / "senders"
    checked = 0
    for p in folder.glob("*.py"):
        source = p.read_text(encoding="utf-8")
        for fn in (
            n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")
        ):
            text = (ast.get_source_segment(source, fn) or "").split("\n", 1)[-1]  # the body, not the def line
            first = min(
                (
                    text.index(t)
                    for t in (".post(", "_token(", "send_text(", "send_whatsapp(", "send_email(")
                    if t in text
                ),
                default=None,
            )
            if first is not None:
                assert "ensure_allowed(" in text and text.index("ensure_allowed(") < first, (
                    f"{p.name}:{fn.name}"
                )
                checked += 1
    assert checked >= 4
