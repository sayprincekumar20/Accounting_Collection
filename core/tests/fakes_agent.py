from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class ScriptedModel(BaseChatModel):
    """Plays back a fixed list of AI turns; each turn is (text, [(tool_name, args), ...])."""

    script: list[Any]
    cursor: int = 0
    seen: list[Any] = []

    @property
    def _llm_type(self) -> str:
        return "scripted"

    def bind_tools(self, tools, **kwargs):  # type: ignore[no-untyped-def]
        return self

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):  # type: ignore[no-untyped-def]
        self.seen.append(messages)
        text, calls = self.script[min(self.cursor, len(self.script) - 1)]
        self.cursor += 1
        msg = AIMessage(
            content=text,
            tool_calls=[
                {"name": n, "args": a, "id": f"call{self.cursor}_{i}"} for i, (n, a) in enumerate(calls)
            ],
        )
        return ChatResult(generations=[ChatGeneration(message=msg)])


class FakeZoho:
    def __init__(self, data: dict[str, Any] | None = None, fail: bool = False):
        self.data = data or {}
        self.fail = fail
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def inventory_read(self, path, params=None):  # type: ignore[no-untyped-def]
        from app.zoho_client import ZohoError

        self.calls.append((path, params or {}))
        if self.fail:
            raise ZohoError("Zoho answered 500")
        return self.data.get(path.split("/")[0], {})
