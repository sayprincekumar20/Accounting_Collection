"""Draft bills from the Finance Hub: what is locked or unsettled, and unlocking after a check.

python -m app.tools.bill_writes status
python -m app.tools.bill_writes unlock --by "Prince"
"""

import argparse
import json

from sqlalchemy import func, select

from app import audit
from app.bill_save import lock_reason, set_lock
from app.db import _session_factory
from app.models import BillWrite


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser()
    sub = p.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("unlock").add_argument("--by", required=True)
    a = p.parse_args(argv)
    with _session_factory()() as s:
        if a.cmd == "unlock":
            was = lock_reason(s)
            set_lock(s, None, a.by[:80])
            audit.record(s, actor=a.by[:80], action="bill.writes.unlocked", detail={"was": was})
            s.commit()
        counts = dict(s.execute(select(BillWrite.state, func.count()).group_by(BillWrite.state)).all())
        open_ = s.execute(
            select(BillWrite.bill_number, BillWrite.action, BillWrite.state, BillWrite.actor, BillWrite.error)
            .where(BillWrite.state.in_(("sent", "unknown", "not_draft")))
            .order_by(BillWrite.id.desc())
            .limit(20)
        ).all()
        print(json.dumps({"locked": lock_reason(s), "saves": counts, "to_check": [list(r) for r in open_]}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
