"""Execution logs and system health for the dashboard (API key)."""

from datetime import datetime

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import require_api_key
from app.config import get_settings
from app.db.session import get_db
from app.services import exec_logs

router = APIRouter(prefix="/v1/logs", tags=["logs"], dependencies=[Depends(require_api_key)])


@router.get("")
def list_logs(level: str | None = None, min_level: str | None = None,
              component: str | None = None, event: str | None = None,
              q: str | None = Query(None, max_length=100), job_id: str | None = None,
              account_id: str | None = None, batch_id: str | None = None,
              since: datetime | None = None, until: datetime | None = None,
              before_id: int | None = None, limit: int = Query(100, ge=1, le=500),
              db: Session = Depends(get_db)) -> dict:
    return exec_logs.search(db, level=level, min_level=min_level, component=component,
                            event=event, q=q, job_id=job_id, account_id=account_id,
                            batch_id=batch_id, since=since, until=until, before_id=before_id,
                            limit=limit)


@router.get("/health")
def system_health(db: Session = Depends(get_db)) -> dict:
    return exec_logs.health(db, get_settings())
