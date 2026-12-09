"""Reads the collections mailbox (READ-ONLY) and makes a reply DRAFT for each client reply. Nothing is sent.

Docker Terminal, one line, no quotes:
    python -m app.tools.gmail_intake              (look only: shows what it WOULD answer, changes nothing)
    python -m app.tools.gmail_intake --run        (answers: stores the messages and draft replies, uses OpenAI)
    python -m app.tools.gmail_intake --run --hours 6 --limit 20
    python -m app.tools.gmail_intake --include-test-account   (staging only: also answers ZOHO FORM TEST ACCOUNT)
Needs GMAIL_* and OPENAI_API_KEY on this service. It never marks, labels or sends mail.
"""

import argparse
import json
import sys
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from app.agent.service import handle_inbound
from app.config import get_settings
from app.db import get_engine
from app.domain.approval_scope import multibranch_client_ids
from app.domain.test_account import with_test_account
from app.intake.gmail import GmailClient, run_intake
from app.intake.threads import inbound_args, make_thread_lookup


def main() -> None:
    from langchain_openai import ChatOpenAI

    from app.api.contacts import build_clients
    from app.zoho_client import ZohoClient

    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--run", action="store_true", help="answer for real (default: look only)")
    p.add_argument("--hours", type=int, default=24)
    p.add_argument("--limit", type=int, default=30)
    p.add_argument(
        "--include-test-account", action="store_true", help="staging only: treat the test account as a client"
    )
    a = p.parse_args()
    s = get_settings()
    gmail = GmailClient(s)
    if not gmail.configured():
        raise SystemExit(
            "GMAIL_CLIENT_ID, GMAIL_CLIENT_SECRET and GMAIL_REFRESH_TOKEN are not all set on this service."
        )
    if a.run and not s.openai_api_key:
        raise SystemExit("OPENAI_API_KEY is not set on this service.")
    with Session(get_engine()) as session:
        clients = build_clients(session, s, datetime.now(UTC).date().isoformat())
        if a.include_test_account:
            clients = with_test_account(clients, s.app_env, s.test_account_phone)
        multi = multibranch_client_ids(clients)
        for c in clients:
            c["_multibranch"] = c["client_id"] in multi
        model = ChatOpenAI(model=s.openai_model, api_key=s.openai_api_key, timeout=60) if a.run else None
        zoho = ZohoClient(s) if a.run else None

        def handle(client, msg):  # type: ignore[no-untyped-def]
            # the manual tool never sends: it only stores the message and the agent's answer
            return handle_inbound(session, model=model, zoho=zoho, client=client, channel="email",
                                  **inbound_args(client, msg))  # fmt: skip

        out = run_intake(gmail, clients=clients, handle=handle, own_address=s.gmail_business_email,
                         since_hours=a.hours, limit=a.limit, dry_run=not a.run,
                         thread_lookup=make_thread_lookup(session))  # fmt: skip
    print(json.dumps(out, indent=2, default=str))
    if not a.run:
        print("Looked only. Add --run to make draft replies.")


if __name__ == "__main__":
    sys.exit(main())
