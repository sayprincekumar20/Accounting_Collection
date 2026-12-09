"""The reply agent as a LangGraph graph: load context -> agent <-> tools -> guards -> draft. Drafts only."""

from datetime import datetime
from pathlib import Path
from typing import Any, TypedDict

from langchain_core.messages import AIMessage, HumanMessage, SystemMessage, ToolMessage
from langgraph.graph import END, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.guards import HOLDING, finalize, handoff_active
from app.agent.tools import ToolEnv, build_tools
from app.models import ClientMessage, Escalation

MAX_STEPS = 8
PROMPT = (Path(__file__).parent / "prompt.md").read_text(encoding="utf-8")


class State(TypedDict, total=False):
    messages: list[Any]
    steps: int
    handoff: bool
    result: dict[str, Any]


def _all_invoice_numbers(client: dict[str, Any]) -> list[str]:
    return [
        str(d.get("invoice_number"))
        for b in client.get("branches", []) or []
        for d in b.get("details", []) or []
        if d.get("invoice_number")
    ]


def run_agent(
    session: Session, *, model: Any, client: dict[str, Any], channel: str, message: str, zoho: Any,
    actor: str = "agent", now: datetime | None = None, force_silent: bool = False, ignore_handoff: bool = False,
) -> dict[str, Any]:  # fmt: skip
    """Runs one turn for one client message and returns the guarded result. Never sends anything."""
    env = ToolEnv(session=session, client=client, zoho=zoho, channel=channel, actor=actor)
    tools = build_tools(env)
    by_name = {t.name: t for t in tools}
    bound = model.bind_tools(tools)

    def load(state: State) -> State:
        rows = session.scalars(select(Escalation).where(Escalation.client_id == env.client_id))
        esc = [{"status": e.status, "created_at": e.created_at} for e in rows]
        prompt = (
            PROMPT + f"\n\n## This conversation\nChannel: {channel}. Client: {client.get('client_name', '')}."
        )
        return {
            "messages": [SystemMessage(content=prompt), HumanMessage(content=message)],
            "steps": 0,
            "handoff": (handoff_active(esc, now) and not ignore_handoff) or force_silent,
        }

    def agent(state: State) -> State:
        reply = bound.invoke(state["messages"])
        return {"messages": state["messages"] + [reply], "steps": state["steps"] + 1}

    def tools_node(state: State) -> State:
        last: AIMessage = state["messages"][-1]
        out = list(state["messages"])
        for call in last.tool_calls:
            tool = by_name.get(call["name"])
            if tool is None:
                env.log.append({"name": call["name"], "args": {}, "ok": False, "error": "unknown tool"})
                content = "unknown tool"
            else:
                try:
                    content = str(tool.invoke(call["args"]))
                except Exception as exc:  # bad arguments from the model
                    env.log.append(
                        {"name": call["name"], "args": call["args"], "ok": False, "error": str(exc)[:200]}
                    )
                    content = f"invalid call: {str(exc)[:200]}"
            out.append(ToolMessage(content=content[:12000], tool_call_id=call["id"], name=call["name"]))
        return {"messages": out}

    def route(state: State) -> str:
        last = state["messages"][-1]
        if env.submitted is not None or state["steps"] >= MAX_STEPS or not getattr(last, "tool_calls", None):
            return "guards"
        return "tools"

    def guards(state: State) -> State:
        sub = env.submitted
        text = sub["reply_text"] if sub else ""
        notes_extra = []
        if sub is None:
            text = HOLDING
            notes_extra.append(
                "agent did not submit a reply (step limit or plain-text answer): holding reply used"
            )
        scope = _scope(env)
        res = finalize(reply=text, channel=channel, tool_calls=env.log, scope=scope,
                       all_invoice_numbers=_all_invoice_numbers(client), handoff=state["handoff"])  # fmt: skip
        res["guard_notes"] = notes_extra + res["guard_notes"]
        res["summary"] = (sub or {}).get("summary", "No summary: the agent did not finish.")[:500]
        res["tool_log"] = env.log
        return {"result": res}

    graph = StateGraph(State)
    graph.add_node("load", load)
    graph.add_node("agent", agent)
    graph.add_node("tools", tools_node)
    graph.add_node("guards", guards)
    graph.set_entry_point("load")
    graph.add_edge("load", "agent")
    graph.add_conditional_edges("agent", route, {"tools": "tools", "guards": "guards"})
    graph.add_edge("tools", "agent")
    graph.add_edge("guards", END)
    return graph.compile().invoke({})["result"]


def _scope(env: ToolEnv) -> dict[str, Any]:
    from app.api.context import pack_for

    return pack_for(env.session, env.client, env.client_id)["scope"]


__all__ = ["run_agent", "ClientMessage"]
