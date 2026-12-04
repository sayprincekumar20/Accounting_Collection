"""Look at the switches and move a piece between n8n, shadow and core, from the server's terminal.

    python -m app.tools.switch list
    python -m app.tools.switch set wave1.approvals shadow --by "Prince Kumar"
    python -m app.tools.switch set wave1.approvals core --by "Prince Kumar" --confirm-live

shadow = n8n still does the work and the backend only works out what it would do (nothing is changed).
core   = the backend does the work. Moving to core needs --confirm-live on purpose.
Every change is written to the audit log with the name given in --by.
"""

import argparse
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_engine
from app.models import FeatureSwitch
from app.services.switches import MODES, UnknownSwitch, change_switch


def list_switches(session: Session) -> list[str]:
    rows = session.scalars(select(FeatureSwitch).order_by(FeatureSwitch.key)).all()
    return [f"{r.key:28s} {r.mode:7s} {r.note}" for r in rows]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    setter = sub.add_parser("set")
    setter.add_argument("key")
    setter.add_argument("mode", choices=MODES)
    setter.add_argument("--by", required=True, help="your name, written to the audit log")
    setter.add_argument("--note", default="")
    setter.add_argument("--confirm-live", action="store_true", help="required to move a piece to core")
    args = parser.parse_args(argv)

    with Session(get_engine()) as session:
        if args.command == "list":
            print("\n".join(list_switches(session)))
            return 0
        if args.mode == "core" and not args.confirm_live:
            print(
                "Moving to core means the backend does the work for real. Add --confirm-live to do it.",
                file=sys.stderr,
            )
            return 2
        try:
            row = change_switch(
                session, key=args.key, mode=args.mode, actor=args.by.strip()[:80], note=args.note
            )
        except UnknownSwitch:
            print(f"unknown switch: {args.key}", file=sys.stderr)
            return 2
        print(f"{row.key} is now {row.mode} (changed by {row.updated_by})")
        return 0


if __name__ == "__main__":
    sys.exit(main())
