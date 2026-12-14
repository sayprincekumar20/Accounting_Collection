"""Check that a deployment of the backend is healthy and SAFE before anything is switched on.

    python -m app.tools.preflight      # read-only checks

Exit code 0 = no FAIL.
"""

import argparse
import os
import sys
from dataclasses import dataclass
from pathlib import Path

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.config import Settings, get_settings
from app.db import get_engine
from app.models import FeatureSwitch

TEST_CLIENT_ID = "ZOHO FORM TEST ACCOUNT___pk8543264@gmail.com"
EXPECTED_SWITCHES = 7


@dataclass
class Check:
    status: str  # PASS | WARN | FAIL | SKIP
    name: str
    detail: str = ""


def _find_home(candidates: list[Path]) -> Path | None:
    """The folder that holds alembic.ini and migrations/: /srv in the container, the project folder in development."""
    for folder in candidates:
        if (folder / "alembic.ini").is_file() and (folder / "migrations" / "versions").is_dir():
            return folder
    return None


def _head_revision() -> str | None:
    """The newest migration the code knows, or None when the migrations folder cannot be found."""
    candidates = [Path(p) for p in [os.environ.get("CORE_HOME", "")] if p]
    candidates += [Path.cwd(), Path("/srv"), Path(__file__).resolve().parents[2]]
    home = _find_home(candidates)
    if home is None:
        return None
    config = Config(str(home / "alembic.ini"))
    config.set_main_option("script_location", str(home / "migrations"))
    return ScriptDirectory.from_config(config).get_current_head() or ""


def run_checks(session: Session, settings: Settings) -> list[Check]:
    out: list[Check] = []

    # 1. the outbound lock must be on
    if settings.outbound_enabled:
        out.append(
            Check(
                "FAIL",
                "outbound lock",
                "OUTBOUND_ENABLED is on: this backend could send messages or place calls",
            )
        )
    else:
        out.append(
            Check("PASS", "outbound lock", "locked: this backend cannot send a message or place a call")
        )

    # 2. the service key
    key = settings.service_api_key
    if not key:
        out.append(
            Check("FAIL", "service key", "SERVICE_API_KEY is not set: every protected endpoint refuses")
        )
    elif len(key) < 24:
        out.append(Check("WARN", "service key", "SERVICE_API_KEY is short: use 32 or more random characters"))
    else:
        out.append(Check("PASS", "service key", "set"))

    # 3. the API documentation pages are hidden outside development
    out.append(
        Check("PASS", "API docs", f"hidden (APP_ENV={settings.app_env})")
        if settings.app_env != "dev"
        else Check(
            "WARN", "API docs", "visible because APP_ENV=dev: set APP_ENV=staging or production on a server"
        )
    )

    # 4. database and migrations
    try:
        session.execute(text("select 1"))
    except Exception as exc:
        out.append(Check("FAIL", "database", f"not usable: {str(exc)[:120]}"))
        return out
    try:
        current = session.execute(text("select version_num from alembic_version")).scalar()
    except Exception:
        session.rollback()
        out.append(Check("FAIL", "database", "reachable, but the migrations have not been applied"))
        return out
    head = _head_revision()
    if head is None:
        out.append(
            Check(
                "WARN",
                "database",
                f"reachable, migrations at {current} (the migrations folder was not found, so the version was not compared)",
            )
        )
    elif current == head:
        out.append(Check("PASS", "database", f"reachable, migrations up to date ({current})"))
    else:
        out.append(Check("FAIL", "database", f"migrations are at {current}, the code expects {head}"))

    # 5. switches
    modes: dict[str, int] = {}
    rows = session.query(FeatureSwitch).all()
    for r in rows:
        modes[r.mode] = modes.get(r.mode, 0) + 1
    summary = ", ".join(f"{n} on {m}" for m, n in sorted(modes.items()))
    if len(rows) < EXPECTED_SWITCHES:
        out.append(Check("FAIL", "switches", f"found {len(rows)}, expected {EXPECTED_SWITCHES}"))
    elif modes.get("core"):
        out.append(Check("WARN", "switches", f"{summary}: a piece is already doing the work for real"))
    else:
        out.append(Check("PASS", "switches", summary))

    return out


def render(checks: list[Check]) -> str:
    return "\n".join(f"[{c.status:4s}] {c.name:18s} {c.detail}" for c in checks)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.parse_args(argv)
    settings = get_settings()
    with Session(get_engine()) as session:
        checks = run_checks(session, settings)
    print(render(checks))
    return 1 if any(c.status == "FAIL" for c in checks) else 0


if __name__ == "__main__":
    sys.exit(main())
