"""Runs the reply agent once on a made-up client message and prints the draft. TEST ACCOUNT ONLY, nothing is sent.

Docker Terminal (one line, no quotes):
    python -m app.tools.try_reply we will pay on friday
It uses the real OpenAI model and read-only Zoho, stores the draft in the database (status draft) and prints it.
"""

import json
import sys
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.graph import run_agent
from app.config import get_settings
from app.db import get_engine
from app.domain.approval_scope import multibranch_client_ids
from app.domain.approvals import company_key
from app.models import Escalation, ReplyDraft
from app.services import context as svc

TEST_ACCOUNT = "zoho form test account"
TEST_CLIENT_ID = "ZOHO FORM TEST ACCOUNT___pk8543264@gmail.com"


def run(
    session: Session,
    *,
    model: Any,
    zoho: Any,
    clients: list[dict[str, Any]],
    message: str,
    channel: str = "email",
) -> dict[str, Any]:
    client = next((c for c in clients if TEST_ACCOUNT in str(c.get("client_name", "")).lower()), None)
    if client is None:
        # Fully paid, so it is not a collectible client: use a bare record (no invoices) to test the conversation rules.
        client = {
            "client_id": TEST_CLIENT_ID, "client_name": "ZOHO FORM TEST ACCOUNT", "internal_account": False,
            "sales_team": True, "collection_amount": 0, "branches": [{"branch_name": "ZOHO FORM TEST ACCOUNT", "details": []}],
        }  # fmt: skip
    cid = client["client_id"]
    # A test run must not be held back by a case an earlier test run opened: close the test account's open cases.
    for e in session.scalars(
        select(Escalation).where(Escalation.client_id == cid, Escalation.status != "resolved")
    ):
        e.status, e.resolved_at = "resolved", datetime.now(UTC)
    session.commit()
    message_id, _ = svc.add_message(
        session, actor="try_reply", client_id=cid,
        data={"channel": channel, "direction": "in", "body": message, "source": "try_reply"},
    )  # fmt: skip
    res = run_agent(
        session, model=model, client=client, channel=channel, message=message, zoho=zoho, actor="try_reply"
    )
    session.add(ReplyDraft(
        client_id=cid, company_key=company_key(cid), channel=channel, inbound_message_id=message_id,
        reply_text=res["reply_text"], status="suppressed" if res["suppressed"] else "draft", summary=res["summary"],
        notified_ar=res["notified_ar"], promise_recorded=res["promise_recorded"], guard_notes=res["guard_notes"],
        tool_log=res["tool_log"], model=str(getattr(model, "model_name", "")),
    ))  # fmt: skip
    session.commit()
    return {"client": cid, "reply_text": res["reply_text"], "suppressed": res["suppressed"],
            "tools_used": [(t["name"], t["ok"]) for t in res["tool_log"]], "guard_notes": res["guard_notes"],
            "summary": res["summary"], "at": datetime.now(UTC).isoformat()}  # fmt: skip


def main() -> None:
    from langchain_openai import ChatOpenAI

    from app.api.contacts import build_clients
    from app.zoho_client import ZohoClient

    message = " ".join(sys.argv[1:]).strip()
    if not message:
        raise SystemExit(
            "Type the client's message after the command, for example: python -m app.tools.try_reply we will pay on friday"
        )
    s = get_settings()
    if not s.openai_api_key:
        raise SystemExit("OPENAI_API_KEY is not set on this service.")
    with Session(get_engine()) as session:
        clients = build_clients(session, s, datetime.now(UTC).date().isoformat())
        multi = multibranch_client_ids(clients)
        for c in clients:
            c["_multibranch"] = c["client_id"] in multi
        out = run(
            session,
            model=ChatOpenAI(model=s.openai_model, api_key=s.openai_api_key, timeout=60),
            zoho=ZohoClient(s),
            clients=clients,
            message=message,
        )
    print(json.dumps(out, indent=2, default=str))


if __name__ == "__main__":
    main()
