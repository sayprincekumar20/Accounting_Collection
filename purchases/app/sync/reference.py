"""How each reference module and vendors map from Zoho Books to our tables.

Field names follow the Zoho Books API v3. Anything Zoho sends that is not mapped to a column is still kept in `raw`
(scrubbed), so a field added later can be filled from data we already have, without calling Zoho again."""

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import delete
from sqlalchemy.orm import Session

from app.models import (
    Account,
    Currency,
    Item,
    PaymentTerm,
    Tax,
    Vendor,
    VendorAddress,
    VendorBankAccount,
    VendorContact,
)
from app.sync.common import integer, last4, num, scrub, text


@dataclass
class Ctx:
    session: Session
    org: str
    now: Any
    links: dict[str, dict[str, int]] = field(default_factory=dict)  # model name -> zoho id -> our id


@dataclass
class Spec:
    module: str
    path: str  # Zoho Books list path
    list_key: str  # key of the records in the list answer
    id_field: str
    model: Any
    fields: Callable[[dict[str, Any], Ctx], dict[str, Any]]
    params: dict[str, Any] = field(default_factory=dict)
    detail_key: str | None = None  # read each record's detail (one call per record) when set
    children: Callable[[Ctx, Any, dict[str, Any]], None] | None = None
    paged: bool = True
    # Zoho id of a record when it is not simply rec[id_field] (some settings lists have no id of their own).
    id_of: Callable[[dict[str, Any]], str] | None = None


def status(rec: dict[str, Any]) -> str | None:
    if "status" in rec:
        return text(rec.get("status"), 20)
    if "is_active" in rec:
        return "active" if rec.get("is_active") else "inactive"
    return None


def link(ctx: Ctx, model: str, zoho_id: Any) -> int | None:
    return ctx.links.get(model, {}).get(str(zoho_id)) if zoho_id else None


def account_fields(r: dict[str, Any], _: Ctx) -> dict[str, Any]:
    return {
        "account_name": text(r.get("account_name"), 300) or "(no name)",
        "account_code": text(r.get("account_code"), 40),
        "account_type": text(r.get("account_type"), 60),
        "currency_code": text(r.get("currency_code"), 10),
        "status": status(r),
    }


def tax_fields(r: dict[str, Any], _: Ctx) -> dict[str, Any]:
    return {
        "tax_name": text(r.get("tax_name"), 200) or "(no name)",
        "tax_percentage": num(r.get("tax_percentage")),
        "tax_type": text(r.get("tax_type") or r.get("tax_specific_type"), 40),
        "status": status(r),
    }


def term_fields(r: dict[str, Any], _: Ctx) -> dict[str, Any]:
    return {
        "payment_terms_label": text(r.get("payment_terms_label"), 100) or "(no label)",
        "payment_terms": integer(r.get("payment_terms")),
        "is_default": bool(r.get("is_default")),
    }


def term_id(r: dict[str, Any]) -> str:
    """Payment terms may come without an id: then label + days identify them."""
    for k in ("payment_terms_id", "payment_term_id", "id"):
        if r.get(k):
            return str(r[k])
    return f"{text(r.get('payment_terms_label'), 80) or ''}:{integer(r.get('payment_terms'))}"


def currency_fields(r: dict[str, Any], _: Ctx) -> dict[str, Any]:
    return {
        "currency_code": text(r.get("currency_code"), 10) or "",
        "currency_name": text(r.get("currency_name"), 100),
        "exchange_rate": num(r.get("exchange_rate")),
        "is_base_currency": bool(r.get("is_base_currency")),
    }


def item_fields(r: dict[str, Any], ctx: Ctx) -> dict[str, Any]:
    return {
        "name": text(r.get("name") or r.get("item_name"), 300) or "(no name)",
        "sku": text(r.get("sku"), 100),
        "unit": text(r.get("unit"), 40),
        "description": text(r.get("purchase_description") or r.get("description")),
        "purchase_rate": num(r.get("purchase_rate")),
        "purchase_account_id": link(ctx, "accounts", r.get("purchase_account_id")),
        "purchase_tax_id": link(ctx, "taxes", r.get("purchase_tax_id") or r.get("tax_id")),
        "item_type": text(r.get("item_type") or r.get("product_type"), 40),
        "status": status(r),
    }


def custom_field(r: dict[str, Any], label: str) -> Any:
    for cf in r.get("custom_fields") or []:
        if str(cf.get("label", "")).strip().lower() == label.lower():
            return cf.get("value")
    return None


