"""Daily and weekly (Monday-Sunday, Manila) reports. Read-only: nothing is written, sent or changed."""

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.db import get_session
from app.models import WeeklyRemark
from app.reports.window import day_window, week_window, window_report
from app.security import require_service

router = APIRouter(prefix="/v1/reports", tags=["reports"], dependencies=[Depends(require_service)])


@router.get("/daily")
def daily(
    day: date = Query(alias="date"), include_test: bool = True, session: Session = Depends(get_session)
) -> dict[str, Any]:
    """include_test=false leaves the test account out; by default it counts like any client (Prince, 17 Dec)."""
    return {"date": day.isoformat(), **window_report(session, *day_window(day), include_test=include_test)}


@router.get("/weekly")
def weekly(
    week: date = Query(), include_test: bool = True, session: Session = Depends(get_session)
) -> dict[str, Any]:
    """`week` may be any day of the week; the report covers its Monday 00:00 to Sunday 23:59 Manila."""
    monday = week - timedelta(days=week.weekday())
    out = window_report(session, *week_window(monday), include_test=include_test)
    days = []
    for i in range(7):
        d = monday + timedelta(days=i)
        day_out = window_report(session, *day_window(d), include_test=include_test)
        days.append({"date": d.isoformat(), "summary": day_out["summary"]})
    previous = window_report(session, *week_window(monday - timedelta(days=7)), include_test=include_test)[
        "summary"
    ]
    return {
        "week_start": monday.isoformat(),
        "week_end": (monday + timedelta(days=6)).isoformat(),
        **out,
        "days": days,
        "previous": previous,
    }


class RemarkRow(BaseModel):
    client_id: str
    invoice_number: str
    remarks: str = ""


class RemarkRows(BaseModel):
    rows: list[RemarkRow]


@router.post("/weekly/remarks")
def save_weekly_remarks(
    body: RemarkRows, week: date = Query(), session: Session = Depends(get_session)
) -> dict[str, Any]:
    """The remarks of this week's AR report, kept for its Monday (read next week as 'remarks from last week')."""
    monday = week - timedelta(days=week.weekday())
    saved = 0
    for r in body.rows:
        if not r.client_id.strip() or not r.invoice_number.strip():
            continue
        stmt = insert(WeeklyRemark).values(
            client_id=r.client_id[:250],
            invoice_number=r.invoice_number[:60],
            week=monday,
            remarks=r.remarks[:500],
        )
        session.execute(
            stmt.on_conflict_do_update(
                constraint="uq_weekly_remarks", set_={"remarks": stmt.excluded.remarks}
            )
        )
        saved += 1
    session.commit()
    return {"week": monday.isoformat(), "saved": saved}
