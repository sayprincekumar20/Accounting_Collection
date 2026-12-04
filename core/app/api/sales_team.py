"""The CRM 'Sales Team' group: who is in it. Read-only towards Zoho (needs the read scopes
ZohoCRM.settings.user_groups.READ and ZohoCRM.users.READ on the refresh token)."""

import time
from datetime import UTC, datetime
from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.api import zoho as zoho_api
from app.config import Settings, get_settings
from app.db import get_session
from app.domain.sales_team import members_of, name_key
from app.models import AuditLog, SalesTeamMember
from app.security import acting_user, require_service
from app.switch_gate import require_core_or_dry_run
from app.zoho_client import ZohoError, direct_enabled

router = APIRouter(prefix="/v1", tags=["sales-team"], dependencies=[Depends(require_service)])
SWITCH = "wave2.zoho_sync"


class SalesTeamSyncRequest(BaseModel):
    dry_run: bool = False
    group: str = "Sales Team"


@router.post("/sales-team/sync")
def sync_sales_team(
    body: SalesTeamSyncRequest, session: Session = Depends(get_session), user: str = Depends(acting_user),
    settings: Settings = Depends(get_settings),
) -> dict[str, Any]:  # fmt: skip
    """Reads every active CRM user and their groups, and keeps the members of the Sales Team. If nobody is found the
    stored list is left as it is (a wrong group name or a missing scope must not make every client 'not in sales')."""
    require_core_or_dry_run(session, SWITCH, body.dry_run)
    if not direct_enabled(settings):
        raise HTTPException(status_code=503, detail="The Zoho keys (ZOHO_CLIENT_ID, ...) are not configured")
    zoho = zoho_api.zoho_factory(settings)
    try:
        users = zoho.users()
        groups: dict[str, list[str]] = {}
        for n, u in enumerate(users):
            if n and settings.zoho_call_gap_seconds:
                time.sleep(settings.zoho_call_gap_seconds)
            groups[str(u.get("id"))] = zoho.user_group_names(str(u.get("id")))
    except (httpx.HTTPError, ZohoError, KeyError) as exc:
        raise HTTPException(status_code=502, detail=f"Zoho could not be read: {str(exc)[:150]}") from exc
    members = members_of(body.group, users, groups)
    summary = {"group": body.group, "active_users": len(users), "members": len(members),
               "group_names_seen": sorted({g for names in groups.values() for g in names})[:30]}  # fmt: skip
    if body.dry_run:
        return {"dry_run": True, **summary}
    if not members:
        raise HTTPException(status_code=409, detail=f"No user belongs to a group called '{body.group}'. Nothing was changed. Groups seen: {summary['group_names_seen']}")  # fmt: skip
    session.execute(delete(SalesTeamMember))
    for m in members:
        session.merge(SalesTeamMember(name_key=name_key(m["full_name"]), full_name=m["full_name"],
                                      user_id=m["user_id"], synced_at=datetime.now(UTC)))  # fmt: skip
    session.add(AuditLog(actor=user, action="sales_team.sync", subject_type="sales_team", detail=summary))
    try:
        session.commit()
    except SQLAlchemyError as exc:
        session.rollback()
        raise HTTPException(
            status_code=500, detail=f"Saving failed: {type(exc).__name__}: {str(exc)[:300]}"
        ) from exc
    return summary


@router.get("/sales-team")
def sales_team(session: Session = Depends(get_session)) -> dict[str, Any]:
    rows = sorted(m.full_name for m in session.scalars(select(SalesTeamMember)))
    return {"members": len(rows), "names": rows}
