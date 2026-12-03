"""Data-quality checks for the Zoho data the collections depend on. READ-ONLY: it only lists what the team should fix in
Zoho (the backend never writes to Zoho). Every finding says where to fix it.

Checks: duplicate or near-duplicate CRM accounts (names equal after ignoring Corp / Corporation / Inc / Co / Ltd and
punctuation, or one typo apart), parent names spelled in several ways, clients split over several contacts, phone numbers
that are not usable mobile numbers, the same number or email shared by unrelated parents, and invalid email addresses.
"""

import re
from collections import defaultdict
from difflib import SequenceMatcher
from typing import Any

from app.domain.accounts import name_key
from app.domain.clients_build import normalize_phone

EMAIL_OK = re.compile(r"^[^@\s,;]+@[^@\s,;]+\.[^@\s,;]{2,}$")
SIMILAR = 0.93  # two different names this alike are probably the same company with a typo


def phone_problem(raw: Any) -> str | None:
    """Why a number cannot receive a text message, or None when it is a Philippine mobile number (63 9xx xxx xxxx)."""
    digits = re.sub(r"\D", "", str(raw or ""))
    if not digits:
        return None
    n = normalize_phone(digits)
    if n and len(n) == 12 and n.startswith("639"):
        return None
    if len(digits) < 9:
        return "too short"
    if len(digits) > 12:
        return "too long"
    if n and n.startswith(("632", "633", "634", "635", "636", "637", "638")) or digits.startswith("0") and not digits.startswith("09"):  # fmt: skip
        return "looks like a landline (cannot receive SMS)"
    return "not a valid mobile number"


def email_problem(raw: Any) -> str | None:
    text = str(raw or "").strip()
    if not text:
        return None
    if re.search(r"[;,\s]", text):
        return "more than one email, or spaces"
    return None if EMAIL_OK.match(text) else "not a valid email address"


def duplicate_accounts(accounts: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """CRM accounts that share a normalised name."""
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for a in accounts:
        key = name_key(a["name"])
        if key:
            groups[key].append(a)
    out = []
    for key, rows in groups.items():
        if len(rows) > 1:
            out.append({"name_key": key, "accounts": [{k: r.get(k) for k in ("zoho_id", "name", "customer_status", "parent_account")} for r in rows]})  # fmt: skip
    return sorted(out, key=lambda g: g["name_key"])


def similar_names(names: list[str]) -> list[dict[str, Any]]:
    """Different names that are probably the same company (a typo, a missing word). Compared within the same first letters."""
    by_key: dict[str, set[str]] = defaultdict(set)
    for n in names:
        if name_key(n):
            by_key[name_key(n)].add(n)
    keys = sorted(by_key)
    buckets: dict[str, list[str]] = defaultdict(list)
    for k in keys:
        buckets[k[:4]].append(k)
    out = []
    for bucket in buckets.values():
        for i, a in enumerate(bucket):
            for b in bucket[i + 1 :]:
                if SequenceMatcher(None, a, b).ratio() >= SIMILAR:
                    out.append({"a": sorted(by_key[a]), "b": sorted(by_key[b])})
    return out


def spelling_variants(names: list[str]) -> list[dict[str, Any]]:
    """The same company name written in more than one way (for example 'RDO Foods Corp.' and 'RDO Foods Corporation')."""
    by_key: dict[str, set[str]] = defaultdict(set)
    for n in names:
        if name_key(n):
            by_key[name_key(n)].add(str(n).strip())
    return sorted(({"name_key": k, "spellings": sorted(v)} for k, v in by_key.items() if len(v) > 1), key=lambda g: g["name_key"])  # fmt: skip


def contact_findings(clients: list[dict[str, Any]]) -> dict[str, Any]:
    """Phone and email problems of the contacts the backend would use, and numbers shared by unrelated parents."""
    bad_phone, bad_email = [], []
    by_phone: dict[str, set[str]] = defaultdict(set)
    by_email: dict[str, set[str]] = defaultdict(set)
    for c in clients:
        who = {"client": c["client_name"], "client_id": c["client_id"]}
        if c["preferred_channel"] == "NONE":
            continue
        if p := phone_problem(c.get("phone")):
            bad_phone.append({**who, "phone": c.get("phone"), "problem": p})
        if e := email_problem(c.get("email")):
            bad_email.append({**who, "email": c.get("email"), "problem": e})
        parent = c["client_id"].split("___")[0]
        if c.get("phone"):
            by_phone[c["phone"]].add(parent)
        if c.get("email"):
            by_email[c["email"].lower()].add(parent)
    shared = [
        {"contact": k, "parents": sorted(v)} for d in (by_phone, by_email) for k, v in d.items() if len(v) > 1
    ]
    return {"bad_phone": bad_phone, "bad_email": bad_email, "shared_by_unrelated_parents": sorted(shared, key=lambda x: x["contact"])}  # fmt: skip


def split_parents(clients: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Parents that became several clients because their branches use different contacts (check they are meant to be)."""
    by_parent: dict[str, list[str]] = defaultdict(list)
    for c in clients:
        by_parent[c["client_id"].split("___")[0]].append(c["client_id"].split("___", 1)[1])
    return sorted(({"parent": p, "contacts": v} for p, v in by_parent.items() if len(v) > 1), key=lambda g: -len(g["contacts"]))  # fmt: skip