def vendor_fields(r: dict[str, Any], _: Ctx) -> dict[str, Any]:
    return {
        "contact_name": text(r.get("contact_name"), 300) or "(no name)",
        "company_name": text(r.get("company_name"), 300),
        "vendor_display_name": text(r.get("vendor_name") or r.get("contact_name"), 300),
        # In this org the TIN is the custom field "TIN" (cf_tin); Zoho's own tax_reg_no is empty (21 Dec 2026).
        "tax_reg_no": text(r.get("tax_reg_no") or r.get("cf_tin") or custom_field(r, "TIN"), 60),
        "email": text(r.get("email"), 200),
        "phone": text(r.get("phone"), 60),
        "mobile": text(r.get("mobile"), 60),
        "website": text(r.get("website"), 300),
        "currency_code": text(r.get("currency_code"), 10),
        "payment_terms": integer(r.get("payment_terms")),
        "payment_terms_label": text(r.get("payment_terms_label"), 100),
        "outstanding_payable_amount": num(r.get("outstanding_payable_amount")),
        "unused_credits_payable_amount": num(r.get("unused_credits_payable_amount")),
        "status": status(r),
    }


def masked(value: Any) -> str | None:
    tail = last4(value)
    return f"****{tail}" if tail else None


def vendor_children(ctx: Ctx, vendor: Vendor, r: dict[str, Any]) -> None:
    """Contacts, addresses and bank accounts of one vendor, replaced as a whole set (from the vendor's detail)."""
    s, org, zid = ctx.session, ctx.org, vendor.zoho_id
    for model in (VendorContact, VendorAddress, VendorBankAccount):
        s.execute(delete(model).where(model.vendor_id == vendor.id))
    common = {
        "zoho_org_id": org,
        "source": "zoho",
        "synced_at": ctx.now,
        "zoho_last_modified": vendor.zoho_last_modified,
    }
    for i, p in enumerate(r.get("contact_persons") or []):
        s.add(
            VendorContact(
                **common,
                zoho_id=str(p.get("contact_person_id") or f"{zid}:person:{i}"),
                vendor_id=vendor.id,
                first_name=text(p.get("first_name"), 100),
                last_name=text(p.get("last_name"), 100),
                email=text(p.get("email"), 200),
                phone=text(p.get("phone"), 60),
                mobile=text(p.get("mobile"), 60),
                designation=text(p.get("designation"), 100),
                is_primary_contact=bool(p.get("is_primary_contact")),
                raw=scrub(p),
            )
        )
    for kind in ("billing", "shipping"):
        a = r.get(f"{kind}_address") or {}
        if not any(a.get(k) for k in ("address", "street2", "city", "state", "zip", "country", "attention")):
            continue
        s.add(
            VendorAddress(
                **common,
                zoho_id=str(a.get("address_id") or f"{zid}:{kind}"),
                vendor_id=vendor.id,
                address_type=kind,
                attention=text(a.get("attention"), 200),
                address=text(a.get("address")),
                street2=text(a.get("street2")),
                city=text(a.get("city"), 100),
                state=text(a.get("state"), 100),
                zip=text(a.get("zip"), 20),
                country=text(a.get("country"), 100),
                phone=text(a.get("phone"), 60),
                raw=scrub(a),
            )
        )
    for i, b in enumerate(r.get("bank_accounts") or r.get("vendor_bank_accounts") or []):
        s.add(
            VendorBankAccount(
                **common,
                zoho_id=str(b.get("account_id") or b.get("bank_account_id") or f"{zid}:bank:{i}"),
                vendor_id=vendor.id,
                bank_name=text(b.get("bank_name"), 200),
                account_holder_name=text(b.get("beneficiary_name") or b.get("account_holder_name"), 200),
                account_number_last4=last4(b.get("account_number")),
                ifsc_or_routing=masked(b.get("routing_number") or b.get("ifsc")),
                is_primary=bool(b.get("is_primary") or b.get("is_default")),
                raw=scrub(b),
            )
        )
    s.flush()


# Import order matters: items link to accounts and taxes, documents (later) to vendors.
SPECS: dict[str, Spec] = {
    "accounts": Spec("accounts", "chartofaccounts", "chartofaccounts", "account_id", Account, account_fields,
                     params={"filter_by": "AccountType.All"}),
    "taxes": Spec("taxes", "settings/taxes", "taxes", "tax_id", Tax, tax_fields),
    # Zoho answers {"data": {"payment_terms": [...]}} here (seen on the first real run, 21 Dec 2026).
    "payment_terms": Spec("payment_terms", "settings/paymentterms", "data.payment_terms", "payment_terms_id",
                          PaymentTerm, term_fields, paged=False, id_of=term_id),
    "currencies": Spec("currencies", "settings/currencies", "currencies", "currency_id", Currency, currency_fields),
    "items": Spec("items", "items", "items", "item_id", Item, item_fields, params={"filter_by": "Status.All"}),
    "vendors": Spec("vendors", "contacts", "contacts", "contact_id", Vendor, vendor_fields,
                    params={"contact_type": "vendor", "filter_by": "Status.All"},
                    detail_key="contact", children=vendor_children),
}  # fmt: skip
REFERENCE_ORDER = ("accounts", "taxes", "payment_terms", "currencies", "items", "vendors")
