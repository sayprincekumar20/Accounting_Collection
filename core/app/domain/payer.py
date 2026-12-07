"""Who pays an invoice: the account itself or, when "Bill to parent" is on, its parent (up the chain). Pure, no database.

Account Level (Standalone, Branch, Parent, Sub-Parent) confirms the hierarchy. A contradiction is never guessed: it is
returned as an issue code and the client goes to Contacts to Fix."""

from dataclasses import dataclass

LEVELS_WITH_PARENT = {"branch", "sub-parent"}


@dataclass(frozen=True)
class Account:
    id: str
    name: str
    level: str | None
    parent_id: str | None
    bill_to_parent: bool | None
    owner: str | None
    collection_schedule: tuple[str, ...]


@dataclass(frozen=True)
class Payer:
    payer_id: str | None
    chain: tuple[str, ...]
    issue: str | None


def _level(a: Account) -> str:
    v = (a.level or "").strip().lower()
    return "" if v in ("", "-none-") else v


def _parent(a: Account) -> str | None:
    """The real parent id. Zoho often fills Parent Account with the account itself: that means no parent."""
    return None if not a.parent_id or a.parent_id == a.id else a.parent_id


def _own_issue(a: Account) -> str | None:
    level = _level(a)
    if level == "standalone" and _parent(a):
        return "STANDALONE_HAS_PARENT"
    if level in LEVELS_WITH_PARENT and not _parent(a):
        return "NO_PARENT"
    return None


def resolve_payer(account_id: str, accounts: dict[str, Account]) -> Payer:
    current = accounts.get(account_id)
    if current is None:
        return Payer(None, (), "NOT_LINKED")
    chain = [current.id]
    seen = {current.id}
    while True:
        if issue := _own_issue(current):
            return Payer(None, tuple(chain), issue)
        parent_id = _parent(current)
        if (
            current.bill_to_parent is not True or not parent_id
        ):  # the tick only counts when a real parent exists
            return Payer(current.id, tuple(chain), None)
        nxt = accounts.get(parent_id)
        if nxt is None:
            return Payer(None, tuple(chain), "PARENT_NOT_SYNCED")
        if nxt.id in seen:
            return Payer(None, tuple(chain), "LOOP")
        if _level(nxt) in ("standalone", "branch"):
            return Payer(None, tuple(chain), "PARENT_LEVEL_INVALID")
        chain.append(nxt.id)
        seen.add(nxt.id)
        current = nxt
