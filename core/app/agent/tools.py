"""The reply agent's tools. Zoho tools only read. Promise, escalation and flag write to our own tables.

Every call is logged in `env.log` ({name, args, ok}); the guards read that log, not what the model claims."""

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any

from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.context import pack_for
from app.domain.cycle import manila_today
from app.models import ClientFlag
from app.services import context as svc
from app.zoho_client import ZohoError


@dataclass
class ToolEnv:
    session: Session
    client: dict[str, Any]
    zoho: Any
    channel: str
    actor: str = "agent"
    log: list[dict[str, Any]] = field(default_factory=list)
    submitted: dict[str, str] | None = None

    @property
    def client_id(self) -> str:
        return self.client["client_id"]

    @property
    def names(self) -> set[str]:
        """Customer names that belong to this client: the company and its branches (privacy check)."""
        out = {str(self.client.get("client_name", "")).strip().lower()}
        for b in self.client.get("branches", []) or []:
            out.add(str(b.get("branch_name", "")).strip().lower())
        return {n for n in out if n}


def _mine(env: ToolEnv, customer_name: Any) -> bool:
    return str(customer_name or "").strip().lower() in env.names


def _run(env: ToolEnv, name: str, args: dict[str, Any], fn):  # type: ignore[no-untyped-def]
    try:
        result = fn()
        env.log.append({"name": name, "args": args, "ok": True})
        return result
    except ZohoError as exc:
        env.log.append({"name": name, "args": args, "ok": False, "error": str(exc)[:200]})
        return {"error": f"lookup failed: {exc}"}
    except Exception as exc:  # a tool never crashes the run
        env.log.append({"name": name, "args": args, "ok": False, "error": str(exc)[:200]})
        return {"error": f"failed: {str(exc)[:200]}"}


class InvoiceNo(BaseModel):
    invoice_number: str = Field(
        description="Invoice number. Strip casual 'INV'/'No.' labels; keep real prefixes."
    )


class ByCustomer(BaseModel):
    customer_name: str = Field(
        default="", description="Customer or branch name; leave empty for this client's own name."
    )


class PaymentQuery(BaseModel):
    amount: str = Field(default="", description="Plain number without symbols, or empty.")
    date: str = Field(default="", description="YYYY-MM-DD, or empty.")
    reference_number: str = Field(default="", description="Check or reference number, or empty.")


class InvoiceId(BaseModel):
    invoice_id: str


class PaymentId(BaseModel):
    payment_id: str


class Empty(BaseModel):
    pass


class PromiseArgs(BaseModel):
    promise_date: str = Field(description="YYYY-MM-DD, today or later (Manila).")
    reason: str = Field(
        description="payment_promise | investigation_hold | client_unavailable | business_closed_pending_review"
    )


class EscalateArgs(BaseModel):
    reason: str = Field(description="Under 15 words: why a person is needed.")
    summary: str = Field(description="The five-section escalation text from the instructions.")


class FlagArgs(BaseModel):
    flag_note: str = Field(description="CATEGORY: detail, with today's date.")


class SubmitArgs(BaseModel):
    reply_text: str = Field(description="What the client is told. No links.")
    summary: str = Field(description="One sentence: what happened and why.")


REASONS = {"payment_promise", "investigation_hold", "client_unavailable", "business_closed_pending_review"}


