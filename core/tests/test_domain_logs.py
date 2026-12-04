from datetime import UTC, datetime

from app.domain.logs import log_row, logged_at

NOW = datetime(2026, 11, 30, 3, 15, 0, 456000, tzinfo=UTC)


def test_the_row_has_the_nine_columns_workflow_24_writes():
    row = log_row(
        {
            "timestamp": "2026-11-30T03:14:59.001Z", "user_name": "María Santos", "session_id": "sess-1", "page": "/escalations",
            "action_id": "diagnose_issue", "kind": "read", "args": '{"issue":"SYSTEM-20261118-070033"}', "status": "OK",
            "result_summary": "diagnose_issue: SYSTEM SYSTEM-20261118-070033",
        },
        NOW,
    )  # fmt: skip
    assert list(row) == [
        "timestamp",
        "user_name",
        "session_id",
        "page",
        "action_id",
        "kind",
        "args",
        "status",
        "result_summary",
    ]
    assert (
        row["args"] == '{"issue":"SYSTEM-20261118-070033"}' and row["timestamp"] == "2026-11-30T03:14:59.001Z"
    )


def test_every_column_is_cut_to_the_length_workflow_24_uses():
    row = log_row(
        {
            k: "x" * 5000
            for k in (
                "timestamp",
                "user_name",
                "session_id",
                "page",
                "action_id",
                "kind",
                "args",
                "status",
                "result_summary",
            )
        },
        NOW,
    )
    assert {k: len(v) for k, v in row.items()} == {
        "timestamp": 40, "user_name": 80, "session_id": 80, "page": 200, "action_id": 60, "kind": 30, "args": 2000, "status": 30, "result_summary": 500,
    }  # fmt: skip


def test_a_missing_timestamp_is_now_in_manila_time_and_missing_text_is_empty():
    row = log_row({"action_id": "client_error", "user_name": "(browser)"}, NOW)
    assert row["timestamp"] == "2026-11-30T11:15:00.456+08:00"
    assert row["page"] == "" and row["args"] == "" and row["status"] == ""


def test_arguments_given_as_an_object_are_written_as_json_text():
    assert log_row({"args": {"a": 1.0, "b": ["x"]}}, NOW)["args"] == '{"a":1,"b":["x"]}'


def test_logged_at_uses_the_dashboards_time_or_now_when_it_cannot_be_read():
    assert logged_at({"timestamp": "2026-11-30T03:14:59.001Z"}, NOW) == datetime(
        2026, 11, 30, 3, 14, 59, 1000, tzinfo=UTC
    )
    assert logged_at({"timestamp": "2026-11-30T11:15:00.456+08:00"}, NOW) == NOW
    assert logged_at({"timestamp": "not a time"}, NOW) is NOW
