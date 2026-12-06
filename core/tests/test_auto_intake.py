from app.config import Settings
from app.intake import auto
from tests.test_gmail_intake import CLIENTS, FakeGmail


def test_nothing_runs_and_nothing_breaks_when_settings_are_missing():
    out = auto.run_once(Settings(_env_file=None))
    assert out["skipped"].startswith("not set:") and "GMAIL_CLIENT_ID" in out["skipped"]


def test_a_pass_answers_a_new_client_email_once_and_never_twice(db, monkeypatch):
    from sqlalchemy import func, select

    import app.intake.auto as a
    from app.models import ReplyDraft

    raw = {"id": "g1", "payload": {"headers": [{"name": "From", "value": "Owner <owner@acme.ph>"},
                                               {"name": "Subject", "value": "Re: overdue"}],
                                   "mimeType": "text/plain",
                                   "body": {"data": "d2UgcGF5IGZyaWRheQ=="}}}  # fmt: skip
    calls = []

    def fake_agent(session, **k):
        calls.append(k["message"])
        return {"reply_text": "Thanks, noted.", "summary": "ack", "suppressed": False, "notified_ar": False,
                "promise_recorded": False, "guard_notes": [], "tool_log": []}  # fmt: skip

    monkeypatch.setattr("app.agent.service.run_agent", fake_agent)
    s = Settings(gmail_business_email="grace@x.ph", _env_file=None)
    for _ in range(2):
        out = a.run_once(
            s, gmail=FakeGmail([raw]), model=object(), zoho=object(), clients=[dict(c) for c in CLIENTS]
        )
    assert len(calls) == 1 and out["duplicates"] == 1
    assert db.scalar(select(func.count()).select_from(ReplyDraft)) == 1
