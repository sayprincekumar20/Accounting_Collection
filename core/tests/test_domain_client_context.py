from datetime import UTC, date, datetime, timedelta

from app.domain.client_context import build_context, build_note, mark_promise_status

TODAY = date(2026, 12, 4)


def promise(d, status="open", reason="payment_promise"):
    return {"promise_date": d, "status": status, "reason": reason, "channel": "email"}


def msg(i, direction="in", channel="email"):
    return {
        "id": i,
        "direction": direction,
        "channel": channel,
        "body": f"m{i}",
        "occurred_at": datetime(2026, 12, 1, tzinfo=UTC) + timedelta(hours=i),
    }


def test_note_counts_kept_and_broken_promises():
    note = build_note(
        [],
        [
            promise(date(2026, 11, 1), "kept"),
            promise(date(2026, 11, 8), "broken"),
            promise(date(2026, 11, 15), "broken"),
        ],
        [],
        today=TODAY,
    )
    assert "1 kept" in note and "2 broken" in note


def test_note_capped_1200_chars():
    esc = [{"reason": "x" * 300, "status": "open", "channel": "email"} for _ in range(20)]
    assert len(build_note([msg(1)], [], esc, today=TODAY)) <= 1200


def test_empty_inputs_give_empty_note():
    assert build_note([], [], [], today=TODAY) == ""


def test_note_mentions_open_dispute_and_last_contact():
    note = build_note(
        [msg(1)], [], [{"reason": "disputes DR 4412", "status": "open", "channel": "email"}], today=TODAY
    )
    assert "disputes DR 4412" in note and "email" in note


def test_context_limits_10_messages_3_cycles():
    history = [{"cycle_start": datetime(2026, 12, 2, tzinfo=UTC) - timedelta(days=7 * i)} for i in range(5)]
    ctx = build_context(
        scope={},
        messages=[msg(i) for i in range(12)],
        promises=[],
        escalations=[],
        history=history,
        note="",
        today=TODAY,
    )
    assert len(ctx["last_messages"]) == 10
    assert ctx["last_messages"][0]["id"] == 11
    assert len(ctx["history"]) == 3


def test_open_promise_is_latest_open_future_one():
    ctx = build_context(
        scope={},
        messages=[],
        escalations=[],
        history=[],
        note="",
        today=TODAY,
        promises=[
            promise(date(2026, 12, 10)),
            promise(date(2026, 12, 20)),
            promise(date(2026, 11, 1), "broken"),
        ],
    )
    assert ctx["open_promise"]["promise_date"] == date(2026, 12, 20)


def test_context_empty_client():
    ctx = build_context(scope={}, messages=[], promises=[], escalations=[], history=[], note="", today=TODAY)
    assert ctx["last_messages"] == [] and ctx["open_promise"] is None and ctx["note"] == ""
    assert ctx["as_of"] == "2026-12-04"


def test_open_escalations_only():
    ctx = build_context(
        scope={},
        messages=[],
        promises=[],
        history=[],
        note="",
        today=TODAY,
        escalations=[{"ref": "a", "status": "open"}, {"ref": "b", "status": "resolved"}],
    )
    assert [e["ref"] for e in ctx["escalations_open"]] == ["a"]


def test_promise_past_date_unpaid_is_broken():
    assert mark_promise_status(promise(date(2026, 12, 1)), paid=False, today=TODAY) == "broken"
    assert mark_promise_status(promise(date(2026, 12, 1)), paid=True, today=TODAY) == "kept"
    assert mark_promise_status(promise(date(2026, 12, 9)), paid=False, today=TODAY) == "open"
