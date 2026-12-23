"""The New Bill / Edit Bill form: what it may contain, what is sent to Zoho, and what changed. No Zoho calls."""

import datetime as dt
import hashlib
import json
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

BASE_CURRENCY = "PHP"


class FormLine(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    line_item_id: str | None = Field(None, pattern=r"^[A-Za-z0-9]{1,40}$")  # an existing line of the bill
    item_id: int | None = None  # our ids for item, account and tax
    description: str = Field("", max_length=2000)
    account_id: int
    quantity: Decimal = Field(gt=0, le=Decimal("1000000000"), decimal_places=6)
    rate: Decimal = Field(ge=0, le=Decimal("1000000000000"), decimal_places=6)
    tax_id: int | None = None
    tds_tax_id: str | None = Field(None, pattern=r"^[A-Za-z0-9]{1,40}$")
    tags: dict[str, str] = Field(default_factory=dict)  # Zoho tag id -> option id


class BillForm(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: str = Field(pattern=r"^[A-Za-z0-9-]{16,64}$")
    expected_modified: str | None = Field(None, max_length=40)  # edit: the version the person was looking at
    vendor_id: int
    branch_id: str = Field(pattern=r"^[A-Za-z0-9]{1,40}$")
    bill_number: str = Field(min_length=1, max_length=50)
    reference_number: str = Field("", max_length=100)
    date: dt.date
    posting_date: dt.date
    due_date: dt.date
    payment_terms: int | None = Field(None, ge=-10, le=3650)
    payment_terms_label: str = Field("", max_length=100)
    is_inclusive_tax: bool = False
    adjustment: Decimal = Field(
        Decimal(0), ge=Decimal("-1000000000"), le=Decimal("1000000000"), decimal_places=2
    )
    adjustment_description: str = Field("", max_length=100)
    notes: str = Field("", max_length=5000)
    custom_fields: dict[str, bool] = Field(default_factory=dict)  # Zoho index -> ticked
    lines: list[FormLine] = Field(min_length=1, max_length=100)

    @field_validator("bill_number")
    @classmethod
    def one_line(cls, v: str) -> str:
        if any(ord(c) < 32 for c in v):
            raise ValueError("must be one line")
        return v


def form_hash(form: BillForm) -> str:
    data = form.model_dump(mode="json", exclude={"request_id"})
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def _n(v: Decimal) -> float | int:
    return int(v) if v == v.to_integral_value() else float(v)


# What an existing line carries that the form does not show: sent back unchanged, or Zoho would drop it.
KEEP_LINE = (
    "line_item_id", "purchaseorder_item_id", "receive_id", "receive_item_id", "customer_id", "project_id",
    "is_billable", "unit", "location_id", "warehouse_id", "item_custom_fields", "name",
)  # fmt: skip


def zoho_body(form: BillForm, refs: dict[str, Any], current: dict[str, Any] | None = None) -> dict[str, Any]:
    """The JSON for Zoho. refs: {"vendor": zoho id, "items"/"accounts"/"taxes": {our id: zoho id}, "item_names"}."""
    old = {str(li.get("line_item_id")): li for li in (current or {}).get("line_items") or []}
    lines = []
    for i, ln in enumerate(form.lines):
        was = old.get(ln.line_item_id or "", {})
        out: dict[str, Any] = {k: was[k] for k in KEEP_LINE if was.get(k) not in (None, "", [], {})}
        if ln.item_id is not None:
            zid = refs["items"][ln.item_id]
            if str(was.get("item_id") or "") != zid:  # another item: nothing of the old one stays
                out = {k: out[k] for k in ("line_item_id",) if k in out}
                out["name"] = refs["item_names"][ln.item_id]
            out["item_id"] = zid
        elif was.get("item_id"):
            out = {k: out[k] for k in ("line_item_id",) if k in out}
        out.update(
            description=ln.description,
            account_id=refs["accounts"][ln.account_id],
            quantity=_n(ln.quantity),
            rate=_n(ln.rate),
            tax_id=refs["taxes"][ln.tax_id] if ln.tax_id is not None else "",
            tds_tax_id=ln.tds_tax_id or "",
            tags=[{"tag_id": t, "tag_option_id": o} for t, o in sorted(ln.tags.items()) if o],
            item_order=i + 1,
        )
        lines.append(out)
    body: dict[str, Any] = {
        "vendor_id": refs["vendor"],
        "bill_number": form.bill_number,
        "reference_number": form.reference_number,
        "date": form.date.isoformat(),
        "txn_value_date": form.posting_date.isoformat(),
        "due_date": form.due_date.isoformat(),
        "location_id": form.branch_id,
        "is_inclusive_tax": form.is_inclusive_tax,
        "adjustment": _n(form.adjustment),
        "adjustment_description": form.adjustment_description or "Adjustment",
        "notes": form.notes,
        "custom_fields": [
            {"index": int(k), "value": "true" if v else "false"}
            for k, v in sorted(form.custom_fields.items())
        ],
        "line_items": lines,
    }
    if form.payment_terms is not None:
        body["payment_terms"] = form.payment_terms
        body["payment_terms_label"] = form.payment_terms_label
    pos = [str(x) for x in (current or {}).get("purchaseorder_ids") or [] if x]
    if pos:
        body["purchaseorder_ids"] = pos
    return body


def cannot_edit(raw: dict[str, Any]) -> str | None:
    """Why this bill is not edited in the Finance Hub, or None. Only drafts; and not a draft that holds something the
    form does not show, because saving could lose it."""
    status = str(raw.get("status") or "")
    if status != "draft":
        word = {"pending_approval": "submitted for approval"}.get(
            status, status.replace("_", " ") or "unknown"
        )
        return f"Only draft bills can be edited. This bill is {word}."
    if raw.get("lock_details", {}).get("is_locked") or raw.get("is_transaction_locked"):
        return "This bill is locked in Zoho Books."
    if str(raw.get("entity_type") or "bill") != "bill":
        return "Self-billed documents are edited in Zoho Books."
    if str(raw.get("currency_code") or BASE_CURRENCY) != BASE_CURRENCY:
        return "Bills in a foreign currency are edited in Zoho Books."
    lines = raw.get("line_items") or []

    def used(v: Any) -> bool:
        try:
            return float(str(v).rstrip("%") or 0) != 0
        except ValueError:
            return bool(v)

    has = [
        ("a discount", used(raw.get("discount")) or any(used(li.get("discount")) for li in lines)),
        ("landed cost", bool(raw.get("allocated_landed_costs") or raw.get("unallocated_landed_costs"))
         or any(li.get("is_landedcost") for li in lines)),
        ("reverse charge", bool(raw.get("is_reverse_charge_applied"))),
        ("retention", bool(raw.get("retention_items"))),
        ("section titles", any(str(li.get("line_item_category") or "line_item") != "line_item" for li in lines)),
        ("batches, serials or bins",
         any(li.get("batches") or li.get("serial_numbers") or li.get("storages") for li in lines)),
    ]  # fmt: skip
    found = [name for name, yes in has if yes]
    if found:
        return f"This draft has {', '.join(found)}, which the Finance Hub cannot edit yet. Edit it in Zoho Books."
    return None


SHOWN = {
    "vendor_id": "Vendor", "bill_number": "Bill#", "reference_number": "Order Number", "date": "Bill Date",
    "txn_value_date": "Transaction Posting Date", "due_date": "Due Date", "payment_terms": "Payment Terms",
    "location_id": "Branch", "is_inclusive_tax": "Tax Inclusive", "adjustment": "Adjustment", "notes": "Notes",
}  # fmt: skip
SHOWN_LINE = {
    "item_id": "Item", "description": "Description", "account_id": "Account", "quantity": "Quantity",
    "rate": "Rate", "tax_id": "Tax", "tds_tax_id": "Withholding",
}  # fmt: skip


def _same(a: Any, b: Any) -> bool:
    a, b = ("" if x is None else x for x in (a, b))
    if isinstance(a, bool) or isinstance(b, bool):
        return bool(a) == bool(b)
    if isinstance(a, int | float | Decimal) or isinstance(b, int | float | Decimal):
        try:
            return abs(Decimal(str(a or 0)) - Decimal(str(b or 0))) < Decimal("0.0000005")
        except ArithmeticError:
            return False
    return " ".join(str(a).split()) == " ".join(str(b).split())  # "0255" is not "255"


def _tags(li: dict[str, Any]) -> dict[str, str]:
    return {
        str(t.get("tag_id")): str(t.get("tag_option_id"))
        for t in li.get("tags") or []
        if t.get("tag_option_id")
    }


def _ticks(doc: dict[str, Any]) -> dict[str, bool]:
    return {
        str(f.get("index")): str(f.get("value")).lower() == "true"
        for f in doc.get("custom_fields") or []
        if f.get("index") is not None and str(f.get("value")).lower() in ("true", "false")
    }


def _label(doc: dict[str, Any], index: str) -> str:
    found = (f.get("label") for f in doc.get("custom_fields") or [] if str(f.get("index")) == index)
    return next(found, None) or f"Custom field {index}"


def changes(
    before: dict[str, Any] | None, after: dict[str, Any], saved: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    """Field by field, for the audit trail: [{field, from, to}]. before None: a new bill.
    saved: the bill Zoho answered with, for the names of the tick boxes."""
    b = before or {}
    out: list[dict[str, Any]] = []

    def add(field: str, x: Any, y: Any) -> None:
        if not (_same(x, y) if not isinstance(y, dict) else (x or {}) == y):
            out.append({"field": field, "from": x if before else None, "to": y})

    for k, label in SHOWN.items():
        if k in after:
            add(label, b.get(k), after.get(k))
    old_ticks = _ticks(b)
    for idx, on in _ticks(after).items():
        add(_label(saved or b, idx), old_ticks.get(idx, False), on)
    old = b.get("line_items") or []
    new = after.get("line_items") or []
    by_id = {str(li.get("line_item_id")): li for li in old if li.get("line_item_id")}
    kept = set()
    for i, li in enumerate(new, 1):
        lid = str(li.get("line_item_id") or "")
        was = by_id.get(lid, {})
        kept.add(lid)
        for k, label in SHOWN_LINE.items():
            add(f"Line {i}: {label}", was.get(k), li.get(k))
        if _tags(was) != _tags(li):
            out.append({"field": f"Line {i}: Tags", "from": _tags(was) or None, "to": _tags(li)})
    for i, li in enumerate(old, 1):
        if str(li.get("line_item_id")) not in kept:
            line = {k: li.get(k) for k in ("description", "account_id", "quantity", "rate")}
            out.append({"field": f"Line {i} removed", "from": line, "to": None})
    return out


def not_kept(body: dict[str, Any], saved: dict[str, Any]) -> list[str]:
    """Fields Zoho did not save as asked. Its API does not list all of them (posting date, withholding), so this is
    checked on every save and shown to the person."""
    out = []
    for k, label in SHOWN.items():
        if k in body and not _same(body[k], saved.get(k)):
            out.append(label)
    got = _ticks(saved)
    out += [_label(saved, i) for i, on in _ticks(body).items() if got.get(i, False) != on]
    want, have = body.get("line_items") or [], saved.get("line_items") or []
    if len(want) != len(have):
        return [*out, "Number of lines"]
    have = sorted(have, key=lambda li: int(li.get("item_order") or 0))
    for i, (w, h) in enumerate(zip(want, have, strict=True), 1):
        out += [
            f"Line {i}: {label}" for k, label in SHOWN_LINE.items() if k in w and not _same(w[k], h.get(k))
        ]
        if _tags(w) != _tags(h):
            out.append(f"Line {i}: Tags")
    return out