def build_tools(env: ToolEnv) -> list[StructuredTool]:
    def get_client_context() -> Any:
        def go() -> Any:
            pack = pack_for(env.session, env.client, env.client_id)
            c = env.client
            pack["account"] = {
                k: c.get(k)
                for k in ("client_name", "contact_person", "email", "phone", "collection_amount", "overdue_total",
                          "current_total", "credit_terms", "credit_limit")
            }  # fmt: skip
            pack["channel"] = env.channel
            pack["today"] = manila_today()
            return pack

        return _run(env, "get_client_context", {}, go)

    def check_invoice_by_number(invoice_number: str) -> Any:
        def go() -> Any:
            rows = env.zoho.inventory_read("invoices", {"invoice_number": invoice_number}).get("invoices", [])
            keep = ("invoice_id", "customer_name", "status", "invoice_number", "date", "due_date", "due_days",
                    "total", "balance")  # fmt: skip
            mine = [{k: r.get(k) for k in keep} for r in rows if _mine(env, r.get("customer_name"))]
            if rows and not mine:
                return {
                    "invoices": [],
                    "note": "that invoice belongs to a different customer: do not disclose anything",
                }
            return {"invoices": mine}

        return _run(env, "check_invoice_by_number", {"invoice_number": invoice_number}, go)

    def search_invoices_by_customer(customer_name: str = "") -> Any:
        def go() -> Any:
            name = customer_name or str(env.client.get("client_name", ""))
            rows = env.zoho.inventory_read("invoices", {"customer_name": name, "status": "unpaid"}).get(
                "invoices", []
            )
            keep = (
                "invoice_id",
                "invoice_number",
                "status",
                "date",
                "due_date",
                "total",
                "balance",
                "customer_name",
            )
            return {
                "invoices": [{k: r.get(k) for k in keep} for r in rows if _mine(env, r.get("customer_name"))][
                    :25
                ]
            }

        return _run(env, "search_invoices_by_customer", {"customer_name": customer_name}, go)

    def search_payments_received(amount: str = "", date: str = "", reference_number: str = "") -> Any:
        def go() -> Any:
            params = {
                k: v
                for k, v in {"amount": amount, "date": date, "reference_number": reference_number}.items()
                if v
            }
            rows = env.zoho.inventory_read("customerpayments", params).get("customerpayments", [])
            keep = ("payment_id", "payment_number", "date", "payment_mode", "amount", "unused_amount",
                    "reference_number", "customer_name", "invoice_numbers")  # fmt: skip
            return {
                "payments": [{k: r.get(k) for k in keep} for r in rows if _mine(env, r.get("customer_name"))][
                    :25
                ]
            }

        return _run(
            env,
            "search_payments_received",
            {"amount": amount, "date": date, "reference": reference_number},
            go,
        )

    def check_credit_notes() -> Any:
        def go() -> Any:
            rows = env.zoho.inventory_read("creditnotes", {"status": "open"}).get("creditnotes", [])
            keep = ("creditnote_number", "date", "total", "balance", "customer_name", "status")
            return {
                "credit_notes": [
                    {k: r.get(k) for k in keep} for r in rows if _mine(env, r.get("customer_name"))
                ]
            }

        return _run(env, "check_credit_notes", {}, go)

    def get_invoice_line_items(invoice_id: str) -> Any:
        def go() -> Any:
            inv = env.zoho.inventory_read(f"invoices/{invoice_id}").get("invoice", {})
            if not _mine(env, inv.get("customer_name")):
                return {"error": "that invoice belongs to a different customer: do not disclose anything"}
            items = [
                {k: li.get(k) for k in ("name", "quantity", "rate", "item_total")}
                for li in inv.get("line_items", [])
            ]
            return {"invoice_number": inv.get("invoice_number"), "salesorder_number": inv.get("salesorder_number"),
                    "shipment_date": inv.get("shipment_date"), "line_items": items}  # fmt: skip

        return _run(env, "get_invoice_line_items", {"invoice_id": invoice_id}, go)

    def get_payment_detail(payment_id: str) -> Any:
        def go() -> Any:
            p = env.zoho.inventory_read(f"customerpayments/{payment_id}").get("payment", {})
            if not _mine(env, p.get("customer_name")):
                return {"error": "that payment belongs to a different customer: do not disclose anything"}
            keep = ("payment_number", "date", "payment_mode", "amount", "unused_amount", "reference_number",
                    "invoices", "check_date")  # fmt: skip
            return {k: p.get(k) for k in keep}

        return _run(env, "get_payment_detail", {"payment_id": payment_id}, go)

    def record_payment_promise(promise_date: str, reason: str) -> Any:
        def go() -> Any:
            if reason not in REASONS:
                return {"success": False, "error": f"reason must be one of {sorted(REASONS)}"}
            try:
                day = date.fromisoformat(promise_date[:10])
            except ValueError:
                return {"success": False, "error": "promise_date must be YYYY-MM-DD"}
            if day < date.fromisoformat(manila_today()):
                return {
                    "success": False,
                    "error": "NOT RECORDED: that date has passed; ask the client for a date from today",
                }
            svc.add_promise(
                env.session,
                actor=env.actor,
                client_id=env.client_id,
                promise_date=day,
                reason=reason,
                channel=env.channel,
            )
            if reason == "business_closed_pending_review":  # AR must know; the date stays with the case
                svc.escalate(env.session, actor=env.actor, client_id=env.client_id,
                             client_name=str(env.client.get("client_name", "")), channel=env.channel,
                             reason="Business closed: needs AR review",
                             summary=f"The client said the business is closed. Date given: {day.isoformat()}.")  # fmt: skip
            return {"success": True, "saved_promise_date": day.isoformat()}

        out = _run(env, "record_payment_promise", {"promise_date": promise_date, "reason": reason}, go)
        if isinstance(out, dict) and out.get("success") is False:
            env.log[-1]["ok"] = False
        return out

    def notify_ar_team(reason: str, summary: str) -> Any:
        def go() -> Any:
            ref = svc.escalate(env.session, actor=env.actor, client_id=env.client_id,
                                     client_name=str(env.client.get("client_name", "")), channel=env.channel,
                                     reason=reason, summary=summary)  # fmt: skip
            return {"success": True, "ref": ref}

        return _run(env, "notify_ar_team", {"reason": reason}, go)

    def flag_account(flag_note: str) -> Any:
        def go() -> Any:
            env.session.add(ClientFlag(client_id=env.client_id, note=flag_note[:1000]))
            env.session.commit()
            if svc.mentions_closed(flag_note):
                svc.escalate(env.session, actor=env.actor, client_id=env.client_id,
                             client_name=str(env.client.get("client_name", "")), channel=env.channel,
                             reason="Business closed: needs AR review", summary=flag_note[:1000])  # fmt: skip
            return {"success": True}

        return _run(env, "flag_account", {"flag_note": flag_note}, go)

    def submit_reply(reply_text: str, summary: str) -> Any:
        env.submitted = {"reply_text": reply_text, "summary": summary}
        env.log.append({"name": "submit_reply", "args": {}, "ok": True})
        return "submitted"

    def tool(fn, schema, desc):  # type: ignore[no-untyped-def]
        return StructuredTool.from_function(func=fn, name=fn.__name__, description=desc, args_schema=schema)

    return [
        tool(
            get_client_context,
            Empty,
            "This client's approved scope, open promise, recent messages, past weeks, open cases, note and account facts.",
        ),
        tool(
            check_invoice_by_number,
            InvoiceNo,
            "Live Zoho status/balance/dates for ONE invoice. Only this client's own invoices are returned.",
        ),
        tool(
            search_invoices_by_customer,
            ByCustomer,
            "Live Zoho unpaid invoices for this client or one of its branches.",
        ),
        tool(
            search_payments_received, PaymentQuery, "Live Zoho payment records by amount, date or reference."
        ),
        tool(check_credit_notes, Empty, "This client's open credit notes in Zoho."),
        tool(
            get_invoice_line_items,
            InvoiceId,
            "Line items, sales order and shipment date of one invoice (needs invoice_id).",
        ),
        tool(get_payment_detail, PaymentId, "Per-invoice breakdown of one payment (needs payment_id)."),
        tool(
            record_payment_promise,
            PromiseArgs,
            "REAL write: saves a payment promise or hold so reminders pause. Returns success true/false.",
        ),
        tool(
            notify_ar_team,
            EscalateArgs,
            "REAL write: raises a case for the accounts team in the dashboard. One-way handoff.",
        ),
        tool(
            flag_account,
            FlagArgs,
            "Leaves a note on this client (wrong recipient, closed, contact change). Pair with notify_ar_team.",
        ),
        tool(
            submit_reply,
            SubmitArgs,
            "FINISH: submit the reply to the client and a one-line summary. Call exactly once, last.",
        ),
    ]


__all__ = ["ToolEnv", "build_tools", "datetime"]
