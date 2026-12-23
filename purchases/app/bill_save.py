"""Saving a draft bill in Zoho Books: create, or edit while it is still a draft (Prince, 23 Dec 2026, step 1).

The order matters:
1. One save at a time (advisory lock), so two people cannot create the same bill at once.
2. The save is written to pur_bill_writes and committed BEFORE Zoho is called. A crash or lost connection leaves it
   there, and the next try looks in Zoho first instead of sending again.
3. Create: Zoho is asked whether the vendor already has this bill number. Edit: the bill is read from Zoho and must
   still be a draft, unchanged since the person opened it.
4. The bill Zoho answers with is saved in purchases_db together with the audit line (employee, time, changes).
5. Zoho's API has no "draft" setting for a new bill, so the answer is checked: anything but a draft locks all bill
   writes until a person looks (python -m app.tools.bill_writes unlock)."""

import contextlib
import datetime as dt
import logging
import time
from collections.abc import Iterator
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from app import audit
from app.bill_form import BASE_CURRENCY, BillForm, cannot_edit, changes, form_hash, not_kept, zoho_body
from app.models import Account, Bill, BillWrite, Item, Setting, Tax, Vendor
from app.sync.common import ts
from app.sync.single import full_record, save_record
from app.zoho_bill_writer import BillWriter, NotSent, Refused, Unclear
from app.zoho_books import ZohoBooksClient, ZohoBooksError

log = logging.getLogger(__name__)
LOCK_KEY = 74013
LOCK_WAIT = 20.0
LOCK_SETTING = "bill_writes"
LATER_CHANGES = "What you changed after the first try. Edit the draft to add it"
SETTLE_SECONDS = 60  # a bill may take a moment to show in Zoho's list after a lost answer


