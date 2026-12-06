import pytest

from app.config import Settings
from app.intake.gmail import run_intake
from app.outbound import OutboundDisabled
from app.senders.gmail_mark_read import mark_as_read
from tests.test_email_rules import CID, CLIENTS, Gmail, raw  # noqa: F401


class Http:
    def __init__(self):
        self.posts = []

    def post(self, url, **kw):
        self.posts.append((url, kw))
        return Reply({"access_token": "tok"} if "oauth2" in url else {})


class Reply:
    def __init__(self, data):
        self.data = data

    def raise_for_status(self):
        pass

    def json(self):
        return self.data


def settings(**kw):
    base = dict(
        outbound_enabled=True, gmail_client_id="i", gmail_client_secret="s", gmail_refresh_token="r",
        gmail_business_email="grace@rareglobalfood.com",
    )  # fmt: skip
    return Settings(**{**base, **kw})


def test_while_outbound_is_locked_the_mailbox_is_never_touched():
    http = Http()
    with pytest.raises(OutboundDisabled):
        mark_as_read(settings(outbound_enabled=False), "m1", http=http)
    assert http.posts == []


def test_unlocked_it_only_removes_the_unread_label_of_that_one_message():
    http = Http()
    mark_as_read(settings(), "m1", http=http)
    url, kw = http.posts[-1]
    assert url.endswith("/users/me/messages/m1/modify")
    assert kw["json"] == {"removeLabelIds": ["UNREAD"]}
    assert kw["headers"]["Authorization"] == "Bearer tok"


def test_a_missing_gmail_setting_is_an_error_not_a_silent_skip():
    with pytest.raises(RuntimeError):
        mark_as_read(settings(gmail_refresh_token=""), "m1", http=Http())


def intake(*raws, status="sent", lookup=None, dry_run=False, fail=False):
    marked = []

    def mark(mid):
        if fail:
            raise RuntimeError("gmail down")
        marked.append(mid)

    draft = type("D", (), {"id": 1, "client_id": CID, "status": status})()
    out = run_intake(
        Gmail(*raws), clients=CLIENTS, own_address="grace@rareglobalfood.com", thread_lookup=lookup,
        handle=lambda c, m: (draft, False), mark_read=mark, dry_run=dry_run,
    )  # fmt: skip
    return out, marked


def test_an_answered_and_sent_email_is_marked_read():
    out, marked = intake(raw("a", "owner@acme.ph", "We pay friday"))
    assert marked == ["a"] and out["marked_read"] == 1


def test_an_email_the_agent_only_drafted_or_kept_silent_stays_unread_for_the_ar_team():
    for status in ("draft", "suppressed"):
        out, marked = intake(raw("a", "owner@acme.ph", "We pay friday"), status=status)
        assert marked == [] and out["marked_read"] == 0


def test_unknown_senders_staff_and_automatic_mail_stay_unread():
    out, marked = intake(
        raw("a", "stranger@x.com", "hello"),
        raw("b", "jane@rareglobalfood.com", "check"),
        raw("c", "no-reply@bank.com", "alert"),
    )
    assert marked == []


def test_a_forward_of_our_own_email_is_marked_read_because_it_is_ignored_on_purpose():
    body = "FYI\n\n---------- Forwarded message ---------\nFrom: Grace <grace@rareglobalfood.com>\nSubject: reminder"
    out, marked = intake(raw("a", "owner@acme.ph", body))
    assert marked == ["a"]


def test_a_look_only_run_changes_nothing():
    out, marked = intake(raw("a", "owner@acme.ph", "We pay friday"), dry_run=True)
    assert marked == []


def test_a_failure_to_mark_read_never_stops_the_run_and_is_reported():
    out, marked = intake(raw("a", "owner@acme.ph", "x"), raw("b", "owner@acme.ph", "y"), fail=True)
    assert out["answered"] == 2 and out["marked_read"] == 0 and out["mark_read_errors"] == 2


def test_the_automatic_intake_hands_over_no_mark_read_while_locked():
    import inspect

    from app.intake import auto

    src = inspect.getsource(auto.run_once)
    assert "mark_read=" in src and "if s.outbound_enabled else None" in src
