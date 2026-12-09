"""Groups the open invoices into reminder clients: payer account x contact mobile number. Pure, no database.

For every invoice: who pays (domain.payer), which contact of the payer (domain.payer_contact), then the group key
PAYER NAME (upper) + "___" + mobile, or + "___" + email when there is no mobile. Invoices that cannot be assigned
(no contact, a hierarchy conflict, not linked to CRM) are not grouped: they are listed for Contacts to Fix."""

from dataclasses import dataclass, field
from typing import Any

from app.domain.clients_build import is_internal
from app.domain.payer import Account, resolve_payer
from app.domain.payer_contact import pick_payer_contact

JACKSON = "jackson lim"


@dataclass
class InvoiceIn:
    number: str
    balance: float
    due_date: str
    rule_due_date: str
    customer_id: str
    customer_name: str
    account_id: str | None
    salesperson: str
    old_company_key: str
    old_client_id: str
    counter_date: str = ""
    credit_terms: str = ""


@dataclass
class Group:
    key: str
    payer_id: str
    payer_name: str
    person: str
    mobile: str
    email: str
    owner: str
    collection_schedule: tuple[str, ...]
    invoices: list[InvoiceIn] = field(default_factory=list)
    branch_ids: set[str] = field(default_factory=set)
    internal: bool = False
    jackson: bool = False

    @property
    def branch_count(self) -> int:
        return len(self.branch_ids)

    def overdue_total(self, today: str) -> float:
        return round(sum(i.balance for i in self.invoices if i.rule_due_date and i.rule_due_date < today), 2)


@dataclass
class FixItem:
    payer_id: str | None
    payer_name: str
    code: str
    detail: str
    chain: str = ""  # the accounts involved, for a parent problem: 'A > B'


@dataclass
class GroupResult:
    groups: list[Group]
    fix: list[FixItem]


def build_groups(
    invoices: list[InvoiceIn],
    accounts: dict[str, Account],
    contacts_by_account: dict[str, list[dict[str, Any]]],
    today: str,
) -> GroupResult:
    groups: dict[str, Group] = {}
    fix: dict[tuple[str | None, str], FixItem] = {}
    totals: dict[str, float] = {}

    def add_fix(payer_id: str | None, name: str, code: str, number: str, chain: str = "") -> None:
        item = fix.setdefault((payer_id or name, code), FixItem(payer_id, name, code, "", chain))
        item.detail = (item.detail + ", " if item.detail else "") + number

    for i in invoices:
        payer = resolve_payer(i.account_id or "", accounts)
        if payer.issue or not payer.payer_id:
            own = accounts.get(i.account_id or "")
            names = [accounts[c].name for c in payer.chain if c in accounts]
            add_fix(
                i.account_id, own.name if own else i.customer_name, payer.issue or "NOT_LINKED", i.number,
                " > ".join(names) if len(names) > 1 else "",
            )  # fmt: skip
            continue
        acct = accounts[payer.payer_id]
        picked = pick_payer_contact(contacts_by_account.get(acct.id, []))
        if picked is None or picked.status == "NO_CONTACT":
            add_fix(acct.id, acct.name, "NO_CONTACT", i.number)
            continue
        if picked.status == "NO_MOBILE":
            add_fix(acct.id, acct.name, "NO_MOBILE", i.number)
        tail = picked.mobile or picked.email.lower()
        key = f"{acct.name.strip().upper()}___{tail}"
        g = groups.get(key)
        if g is None:
            g = groups[key] = Group(
                key,
                acct.id,
                acct.name,
                picked.person,
                picked.mobile,
                picked.email,
                acct.owner or "",
                acct.collection_schedule,
            )
        g.invoices.append(i)
        g.branch_ids.add(i.customer_id)
        g.internal = g.internal or is_internal(acct.name, i.customer_name, picked.email)
        g.jackson = g.jackson or JACKSON in (i.salesperson or "").lower()
        totals[key] = totals.get(key, 0) + i.balance
    return GroupResult(
        sorted(groups.values(), key=lambda g: (-totals[g.key], g.key)),
        sorted(fix.values(), key=lambda f: (f.payer_name, f.code)),
    )
