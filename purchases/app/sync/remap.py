"""Rebuild the mapped columns and links of a module from the Zoho data already stored in `raw`: no Zoho calls.

Used when a mapping is corrected, or when a record a row links to (e.g. an item's purchase account) arrives later."""

import datetime as dt
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.sync.importer import _links
from app.sync.reference import Ctx
from app.sync.specs import SPECS


def remap_module(session: Session, module: str, org: str, actor: str, batch: int = 500) -> dict[str, Any]:
    spec = SPECS[module]
    ctx = Ctx(session=session, org=org, now=dt.datetime.now(dt.UTC), links=_links(session, org))
    changed = seen = 0
    last_id = 0
    while True:
        rows = list(
            session.scalars(
                select(spec.model)
                .where(spec.model.zoho_org_id == org, spec.model.id > last_id)
                .order_by(spec.model.id)
                .limit(batch)
            )
        )
        if not rows:
            break
        for row in rows:
            seen += 1
            fields = spec.fields(row.raw or {}, ctx)
            diff = {k: v for k, v in fields.items() if getattr(row, k) != v}
            if diff:
                for k, v in diff.items():
                    setattr(row, k, v)
                changed += 1
            if spec.children and spec.detail_key and module != "vendors":
                spec.children(ctx, row, row.raw or {})  # lines and allocations, rebuilt from stored data
            last_id = row.id
        session.commit()
        ctx.links = _links(session, org)
    audit.record(session, actor=actor, action="purchases.remap", subject_type="module", subject_id=module,
                 detail={"rows": seen, "changed": changed})  # fmt: skip
    session.commit()
    return {"module": module, "rows": seen, "changed": changed, "zoho_calls": 0}
