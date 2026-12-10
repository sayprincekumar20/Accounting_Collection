"""Points Grace's webhooks (the end-of-call report and her live tools) at the backend instead of n8n.

Only the server addresses and the secret header change; the prompt, voice, model and every other setting stay as they
are. The secret is read from VOICE_WEBHOOK_SECRET and is never printed. Shows the plan first; changes nothing without
--apply. Running it again changes nothing.

    python -m app.tools.vapi_repoint            # show what would change
    python -m app.tools.vapi_repoint --apply    # change it, then read it back
"""

import argparse
import copy
import sys
from typing import Any

import httpx

API = "https://api.vapi.ai"
END_OF_CALL = "/v1/webhooks/voice/end-of-call"
TOOLS = {  # the n8n webhook path -> the backend path
    "voice-tool-record-promise": "/v1/webhooks/voice/tool/record-promise",
    "voice-tool-notify-ar": "/v1/webhooks/voice/tool/notify-ar",
    "voice-tool-flag-account": "/v1/webhooks/voice/tool/flag-account",
    "voice-tool-send-statement-email": "/v1/webhooks/voice/tool/send-statement-email",
}


def _point(server: dict[str, Any], url: str, secret: str) -> dict[str, Any]:
    out = dict(server)
    out["url"] = url
    if secret:
        out["headers"] = {**(server.get("headers") or {}), "x-vapi-secret": secret}
    return out


def plan(assistant: dict[str, Any], base: str, secret: str) -> tuple[dict[str, Any], list[str]]:
    """The PATCH body (server + model) and a readable list of changes (addresses only, never the secret)."""
    base = base.rstrip("/")
    changes: list[str] = []
    server = dict(assistant.get("server") or {})
    want = base + END_OF_CALL
    new_server = _point(server, want, secret)
    if new_server != server:
        changes.append(f"assistant server: {server.get('url', '(none)')} -> {want}")
    model = copy.deepcopy(assistant.get("model") or {})
    for t in model.get("tools") or []:
        srv = t.get("server")
        if not srv or not srv.get("url"):
            continue
        name = (t.get("function") or {}).get("name") or t.get("type")
        url = str(srv["url"])
        target = next((base + path for key, path in TOOLS.items() if url.rstrip("/").endswith(key)), None)
        if target is None and url.startswith(base + "/v1/webhooks/voice/tool/"):
            target = url
        if target is None:
            changes.append(f"NOT MOVED (unknown address) {name}: {url}")
            continue
        moved = _point(srv, target, secret)
        if moved != srv:
            changes.append(f"tool {name}: {url} -> {target}")
            t["server"] = moved
    return {"server": new_server, "model": model}, changes


def _urls(a: dict[str, Any]) -> list[str]:
    out = [f"assistant server: {(a.get('server') or {}).get('url')}"]
    for t in (a.get("model") or {}).get("tools") or []:
        if (t.get("server") or {}).get("url"):
            out.append(f"tool {(t.get('function') or {}).get('name')}: {t['server']['url']}")
    return out


def main() -> int:
    from app.config import get_settings

    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument("--apply", action="store_true", help="make the change (default: only show it)")
    args = parser.parse_args()
    s = get_settings()
    missing = [n for n, v in (("VAPI_API_KEY", s.vapi_api_key), ("VAPI_ASSISTANT_ID", s.vapi_assistant_id),
                              ("PUBLIC_BASE_URL", s.public_base_url), ("VOICE_WEBHOOK_SECRET", s.voice_webhook_secret))
               if not v]  # fmt: skip
    if missing:
        print("Not set:", ", ".join(missing))
        return 1
    secret = s.voice_webhook_secret.split(",")[0].strip()
    headers = {"Authorization": f"Bearer {s.vapi_api_key}"}
    with httpx.Client(timeout=30) as http:
        r = http.get(f"{API}/assistant/{s.vapi_assistant_id}", headers=headers)
        r.raise_for_status()
        current = r.json()
        print(f"Assistant: {current.get('name')}")
        body, changes = plan(current, s.public_base_url, secret)
        if not changes:
            print("Nothing to change: every address already points to the backend.")
            return 0
        print("\n".join(changes))
        if not args.apply:
            print("\nNothing changed. Run again with --apply to make these changes.")
            return 0
        p = http.patch(f"{API}/assistant/{s.vapi_assistant_id}", headers=headers, json=body)
        if p.status_code >= 400:
            print(f"Vapi refused the change ({p.status_code}): {p.text[:300]}")
            return 1
        after = http.get(f"{API}/assistant/{s.vapi_assistant_id}", headers=headers).json()
        print("\nDone. Grace now sends to:")
        print("\n".join(_urls(after)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
