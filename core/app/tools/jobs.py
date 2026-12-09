"""Look at the scheduled jobs and switch one on or off, from the server's terminal.

    python -m app.tools.jobs list
    python -m app.tools.jobs on text_release --by "Prince Kumar"
    python -m app.tools.jobs on text_release --every 10 --by "Prince Kumar"   # also set how often it runs
    python -m app.tools.jobs off text_release --by "Prince Kumar"

A job only runs when the scheduler is on (ENGINE_SCHEDULER_ENABLED=true) and the job is ON here. Texts and calls still
need OUTBOUND_ENABLED=true to leave the server. Every change is written to the audit log with the name given in --by.
"""

import argparse
import sys

from sqlalchemy import select
from sqlalchemy.orm import Session

from app import audit
from app.db import get_engine
from app.engine.scheduler import JOBS, _seed
from app.models import EngineSchedule

DAYS = "Mon Tue Wed Thu Fri Sat Sun".split()


def describe(row: EngineSchedule) -> str:
    days = ",".join(DAYS[d] for d in row.days)
    return f"{row.job:18s} {'ON ' if row.enabled else 'off'}  {days:24s} {row.start_time}-{row.end_time} every {row.every_minutes} min ({row.tz})"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list")
    for name in ("on", "off"):
        p = sub.add_parser(name)
        p.add_argument("job")
        if name == "on":
            p.add_argument(
                "--every", type=int, help="run every this many minutes (changes the job's schedule)"
            )
        p.add_argument("--by", required=True, help="your name, written to the audit log")
    args = parser.parse_args(argv)

    with Session(get_engine()) as session:
        _seed(session)
        if args.command == "list":
            for row in session.scalars(select(EngineSchedule).order_by(EngineSchedule.job)):
                print(describe(row))
            return 0
        row = session.get(EngineSchedule, args.job) if args.job in JOBS else None
        if row is None:
            print(f"unknown job: {args.job}", file=sys.stderr)
            return 2
        every = getattr(args, "every", None)
        if every is not None and every < 1:
            print("--every must be at least 1 minute", file=sys.stderr)
            return 2
        row.enabled = args.command == "on"
        if every is not None:
            row.every_minutes = every
        audit.record(
            session,
            actor=args.by.strip()[:80],
            action="job.switched",
            subject_type="job",
            subject_id=row.job,
            detail={"job": row.job, "enabled": row.enabled} | ({"every_minutes": every} if every else {}),
        )
        session.commit()
        print(f"{row.job} is now {'ON' if row.enabled else 'off'} (changed by {args.by.strip()[:80]})")
        return 0


if __name__ == "__main__":
    sys.exit(main())
