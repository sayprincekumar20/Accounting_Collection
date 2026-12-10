from datetime import UTC, datetime

from app.domain.common import dumps, parse_json
from app.domain.cycle import cycle_start, manila_today
from app.domain.live_status import with_live_status


def inv(number, due, bal, status):
    return {
        "invoice_number": number,
        "rule_due_date": due,
        "due_date": due,
        "balance": bal,
        "amount": bal,
        "status": status,
    }


def gw_mart():
    return {
        "client_id": "GW MART___willdrey_ang@yahoo.com",
        "collection_amount": 4866778.98,
        "overdue_total": 3935314.17,
        "current_total": 931464.81,
        "branches_data": dumps(
            [
                {
                    "branch_name": "Gw Mart",
                    "collection_amount": 4866778.98,
                    "overdue_total": 3935314.17,
                    "current_total": 931464.81,
                    "invoice_details": dumps(
                        [
                            inv("33198", "2026-11-25", 931464.81, "CURRENT"),
                            inv("33177", "2026-11-24", 3935314.17, "OVERDUE"),
                        ]
                    ),
                }
            ]
        ),
    }


def test_invoice_due_yesterday_is_overdue_today_and_the_amount_owed_does_not_change():
    r = with_live_status(gw_mart(), "2026-11-26")
    assert r["overdue_total"] == 4866778.98
    assert r["current_total"] == 0
    assert r["collection_amount"] == 4866778.98
    branch = parse_json(r["branches_data"], [])[0]
    assert branch["overdue_total"] == 4866778.98
    statuses = [i["status"] for i in parse_json(branch["invoice_details"], [])]
    assert statuses == ["OVERDUE", "OVERDUE"]


def test_on_its_due_date_it_is_still_current():
    row = gw_mart()
    assert with_live_status(row, "2026-11-25") is row


def test_input_is_not_modified_and_rows_without_current_invoices_are_returned_as_they_are():
    row = gw_mart()
    with_live_status(row, "2026-11-26")
    assert row["overdue_total"] == 3935314.17
    all_overdue = {
        **row,
        "branches_data": dumps([{"invoice_details": dumps([inv("1", "2026-11-01", 5, "OVERDUE")])}]),
    }
    assert with_live_status(all_overdue, "2026-11-26") is all_overdue


def test_manila_day_and_cycle_start():
    assert manila_today(datetime(2026, 11, 25, 16, 30, tzinfo=UTC)) == "2026-11-26"
    assert manila_today(datetime(2026, 11, 25, 15, 30, tzinfo=UTC)) == "2026-11-25"
    # The week runs Monday 00:00 to Sunday 23:59 Manila (Prince, 10 Dec). Wednesday Nov 25 04:00 Manila -> Monday Nov 23
    # 00:00 Manila = Nov 22 16:00 UTC
    assert cycle_start(datetime(2026, 11, 24, 20, 0, tzinfo=UTC)) == datetime(2026, 11, 22, 16, 0, tzinfo=UTC)
    # Sunday Nov 29 23:59 Manila still belongs to that week
    assert cycle_start(datetime(2026, 11, 29, 15, 59, 59, tzinfo=UTC)) == datetime(
        2026, 11, 22, 16, 0, tzinfo=UTC
    )
    # Monday Nov 30 00:00 Manila starts the next one
    assert cycle_start(datetime(2026, 11, 29, 16, 0, tzinfo=UTC)) == datetime(2026, 11, 29, 16, 0, tzinfo=UTC)


def test_an_approval_made_on_the_weekend_counts_for_the_next_week():
    from app.domain.cycle import approval_counts

    week = datetime(2026, 11, 29, 16, 0, tzinfo=UTC)  # Monday Nov 30 00:00 Manila
    assert approval_counts(datetime(2026, 11, 28, 2, 0, tzinfo=UTC), week)  # Saturday Nov 28 10:00 Manila
    assert approval_counts(datetime(2026, 11, 27, 16, 0, tzinfo=UTC), week)  # Saturday 00:00 Manila
    assert not approval_counts(datetime(2026, 11, 27, 15, 59, tzinfo=UTC), week)  # Friday 23:59 Manila
    assert approval_counts(datetime(2026, 12, 1, 2, 0, tzinfo=UTC), week)  # during the week


def test_json_text_matches_javascript_whole_numbers_have_no_decimal_point():
    assert (
        dumps({"balance": 10.0, "amount": 1.12, "list": [300.0, "x"], "name": "Max’s"})
        == '{"balance":10,"amount":1.12,"list":[300,"x"],"name":"Max’s"}'
    )
