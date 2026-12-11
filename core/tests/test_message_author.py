"""Who wrote each stored message: recorded when known (AR, AI, Grace, client), worked out for older rows."""

from datetime import UTC, datetime

from sqlalchemy import select

from app.models import ClientMessage
from tests.test_context_api import CID, api, fake_client  # noqa: F401  (fixture)

WHEN = datetime(2026, 12, 10, 3, 0, tzinfo=UTC)


def test_an_ar_reply_is_stored_with_who_sent_it(api, db):  # noqa: F811
    r = api.post(
        f"/v1/clients/{CID}/messages",
        json={"channel": "sms", "direction": "out", "body": "Thank you, received.", "author": "ar",
              "sent_by": "Joanna", "source": "ar"},
    )  # fmt: skip
    assert r.status_code == 201
    m = db.scalars(select(ClientMessage)).one()
    assert (m.author, m.sent_by) == ("ar", "Joanna")


def test_an_unknown_author_is_refused(api):  # noqa: F811
    r = api.post(
        f"/v1/clients/{CID}/messages",
        json={"channel": "sms", "direction": "out", "body": "x", "author": "boss"},
    )
    assert r.status_code == 422


def row(direction="out", channel="sms", body="", source="import", author=None, subject=""):
    return ClientMessage(client_id=CID, company_key="acme", channel=channel, direction=direction, body=body,
                         subject=subject, occurred_at=WHEN, cycle_start=WHEN, source=source, author=author)  # fmt: skip


def test_author_of_older_rows():
    from app.domain.timeline import author_of

    assert author_of(row(direction="in")) == "client"
    assert author_of(row(direction="in", channel="voice", subject="Call transcript")) == "grace"
    assert author_of(row(body="Overdue balance reminder: PHP 1,000.00")) == "reminder"
    assert (
        author_of(row(body="Hi Test Client, you have 1 overdue account with Rare Global Food")) == "reminder"
    )
    assert author_of(row(body="Thank you po, we noted your payment date.")) == "ai"
    assert author_of(row(source="ar", body="Hi dor")) == "ar"
    assert author_of(row(author="ar", body="Overdue balance reminder")) == "ar"  # recorded wins
