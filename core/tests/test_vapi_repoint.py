"""Moving Grace's webhooks from n8n to the backend: only the addresses and the secret header change."""

from app.tools.vapi_repoint import plan

BASE = "https://accounting.rareglobalfood.com"
N8N = "https://rareglobalfood.app.n8n.cloud/webhook/"


def grace():
    def tool(name, path):
        return {"type": "function", "server": {"url": N8N + path}, "function": {"name": name}}

    return {
        "server": {"url": N8N + "voice-call-ended", "timeoutSeconds": 15},
        "model": {
            "model": "gpt-4.1",
            "messages": [{"role": "system", "content": "prompt"}],
            "tools": [
                tool("record_payment_promise", "voice-tool-record-promise"),
                tool("notify_ar_team", "voice-tool-notify-ar"),
                tool("flag_account", "voice-tool-flag-account"),
                {"type": "endCall"},
            ],
        },
    }


def test_every_n8n_address_moves_to_the_backend_with_the_secret_header():
    body, changes = plan(grace(), BASE, "s3cret")
    urls = [t["server"]["url"] for t in body["model"]["tools"] if "server" in t]
    assert urls == [
        BASE + "/v1/webhooks/voice/tool/record-promise",
        BASE + "/v1/webhooks/voice/tool/notify-ar",
        BASE + "/v1/webhooks/voice/tool/flag-account",
    ]
    assert body["server"]["url"] == BASE + "/v1/webhooks/voice/end-of-call"
    assert body["server"]["timeoutSeconds"] == 15
    assert all(
        t["server"]["headers"] == {"x-vapi-secret": "s3cret"} for t in body["model"]["tools"] if "server" in t
    )
    assert body["server"]["headers"] == {"x-vapi-secret": "s3cret"}
    assert len(changes) == 4 and not any("s3cret" in c for c in changes)


def test_the_prompt_model_and_end_call_tool_are_kept_unchanged():
    body, _ = plan(grace(), BASE, "s")
    assert body["model"]["messages"] == [{"role": "system", "content": "prompt"}]
    assert body["model"]["model"] == "gpt-4.1" and body["model"]["tools"][3] == {"type": "endCall"}


def test_an_unknown_n8n_tool_address_is_left_alone_and_reported():
    g = grace()
    g["model"]["tools"][0]["server"]["url"] = N8N + "something-else"
    body, changes = plan(g, BASE, "s")
    assert body["model"]["tools"][0]["server"]["url"] == N8N + "something-else"
    assert any("NOT MOVED" in c for c in changes)


def test_running_it_again_changes_nothing():
    first, _ = plan(grace(), BASE, "s")
    again, changes = plan(first, BASE, "s")
    assert again == first and changes == []
