"""Daily and weekly (Monday-Sunday, Manila) reports. Read-only: nothing is written, sent or changed."""

from datetime import date, timedelta
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.db import get_session
from app.reports.window import day_window, week_window, window_report
from app.security import require_service

router = APIRouter(prefix="/v1/reports", tags=["reports"], dependencies=[Depends(require_service)])


@router.get("/daily")
def daily(day: date = Query(alias="date"), session: Session = Depends(get_session)) -> dict[str, Any]:
    return {"date": day.isoformat(), **window_report(session, *day_window(day))}


@router.get("/weekly")
def weekly(week: date = Query(), session: Session = Depends(get_session)) -> dict[str, Any]:
    """`week` may be any day of the week; the report covers its Monday 00:00 to Sunday 23:59 Manila."""
    monday = week - timedelta(days=week.weekday())
    out = window_report(session, *week_window(monday))
    days = []
    for i in range(7):
        d = monday + timedelta(days=i)
        days.append({"date": d.isoformat(), "summary": window_report(session, *day_window(d))["summary"]})
    previous = window_report(session, *week_window(monday - timedelta(days=7)))["summary"]
    return {
        "week_start": monday.isoformat(),
        "week_end": (monday + timedelta(days=6)).isoformat(),
        **out,
        "days": days,
        "previous": previous,
    }