class SaveProblem(Exception):
    """A save that did not end in 'saved'. code: refused, conflict, duplicate, busy, locked, not_sent, unclear."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


@dataclass
class Person:
    name: str
    login: str = ""


@dataclass
class Saved:
    row: Bill
    warnings: list[str] = field(default_factory=list)
    repeated: bool = False


@contextlib.contextmanager
def one_at_a_time(session: Session, wait: float = LOCK_WAIT) -> Iterator[None]:
    """A lock on its own connection: the work commits several times, and a pooled connection would change hands."""
    engine = session.get_bind()
    engine = getattr(engine, "engine", engine)
    with engine.connect() as conn:
        end = time.monotonic() + wait
        while not conn.execute(text("select pg_try_advisory_lock(:k)"), {"k": LOCK_KEY}).scalar():
            if time.monotonic() >= end:
                raise SaveProblem("busy", "Another bill is being saved right now. Try again in a moment.")
            time.sleep(0.2)
        try:
            yield
        finally:
            conn.rollback()
            conn.execute(text("select pg_advisory_unlock(:k)"), {"k": LOCK_KEY})
            conn.commit()


def lock_reason(session: Session) -> str | None:
    s = session.get(Setting, LOCK_SETTING)
    return (s.value or {}).get("locked") if s else None


def set_lock(session: Session, reason: str | None, by: str) -> None:
    s = session.get(Setting, LOCK_SETTING) or Setting(key=LOCK_SETTING)
    s.value, s.updated_by = {"locked": reason}, by
    session.add(s)


def same_version(bill: dict[str, Any], expected: str | None) -> bool:
    """By time, not text: a webhook and the API may write the same moment differently."""
    now, then = ts(bill.get("last_modified_time")), ts(expected)
    return now is not None and now == then


def _refs(session: Session, form: BillForm, org: str) -> dict[str, Any]:
    vendor = session.get(Vendor, form.vendor_id)
    if vendor is None or vendor.zoho_org_id != org or vendor.deleted_in_zoho or not vendor.zoho_id:
        raise SaveProblem("refused", "Choose a vendor from the list.")
    if (vendor.currency_code or BASE_CURRENCY) != BASE_CURRENCY:
        raise SaveProblem(
            "refused", f"{vendor.contact_name} is billed in {vendor.currency_code}: use Zoho Books."
        )

    def zoho_ids(model: Any, ids: set[int], what: str) -> dict[int, str]:
        found = dict(
            session.execute(
                select(model.id, model.zoho_id).where(
                    model.id.in_(ids), model.zoho_org_id == org, model.deleted_in_zoho.is_(False)
                )
            ).all()
        )
        if ids - {i for i, z in found.items() if z}:
            raise SaveProblem("refused", f"Choose every {what} from the list.")
        return found

    items = {ln.item_id for ln in form.lines if ln.item_id is not None}
    return {
        "vendor": vendor.zoho_id,
        "items": zoho_ids(Item, items, "item"),
        "item_names": dict(session.execute(select(Item.id, Item.name).where(Item.id.in_(items))).all()),
        "accounts": zoho_ids(Account, {ln.account_id for ln in form.lines}, "account"),
        "taxes": zoho_ids(Tax, {ln.tax_id for ln in form.lines if ln.tax_id is not None}, "tax"),
    }


class BillSaver:
    def __init__(
        self, session: Session, reader: ZohoBooksClient, writer: BillWriter, org: str, person: Person
    ):
        self.s, self.reader, self.writer, self.org, self.person = session, reader, writer, org, person

    # Public: the two operations

    def create(self, form: BillForm) -> Saved:
        body = zoho_body(form, _refs(self.s, form, self.org))
        with one_at_a_time(self.s):
            row, again = self._begin("create", form, body, None)
            if again:
                return again
            twin = self._in_zoho(body["vendor_id"], form.bill_number)
            if twin:
                self._fail(
                    row, "duplicate", f"This vendor already has bill {form.bill_number} in Zoho Books."
                )
            return self._send(row, None)

    def edit(self, bill: Bill, form: BillForm) -> Saved:
        if not form.expected_modified:
            raise SaveProblem("refused", "Open the bill again before saving.")
        with one_at_a_time(self.s):
            self.s.refresh(bill)
            # Our own copy already says no: no Zoho call needed (unless this is the same save asked again).
            known = self._row(form.request_id)
            if known is None:
                self._must_be_editable(bill.raw or {})
            current = self._read(bill.zoho_id)
            body = zoho_body(form, _refs(self.s, form, self.org), current)
            row, again = self._begin("edit", form, body, bill.zoho_id, current)
            if again:
                return again
            try:
                self._must_be_editable(current)
                if not same_version(current, form.expected_modified):
                    raise SaveProblem(
                        "conflict", "This bill was changed in Zoho Books after you opened it. Open it again."
                    )
            except SaveProblem as exc:
                save_record(
                    self.s, "bills", bill.zoho_id, current, self.org
                )  # so the page shows today's bill
                self._fail(row, exc.code, exc.message)
            return self._send(row, current)

    # Steps

    def _row(self, request_id: str) -> BillWrite | None:
        return self.s.scalar(select(BillWrite).where(BillWrite.request_id == request_id))

    def _must_be_editable(self, raw: dict[str, Any]) -> None:
        reason = cannot_edit(raw)
        if reason:
            raise SaveProblem("refused", reason)

    def _begin(
        self, action: str, form: BillForm, body: dict[str, Any], zoho_id: str | None, current: Any = None
    ) -> tuple[BillWrite, Saved | None]:
        """The save log row for this request. A request seen before is answered from what happened, not sent again."""
        reason = lock_reason(self.s)
        row = self._row(form.request_id)
        if row is not None:
            if row.action != action or row.zoho_id not in (None, zoho_id) and action == "edit":
                raise SaveProblem("refused", "This form was already used for another bill. Open a new one.")
            if row.state == "done":
                return row, self._told(row, form, self._done_before(row))
            if row.state in ("sent", "unknown"):
                settled = self._settle(row, current)
                if settled:
                    return row, self._told(row, form, settled)
            if row.state == "not_draft":
                raise SaveProblem("locked", reason or "Saving bills is locked.")
        if reason:
            raise SaveProblem("locked", reason)
        if row is None:
            row = BillWrite(request_id=form.request_id, action=action)
            self.s.add(row)
        row.actor, row.zoho_id, row.vendor_zoho_id = self.person.name, zoho_id, body["vendor_id"]
        row.bill_number, row.body, row.body_hash = (
            form.bill_number,
            body,
            form_hash(form),
        )
        row.expected_modified, row.state, row.error = form.expected_modified, "failed", "not sent yet"
        self.s.commit()
        return row, None

    def _told(self, row: BillWrite, form: BillForm, saved: Saved) -> Saved:
        if row.body_hash != form_hash(form):
            saved.warnings = [*saved.warnings, LATER_CHANGES]
        return saved

    def _done_before(self, row: BillWrite) -> Saved:
        bill = self._stored(row.zoho_id)
        if bill is None:
            bill = self._keep(self._read(row.zoho_id))
            self.s.commit()
        return Saved(bill, list((row.result or {}).get("warnings") or []), repeated=True)

    def _settle(self, row: BillWrite, current: dict[str, Any] | None) -> Saved | None:
        """An earlier try ended without a clear answer: find out in Zoho what became of it."""
        if row.action == "create":
            twin = self._in_zoho(row.vendor_zoho_id, row.bill_number)
            if twin:
                return self._finish(row, self._read(str(twin["bill_id"])), None, found=True)
            age = (dt.datetime.now(dt.UTC) - row.updated_at).total_seconds()
            if age < SETTLE_SECONDS:
                raise SaveProblem(
                    "unclear", "Zoho Books has not shown the bill yet. Wait a minute, then press Save again."
                )
            return None  # Zoho does not have it: it may be sent again
        current = current or self._read(row.zoho_id)
        if same_version(current, row.expected_modified):
            return None  # Zoho never applied it
        if not not_kept({k: v for k, v in row.body.items() if k != "txn_value_date"}, current):
            return self._finish(row, current, None, found=True)
        save_record(self.s, "bills", row.zoho_id, current, self.org)
        self._fail(row, "conflict", "This bill was changed in Zoho Books meanwhile. Open it again.")
        return None

    def _send(self, row: BillWrite, current: dict[str, Any] | None) -> Saved:
        row.state, row.error, row.attempts = "sent", None, row.attempts + 1
        self.s.commit()  # from here on, a crash means "look in Zoho first"
        try:
            bill = (
                self.writer.create(row.body)
                if row.action == "create"
                else self.writer.update(row.zoho_id or "", row.body)
            )
        except NotSent as exc:
            self._fail(row, "not_sent", f"Not saved: {exc}")
        except Refused as exc:
            self._fail(row, "refused", f"Zoho Books did not accept the bill: {exc}")
        except Unclear as exc:
            row.state, row.error = "unknown", str(exc)
            self._audit(row, "unclear", {"error": str(exc)})
            self.s.commit()
            raise SaveProblem(
                "unclear",
                f"{exc}. The bill may or may not be saved. Wait a minute, then press Save again: "
                "the Finance Hub checks Zoho Books first, so it is not saved twice.",
            ) from exc
        return self._finish(row, bill, current)

    def _finish(
        self, row: BillWrite, bill: dict[str, Any], before: dict[str, Any] | None, found: bool = False
    ) -> Saved:
        zid = str(bill["bill_id"])
        if not full_record("bills", zid, bill):
            try:
                bill = self._read(zid)
            except SaveProblem as exc:  # Zoho has it; only our copy is missing. The next try finds it.
                row.zoho_id, row.state, row.error = zid, "unknown", "saved, not read back"
                self._audit(row, "unclear", {"error": exc.message})
                self.s.commit()
                raise SaveProblem(
                    "unclear", "Zoho Books saved the bill, but it could not be read back. Press Save again."
                ) from exc
        row.zoho_id = zid
        warnings = not_kept(row.body, bill)
        status = str(bill.get("status") or "")
        stored = self._keep(bill)
        done = changes(before, row.body, bill) if not found or row.action == "create" else []
        # Found again after a lost answer: by now a person may have submitted it in Zoho. That is not our doing.
        moved_on = found and row.action == "edit"
        if status != "draft" and not moved_on:
            reason = (
                f"Zoho Books saved bill {row.bill_number} as '{status or 'unknown'}' instead of a draft. "
                "Saving bills from the Finance Hub is locked until this is checked."
            )
            row.state, row.error = "not_draft", reason
            set_lock(self.s, reason, "draft check")
            self._audit(row, "not_draft", {"status": status, "changes": done})
            self.s.commit()
            log.error("bill writes locked: %s", reason)
            raise SaveProblem("locked", reason)
        row.state, row.error = "done", None
        row.result = {"status": status, "total": str(bill.get("total")), "warnings": warnings}
        self._audit(row, "saved", {"changes": done, "not_kept": warnings, "found_after_lost_answer": found})
        self.s.commit()
        return Saved(stored, warnings)

    # Small parts

    def _fail(self, row: BillWrite, code: str, message: str) -> None:
        row.state, row.error = "failed", message
        self._audit(row, "refused" if code != "not_sent" else "not_sent", {"reason": message})
        self.s.commit()
        raise SaveProblem(code, message)

    def _audit(self, row: BillWrite, outcome: str, detail: dict[str, Any]) -> None:
        audit.record(
            self.s,
            actor=self.person.name,
            action=f"bill.{row.action}.{outcome}",
            subject_type="bill",
            subject_id=row.zoho_id,
            detail={"login": self.person.login, "bill_number": row.bill_number, **detail},
            request_id=row.request_id,
        )

    def _keep(self, bill: dict[str, Any]) -> Bill:
        zid = str(bill["bill_id"])
        save_record(self.s, "bills", zid, bill, self.org)
        self.s.flush()
        return self._stored(zid)  # type: ignore[return-value]

    def _stored(self, zoho_id: str | None) -> Bill | None:
        return self.s.scalar(select(Bill).where(Bill.zoho_org_id == self.org, Bill.zoho_id == zoho_id))

    def _read(self, zoho_id: str | None) -> dict[str, Any]:
        try:
            return self.reader.get(f"bills/{zoho_id}", None, "essential")["bill"]
        except (ZohoBooksError, KeyError) as exc:
            raise SaveProblem("not_sent", f"The bill could not be read from Zoho Books: {exc}") from exc

    def _in_zoho(self, vendor_zoho_id: str | None, number: str | None) -> dict[str, Any] | None:
        """This vendor's bill with exactly this number, void ones aside. Our copy first (free), then Zoho."""
        ours = self.s.scalar(
            select(Bill)
            .join(Vendor, Vendor.id == Bill.vendor_id)
            .where(
                Bill.zoho_org_id == self.org,
                Vendor.zoho_id == vendor_zoho_id,
                func.lower(Bill.bill_number) == (number or "").lower(),
                Bill.deleted_in_zoho.is_(False),
                Bill.status != "void",
            )
        )
        if ours is not None:
            return {"bill_id": ours.zoho_id}
        try:
            found = self.reader.get(
                "bills", {"bill_number": number, "vendor_id": vendor_zoho_id}, "essential"
            )
        except ZohoBooksError as exc:
            raise SaveProblem(
                "not_sent", f"Not saved: Zoho Books could not be checked for a duplicate ({exc})"
            ) from exc
        for b in found.get("bills") or []:
            if (
                str(b.get("bill_number", "")).lower() == (number or "").lower()
                and str(b.get("vendor_id")) == str(vendor_zoho_id)
                and b.get("status") != "void"
            ):
                return b
        return None
