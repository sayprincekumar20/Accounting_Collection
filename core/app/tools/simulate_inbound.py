"""Staging only: pretend the ZOHO FORM TEST ACCOUNT sent an SMS, through this backend's own webhook (localhost).

    python -m app.tools.simulate_inbound --text "Hello, can you send my statement?"

The backend answers the event in the background. Outbound sending is locked on staging, so the agent's answer is only
stored (visible in Messages as a kept draft); nothing is sent to anyone. Needs TEST_ACCOUNT_PHONE and SMS_WEBHOOK_SECRETS."""

import argparse
import json
import sys
import time
import urllib.request
from typing import Any

from app.config import Settings, get_settings


def refusal(s: Settings) -> str:
    if s.app_env == "production":
        return "Refusing: this tool is for staging only and never runs in production."
    if not s.test_account_phone:
        return "Set TEST_ACCOUNT_PHONE (the test account's phone, digits with country code) first."
    if not s.sms_webhook_secrets.strip():
        return "SMS_WEBHOOK_SECRETS is not set."
    return ""


def build_event(s: Settings, text: str, message_id: str) -> dict[str, Any]:
    return {
        "event": "incoming_message",
        "secret": s.sms_webhook_secrets.split(",")[0].strip(),
        "phone_id": "simulated-sms",
        "from_number": f"+{s.test_account_phone.lstrip('+')}",
        "content": text,
        "id": message_id,
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--text", default="Hello, can you send me my statement?")
    a = p.parse_args()
    s = get_settings()
    if why := refusal(s):
        print(why)
        return 1
    event = build_event(s, a.text, f"sim-{int(time.time())}")
    req = urllib.request.Request(
        "http://127.0.0.1:8000/v1/webhooks/sms", data=json.dumps(event).encode(),
        headers={"Content-Type": "application/json"},
    )  # fmt: skip
    with urllib.request.urlopen(req, timeout=15) as r:
        print(f"webhook answered {r.status}. The reply is made in the background (about 10 seconds).")
    print("Look in Messages on the staging dashboard (SMS tab, ZOHO FORM TEST ACCOUNT). Nothing was sent.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
