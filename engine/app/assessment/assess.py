"""Consolidate document facts, check documents against each other, compare with Zoho, and
recommend a status. Pure function over extraction results: easy to test and to re-run."""

import re
from dataclasses import asdict, dataclass, field
from datetime import date
from typing import Any

from app.assessment import policy
from app.assessment.alerts import DOCUMENT_LABELS
from app.assessment.matching import (
    DIFFERENT,
    LIKELY_SAME,
    SAME,
    match_address,
    match_business,
    match_person,
    match_tin,
    natural_person_name,
)
from app.extraction.normalize import normalize_name


@dataclass
class DocInput:
    document_id: str
    file_name: str
    document_type: str
    fields: dict[str, dict]            # FieldResult dicts from extraction
    validity_status: str | None = None
    valid_until: str | None = None
    issues: list[dict] = field(default_factory=list)
    other_fields: list[dict] = field(default_factory=list)  # every other labelled item


@dataclass
class Fact:
    attribute: str
    value: str
    document_id: str
    file_name: str
    document_type: str
    source_field: str
    grounding: str | None
    confidence: float | None


# attribute -> [(document type, field)] in order of preference for the proposed value
SOURCES = {
    "owner_name": [("DTI_BN_CERT", "owner_name"), ("MAYORS_PERMIT", "owner_name"),
                   ("GOVERNMENT_ID", "full_name"), ("BIR_2303", "taxpayer_name"),
                   ("CUSTOMER_INFO_SHEET", "contact_person")],
    "business_name": [("DTI_BN_CERT", "business_name"), ("BIR_2303", "trade_name"),
                      ("MAYORS_PERMIT", "business_name"),
                      ("CUSTOMER_INFO_SHEET", "company_name")],
    "registered_name": [("BIR_2303", "taxpayer_name")],
    "tin": [("BIR_2303", "tin"), ("GOVERNMENT_ID", "tin"), ("CUSTOMER_INFO_SHEET", "tin")],
    "address": [("BIR_2303", "registered_address"), ("MAYORS_PERMIT", "business_address"),
                ("CUSTOMER_INFO_SHEET", "billing_address")],
    # contact details: the customer's own form first, then items printed on documents
    "email": [("CUSTOMER_INFO_SHEET", "email")],
    "phone": [("CUSTOMER_INFO_SHEET", "phone")],
    "contact_person": [("CUSTOMER_INFO_SHEET", "contact_person")],
    "taxpayer_type": [("BIR_2303", "taxpayer_type")],
    "line_of_business": [("BIR_2303", "line_of_business"), ("MAYORS_PERMIT", "line_of_business")],
}
_MATCHERS = {
    "owner_name": match_person,
    "business_name": match_business,
    "registered_name": match_business,
    "tin": lambda a, b: match_tin(a, b, ignore_branch=True),  # a TIN ID has no branch code
    "address": match_address,
    "email": lambda a, b: SAME if a.strip().lower() == b.strip().lower() else DIFFERENT,
    "phone": lambda a, b: SAME if _phone_key(a) == _phone_key(b) else DIFFERENT,
}
# Documents that expire: their validity must be known before an account can be ACTIVE.
EXPIRING_DOCUMENTS = {"MAYORS_PERMIT", "DTI_BN_CERT", "GOVERNMENT_ID", "BARANGAY_CLEARANCE",
                      "FOOD_SAFETY_PERMIT"}
_SEVERITY = {"owner_name": "CRITICAL", "tin": "CRITICAL", "business_name": "WARNING",
             "registered_name": "WARNING", "address": "INFO", "email": "INFO", "phone": "INFO"}
_REASONS = {
    "address": "Business address and registered address can legitimately differ "
               "(e.g. branch or stall vs owner's residence).",
    "business_name": "Trade/brand names can differ from the registered name.",
    "email": "A business can use several email addresses.",
    "phone": "A business can use several phone numbers.",
}
_EMAIL_LABEL = re.compile(r"e-?mail", re.IGNORECASE)
_PHONE_LABEL = re.compile(r"tel|phone|mobile|cell|contact no", re.IGNORECASE)


def _phone_key(value: str) -> str:
    digits = re.sub(r"\D", "", value or "")
    if digits.startswith("63"):
        digits = digits[2:]
    return digits.lstrip("0")


def _is_sole_prop(docs: list[DocInput]) -> bool:
    for d in docs:
        if d.document_type == "BIR_2303":
            t = (d.fields.get("taxpayer_type") or {}).get("value") or ""
            return "PROPRIETOR" in t.upper() or "INDIVIDUAL" in t.upper()
    return True  # DTI/permit-only accounts are sole proprietors in practice


_EXPIRY_FIELD = {"DTI_BN_CERT": "valid_to", "MAYORS_PERMIT": "valid_until",
                 "GOVERNMENT_ID": "expiry_date"}


def valid_until_source(d: DocInput) -> str | None:
    """Plain-language origin of a document's valid-until date, e.g.
    'valid_to as printed: 29 June 2028' or 'derived: Dec 31 of the date issued (02/04/2026)'."""
    for issue in d.issues:
        if issue.get("code") == "NO_EXPIRY_PRINTED":
            return "no expiry date printed on this document"
    if d.validity_status == "NO_EXPIRY" or d.document_type in ("BIR_2303", "CUSTOMER_INFO_SHEET"):
        return "no expiry for this document type"
    for issue in d.issues:
        if issue.get("code") == "VALIDITY_DERIVED":
            return "derived: " + str(issue.get("message", ""))
    name = _EXPIRY_FIELD.get(d.document_type)
    printed = ((d.fields.get(name) or {}).get("value")) if name else None
    if printed:
        return f"{name} as printed: {printed}"
    return None


def collect_facts(docs: list[DocInput]) -> dict[str, list[Fact]]:
    sole_prop = _is_sole_prop(docs)
    facts: dict[str, list[Fact]] = {a: [] for a in SOURCES}
    for attribute, sources in SOURCES.items():
        for doc_type, field_name in sources:
            if attribute == "owner_name" and doc_type == "BIR_2303" and not sole_prop:
                continue  # a corporation's taxpayer name is not a person
            for d in docs:
                f = d.fields.get(field_name) if d.document_type == doc_type else None
                if (attribute == "owner_name" and doc_type == "CUSTOMER_INFO_SHEET" and f
                        and "OWNER" not in str((d.fields.get("contact_position") or {})
                                               .get("value", "")).upper()):
                    continue  # the contact person is the owner only if the form says so
                if f and f.get("value"):
                    facts[attribute].append(Fact(
                        attribute, f["value"], d.document_id, d.file_name, d.document_type,
                        field_name, f.get("grounding"), f.get("confidence")))
    # Items printed on documents outside the predefined fields (e.g. the permit's telephone)
    for d in docs:
        for o in d.other_fields:
            label, value = str(o.get("label", "")), str(o.get("value", "")).strip()
            attribute = ("email" if _EMAIL_LABEL.search(label) and "@" in value else
                         "phone" if _PHONE_LABEL.search(label) and _phone_key(value) else None)
            if attribute and not is_own_contact(attribute, value):
                facts[attribute].append(Fact(attribute, value, d.document_id, d.file_name,
                                             d.document_type, f"other: {label}", None, 0.8))
    return facts


def is_own_contact(attribute: str, value) -> bool:
    """Rare Global Food's own phone or email (e.g. on its form's letterhead)."""
    text = str(value or "").strip().lower()
    if attribute == "email":
        return any(text.endswith("@" + d) or text.endswith("." + d)
                   for d in policy.OWN_EMAIL_DOMAINS)
    digits = re.sub(r"\D", "", text)
    return any(digits.endswith(p) for p in policy.OWN_PHONES) if digits else False


def _customer_contact(facts: list[Fact], attribute: str) -> list[Fact]:
    """Phone / email the customer wrote in its own form fields (not letterheads or other items
    printed on permits), and never Rare Global Food's own."""
    return [f for f in facts if f.document_type in policy.CONTACT_SOURCE_TYPES
            and not str(f.source_field or "").startswith("other:")
            and not is_own_contact(attribute, f.value)]


def cross_check(facts: dict[str, list[Fact]]) -> list[dict]:
    results = []
    for attribute, matcher in _MATCHERS.items():
        items = facts.get(attribute, [])
        if len(items) < 2:
            continue
        pairs, worst, sheet_differs = [], SAME, False
        for i in range(len(items)):
            for j in range(i + 1, len(items)):
                a, b = items[i], items[j]
                if a.document_id == b.document_id:
                    continue
                verdict = matcher(a.value, b.value) or SAME
                pairs.append({"a": f"{a.document_type}:{a.value}",
                              "b": f"{b.document_type}:{b.value}", "result": verdict})
                # the customer's own sheet (handwritten, self-declared) never outranks an
                # official document: its difference is shown, but is not a conflict
                if "CUSTOMER_INFO_SHEET" in (a.document_type, b.document_type) and \
                        a.document_type != b.document_type and attribute in ("tin", "owner_name"):
                    sheet_differs = sheet_differs or verdict == DIFFERENT
                    continue
                if verdict == DIFFERENT or (verdict == LIKELY_SAME and worst == SAME):
                    worst = verdict
        if not pairs:
            continue
        status = {SAME: "CONSISTENT", LIKELY_SAME: "LIKELY_CONSISTENT",
                  DIFFERENT: "CONFLICT"}[worst]
        if sheet_differs and status != "CONFLICT":
            status = "DIFFERS"      # only the customer's own sheet differs: shown, not a conflict
        if status == "CONFLICT" and _SEVERITY[attribute] == "INFO":
            status = "DIFFERS"  # normal differences (several emails, branch vs residence)
        results.append({
            "attribute": attribute, "status": status,
            "severity": _SEVERITY[attribute] if status == "CONFLICT" else "INFO",
            "values": [{"document": f.file_name, "type": f.document_type, "value": f.value,
                        "confidence": f.confidence} for f in items],
            "pairs": pairs,
            "note": (_REASONS.get(attribute) if status in ("CONFLICT", "DIFFERS") else None)
            if not sheet_differs else "The customer's own sheet differs from the official "
                                      "document (handwriting?); the official document is used.",
        })
    return results


_IDENTITY = ("tin", "registered_name", "business_name", "owner_name")


def document_identity(docs: list[DocInput], facts: dict[str, list[Fact]],
                      snap: dict) -> dict[str, tuple[str, str | None]]:
    """Does each document belong to THIS customer? {document_id: (verdict, reason)}
    MATCH      its TIN equals the Account's, or a name on it matches the Account / Invoice Company
               / Owner Name, or it agrees with a document that does
    OTHER      its TIN differs from the Account's, or its TIN / owner differs from a matching
               document: documents of another business
    CONFLICT   documents disagree on TIN / owner and none matches the Account: cannot tell which
    UNCONFIRMED nothing on it can be compared with the Account (no TIN in Zoho, names differ)"""
    from app.assessment.matching import match_business, match_person, match_tin
    zoho_tin = snap.get("Tax_Identification_Number_TIN")
    account_names = [snap.get("Account_Name"), snap.get("Invoice_Company_Name")]
    owner = snap.get("Owner_Name")
    # a Government ID names a person: also compare it with the Account's contacts
    contact_names = [c.get("name") for c in (snap.get("_contacts") or []) if c.get("name")]
    per_doc: dict[str, dict[str, list[str]]] = {d.document_id: {} for d in docs}
    for attr in _IDENTITY:
        for f in facts.get(attr, []):
            per_doc.setdefault(f.document_id, {}).setdefault(attr, []).append(str(f.value))

    def names_of(v):
        return v.get("registered_name", []) + v.get("business_name", [])

    verdict: dict[str, tuple[str, str | None]] = {}
    for d in docs:
        v = per_doc.get(d.document_id, {})
        tins = v.get("tin", [])
        if zoho_tin and any(match_tin(t, zoho_tin, ignore_branch=True) == DIFFERENT for t in tins):
            verdict[d.document_id] = ("OTHER", f"TIN {tins[0]} differs from the Account's TIN "
                                               f"{zoho_tin}")
        elif zoho_tin and any(match_tin(t, zoho_tin, ignore_branch=True) == SAME for t in tins):
            verdict[d.document_id] = ("MATCH", None)
        elif any(match_business(n, a) in (SAME, LIKELY_SAME)
                 for n in names_of(v) for a in account_names if a) or any(
                match_person(o, p) in (SAME, LIKELY_SAME)
                for o in v.get("owner_name", [])
                for p in ([owner] + (contact_names if d.document_type == "GOVERNMENT_ID" else []))
                if p):
            verdict[d.document_id] = ("MATCH", None)
    # documents that agree with a matching document match too; those that conflict are OTHER
    anchors = [per_doc.get(i, {}) for i, (x, _) in verdict.items() if x == "MATCH"]

    def conflict(a: dict, b: dict) -> str | None:
        for t in a.get("tin", []):
            for u in b.get("tin", []):
                if match_tin(t, u, ignore_branch=True) == DIFFERENT:
                    return f"TIN {t} differs from {u}"
        for o in a.get("owner_name", []):
            for p in b.get("owner_name", []):
                if match_person(o, p) == DIFFERENT:
                    return f"owner {o} differs from {p}"
        return None

    def agrees(a: dict, b: dict) -> bool:
        return any(match_tin(t, u, ignore_branch=True) == SAME
                   for t in a.get("tin", []) for u in b.get("tin", [])) or any(
            match_business(n, m) in (SAME, LIKELY_SAME) for n in names_of(a) for m in names_of(b))

    for d in docs:
        if d.document_id in verdict:
            continue
        v = per_doc.get(d.document_id, {})
        clash = next((c for a in anchors if (c := conflict(v, a))), None)
        if clash:
            verdict[d.document_id] = ("OTHER", f"{clash} on a document of this customer")
        elif anchors and any(agrees(v, a) for a in anchors):
            verdict[d.document_id] = ("MATCH", None)
        else:
            others = [per_doc.get(o.document_id, {}) for o in docs
                      if o.document_id != d.document_id]
            clash = next((c for o in others if (c := conflict(v, o))), None)
            verdict[d.document_id] = (
                ("CONFLICT", f"documents of different businesses ({clash}); none matches "
                             "the Account") if clash else
                ("UNCONFIRMED", "no TIN in Zoho to compare, and the names on it do not match "
                                "the Account") if v else ("UNCONFIRMED", None))
    return verdict


def _best(facts: list[Fact]) -> Fact | None:
    """First source in preference order whose value is reasonably confident."""
    good = [f for f in facts if (f.confidence or 0) >= policy.MIN_CONFIDENCE_FOR_PROPOSAL]
    return (good or facts or [None])[0]


def _confidence(chosen: Fact, facts: list[Fact], matcher) -> float:
    agreeing = [f for f in facts if f.document_id != chosen.document_id
                and matcher(chosen.value, f.value) in (SAME, LIKELY_SAME)]
    base = chosen.confidence or 0.5
    return round(min(0.98, base + 0.05 * len(agreeing)), 2)


# Words in a file name that say which document the file is
_NAME_HINTS = {
    "BIR_2303": ("2303", "bir", "cor", "certificate of registration"),
    "DTI_BN_CERT": ("dti", "business name"),
    "SEC_CERT": ("sec", "incorporation"),
    "MAYORS_PERMIT": ("mayor", "permit", "business permit"),
    "GIS": ("gis", "general information"),
}


def _named_for(doc) -> bool:
    """True when the file name says it is this document type (e.g. '2303_SMMegaFood.pdf')."""
    import re
    name = re.sub(r"[_\-.]+", " ", str(doc.file_name or "").lower())
    return any(re.search(rf"\b{re.escape(h)}\b", name) for h in
               _NAME_HINTS.get(doc.document_type, ()))


def _proposal(zoho_field, current, proposed, action, confidence, sources, reason,
              attention=False, grounding=None, agreeing=0) -> dict:
    return {"zoho_field": zoho_field, "current_value": current, "proposed_value": proposed,
            "action": action, "confidence": confidence, "sources": sources, "reason": reason,
            "grounding": grounding,           # how the chosen value was confirmed
            "agreeing_documents": agreeing,   # documents (incl. the chosen one) with this value
            "needs_attention": attention or (confidence is not None
                                             and confidence < policy.MIN_CONFIDENCE_FOR_PROPOSAL)}


def _src(f: Fact) -> dict:
    return {"document": f.file_name, "type": f.document_type, "field": f.source_field,
            "value": f.value, "grounding": f.grounding, "confidence": f.confidence}


def _compare_field(zoho_field: str, current: Any, chosen: Fact | None, proposed: str | None,
                   matcher, facts: list[Fact], conflict: bool, *, allow_correct: bool = True,
                   extra_reason: str = "") -> dict | None:
    if chosen is None or not proposed:
        return None
    sources = [_src(f) for f in facts]
    conf = _confidence(chosen, facts, matcher)
    agreeing = 1 + sum(1 for f in facts if f.document_id != chosen.document_id
                       and matcher(chosen.value, f.value) in (SAME, LIKELY_SAME))
    extra = {"grounding": chosen.grounding, "agreeing": agreeing}
    if conflict:
        return _proposal(zoho_field, current, None, "REVIEW_CONFLICT", None, sources,
                         "Documents disagree on this value; the reviewer must choose.", True)
    if current in (None, "", []):
        return _proposal(zoho_field, current, proposed, "FILL", conf, sources,
                         "Zoho is empty; value found on documents.", **extra)
    verdict = matcher(str(current), proposed)
    if verdict in (SAME, LIKELY_SAME):
        # Zoho and the document are independent sources; agreement confirms the value even
        # when OCR could not (low document confidence), so nothing needs a person's attention.
        p = _proposal(zoho_field, current, current, "MATCH", conf, sources,
                      "Zoho matches the documents." if verdict == SAME else
                      "Zoho matches the documents (minor wording difference).", **extra)
        p["needs_attention"] = False
        return p
    if not allow_correct:
        return _proposal(zoho_field, current, None, "DIFFERS", conf, sources,
                         "Zoho differs from the documents; not changed automatically. "
                         + extra_reason, True, **extra)
    return _proposal(zoho_field, current, proposed, "CORRECT", conf, sources,
                     ("Zoho differs from the documents. " + extra_reason).strip(), **extra)


# Business decision (Dec 2026): when the account has a BIR 2303 that gives the value, the BIR 2303
# is the only source of truth for the TIN and the address (billing fields and the address check);
# the same value on other documents is shown as "seen on the documents" but not used. Only when the
# BIR 2303 is missing (or does not show that value) are the other documents used.
OFFICIAL_SOURCE = "BIR_2303"
ADDRESS_FALLBACK = ("CUSTOMER_INFO_SHEET", "MAYORS_PERMIT")     # when there is no BIR 2303


def official(facts: list[Fact]) -> list[Fact]:
    """The BIR 2303's values if it gives any, otherwise every document's values."""
    return [f for f in facts if f.document_type == OFFICIAL_SOURCE] or list(facts)


def _lookup_name(value):
    return value.get("name") if isinstance(value, dict) else value


def billing_address_proposals(snap: dict, address_facts: list[Fact]) -> list[dict]:
    from app.assessment.address import parse, same_part
    source = _best([f for f in address_facts if f.document_type == OFFICIAL_SOURCE])
    if source is None:                    # no BIR 2303 address: the next best document
        for doc_type in ADDRESS_FALLBACK:
            source = _best([f for f in address_facts if f.document_type == doc_type])
            if source:
                break
        source = source or _best(address_facts)
    if source is None:
        return []
    parts = parse(source.value)

    def same(a, b):
        return SAME if same_part(a, b) else DIFFERENT
    where = DOCUMENT_LABELS.get(source.document_type, source.document_type)
    out = []
    for zoho_field, value, current, matcher in (
            ("Billing_Street", parts["street"], snap.get("Billing_Street"), match_address),
            ("Billing_Barangay", parts["barangay"], snap.get("Billing_Barangay"), same),
            ("Billing_City1", parts["city"], _lookup_name(snap.get("Billing_City1")), same),
            ("Billing_Province", parts["province"], snap.get("Billing_Province"), same),
            ("Billing_Code", parts["zip"], snap.get("Billing_Code"), same)):
        if not value:
            continue
        p = _compare_field(zoho_field, None if current in ("-None-",) else current, source,
                           value,
                           lambda a, b, m=matcher: m(a, b) or DIFFERENT, [source], False,
                           allow_correct=True,
                           extra_reason=f"Part of the address on the {where}.")
        if p:
            p["needs_attention"] = p["action"] != "MATCH"
            out.append(p)
    return out


def assess(snapshot: dict, docs: list[DocInput], today: date) -> dict:
    facts = collect_facts(docs)
    checks = cross_check(facts)
    conflict = {c["attribute"] for c in checks if c["status"] == "CONFLICT"
                and c["severity"] in ("CRITICAL", "WARNING")}
    snap = snapshot or {}
    proposals: list[dict] = []

    # Owner_Name (person). Zoho often holds the CRM record owner (sales rep) here.
    owner = _best(facts["owner_name"])
    if owner:
        note = ""
        record_owner = (snap.get("Owner") or {}).get("name") if isinstance(
            snap.get("Owner"), dict) else None
        if record_owner and match_person(snap.get("Owner_Name"), record_owner) == SAME:
            note = (f"Zoho Owner_Name equals the CRM record owner ({record_owner}), "
                    "the sales rep, not the business owner.")
        p = _compare_field("Owner_Name", snap.get("Owner_Name"), owner,
                           natural_person_name(owner.value), match_person, facts["owner_name"],
                           "owner_name" in conflict, extra_reason=note)
        if p:
            proposals.append(p)

    # TIN: the BIR 2303 when it gives one, else the other documents (see OFFICIAL_SOURCE)
    tin = _best(official(facts["tin"]))
    if tin:
        tin_value = (next((d.fields["tin"].get("normalized") for d in docs
                           if d.document_id == tin.document_id), None) or tin.value)
        p = _compare_field("Tax_Identification_Number_TIN", snap.get(
            "Tax_Identification_Number_TIN"), tin, tin_value, match_tin, official(facts["tin"]),
            "tin" in conflict)
        if p:
            proposals.append(p)

    # Type of business organization (picklist)
    ttype = _best(facts["taxpayer_type"])
    form = policy.business_form(ttype.value if ttype else None,
                                snap.get("Type_of_Business_Organization"))
    if ttype:
        zoho_value = policy.BUSINESS_FORM_TO_ZOHO.get(form)
        if zoho_value:
            p = _compare_field("Type_of_Business_Organization",
                               snap.get("Type_of_Business_Organization"), ttype, zoho_value,
                               lambda a, b: SAME if policy.business_form(a, None) ==
                               policy.business_form(b, None) else DIFFERENT,
                               facts["taxpayer_type"], False)
            if p:
                proposals.append(p)
        else:
            proposals.append(_proposal(
                "Type_of_Business_Organization", snap.get("Type_of_Business_Organization"),
                None, "NO_PICKLIST_VALUE", None, [_src(ttype)],
                f"Documents say {ttype.value}; the Zoho picklist has no matching value.", True))

    # Invoice company name: registered name for corporations, business name otherwise
    name_attr = "registered_name" if form in ("CORPORATION", "PARTNERSHIP") else "business_name"
    name = _best(facts[name_attr])
    if name:
        p = _compare_field("Invoice_Company_Name", snap.get("Invoice_Company_Name"), name,
                           " ".join(name.value.split()), match_business, facts[name_attr],
                           name_attr in conflict)
        if p:
            proposals.append(p)

    # Line of business -> Business_Style (fill only)
    lob = _best(facts["line_of_business"])
    if lob:
        p = _compare_field("Business_Style", snap.get("Business_Style"), lob, lob.value,
                           lambda a, b: SAME if normalize_name(a) == normalize_name(b)
                           else DIFFERENT, [lob], False, allow_correct=False)
        if p:
            proposals.append(p)

    # Address -> Zoho's billing fields (rules-1.6): one source by priority (customer sheet,
    # BIR 2303, Mayor's permit), split into street / barangay / city / province / ZIP;
    # each part is its own row and needs a reviewer (never written automatically)
    for p in billing_address_proposals(snap, facts["address"]):
        proposals.append(p)

    # Contact details -> Zoho (fill only; a different value is shown, never overwritten)
    # (Contact_Person is "Bank Contact Person" in this org's Accounts: not a target.)
    # rules-1.5: only from the customer's own form (Customer Information Sheet / credit
    # application fields), never another document's printed numbers or Rare Global Food's own
    for attribute, zoho_field, matcher in (
            ("email", "Email", _MATCHERS["email"]), ("phone", "Phone", _MATCHERS["phone"])):
        own = _customer_contact(facts[attribute], attribute)
        chosen = _best(own)
        if chosen:
            p = _compare_field(zoho_field, snap.get(zoho_field), chosen, chosen.value,
                               lambda a, b, m=matcher: m(a, b) or DIFFERENT,
                               own, False, allow_correct=False)
            if p:
                proposals.append(p)

    # Account name: compare only, never changed automatically
    biz = _best(facts["business_name"]) or _best(facts["registered_name"])
    if biz and snap.get("Account_Name"):
        verdict = max((match_business(snap["Account_Name"], f.value) or DIFFERENT
                       for f in facts["business_name"] + facts["registered_name"]),
                      key=[DIFFERENT, LIKELY_SAME, SAME].index)
        proposals.append(_proposal(
            "Account_Name", snap["Account_Name"], None,
            "MATCH" if verdict != DIFFERENT else "DIFFERS", None,
            [_src(f) for f in facts["business_name"] + facts["registered_name"]],
            "Account name matches a name on the documents." if verdict != DIFFERENT else
            "Account name differs from the names on the documents (brand vs registered "
            "name, or documents of another business?). Not changed automatically.",
            verdict == DIFFERENT))

    # Requirements and validity. Several files can hold the same document (e.g. a BIR 2303
    # inside a credit application): prefer the file named for it, e.g. "2303_SMMegaFood.pdf".
    required = policy.REQUIRED_DOCUMENTS[form]
    by_type: dict[str, list[DocInput]] = {}
    for d in docs:
        by_type.setdefault(d.document_type, []).append(d)
    identity = document_identity(docs, facts, snap)
    requirements = []
    for doc_type in required:
        candidates = sorted(by_type.get(doc_type, []), key=lambda d: (
            identity.get(d.document_id, ("UNCONFIRMED",))[0] in ("MATCH", "UNCONFIRMED"),
            d.validity_status in ("VALID", "NO_EXPIRY"), _named_for(d), d.valid_until or ""),
            reverse=True)
        best = candidates[0] if candidates else None
        who, why = identity.get(best.document_id, ("UNCONFIRMED", None)) if best else (None, None)
        status = ("MISSING" if best is None else
                  "NOT_THIS_CUSTOMER" if who in ("OTHER", "CONFLICT") else
                  (best.validity_status or "UNKNOWN"))
        requirements.append({"document_type": doc_type, "status": status,
                             "file": best.file_name if best else None,
                             "valid_until": best.valid_until if best else None,
                             "valid_until_source": valid_until_source(best) if best else None,
                             "identity": who, "identity_note": why})

    # (Nov 2026, business decision) documents stay under the Account's Attachments only: no
    # rows to copy them into the file fields (BIR Registration COR, Business Permit, Business
    # registration). Those fields are still read as document sources if they hold a file.

    # Documents disagree on who the customer is: nothing from them may be applied until a
    # person decides which documents belong to this account. Suggestions stay visible.
    critical = [c["attribute"] for c in checks
                if c["status"] == "CONFLICT" and c["severity"] == "CRITICAL"]
    if critical:
        for p in proposals:
            if p["action"] in ("FILL", "CORRECT", "ATTACH"):
                p["action"], p["needs_attention"] = "HOLD", True
                p["reason"] = (f"On hold: documents disagree on {', '.join(critical)}. Confirm "
                               "which documents belong to this customer first. " + p["reason"])

    channel = policy.channel_of(snap)
    wet = policy.is_wet_market(channel)
    # Wet Market: any valid business document of this customer counts (also barangay clearance,
    # food safety permit), not only the required ones
    wet_valid = sorted({d.document_type for d in docs if wet
                        and d.document_type in policy.WET_MARKET_DOCUMENTS
                        and d.validity_status in ("VALID", "NO_EXPIRY", "EXPIRED")
                        and identity.get(d.document_id, ("UNCONFIRMED",))[0]
                        not in ("OTHER", "CONFLICT")
                        # an ID proves nothing unless its name is this customer's / contact's
                        and (d.document_type != "GOVERNMENT_ID"
                             or identity.get(d.document_id, ("UNCONFIRMED",))[0] == "MATCH")})
    recommendation, reasons = _recommend(checks, requirements, docs, wet_valid)
    activation = activation_checks(snap, facts, proposals, form, wet)
    failed = [c for c in activation if c["status"] == "FAIL"]
    if recommendation == "ACTIVE" and failed:
        recommendation = "MANUAL_REVIEW"
        # keep the documents still to collect (rules-1.3) next to the unmet checks
        to_collect = [r for r in reasons if r.startswith(("Required document missing",
                                                           "Validity of required document"))]
        reasons = ([f"Activation check not met: {c['label']} - {c['detail']}" for c in failed]
                   + to_collect)
    return {
        "rules_version": policy.RULES_VERSION, "assessed_on": today.isoformat(),
        "business_form": form, "recommendation": recommendation, "reasons": reasons,
        "channel": channel, "channel_rule": "WET_MARKET" if wet else None,
        "identity_confirmed": any(v == "MATCH" for v, _ in identity.values()),
        "requirements": requirements, "cross_document": checks, "proposals": proposals,
        "activation_checks": activation,
        "facts": {a: [asdict(f) for f in fs] for a, fs in facts.items() if fs},
        # Everything read from every file, as JSON: the fields and every other labelled item.
        "document_data": [{"file": d.file_name, "type": d.document_type,
                           "issues": [i for i in (d.issues or []) if isinstance(i, dict)
                                      and i.get("code") in ("READ_BY_AI_ONLY",
                                                            "NOT_A_BUSINESS_DOCUMENT")],
                           "validity": d.validity_status, "valid_until": d.valid_until,
                           "valid_until_source": valid_until_source(d),
                           "fields": {k: (v or {}).get("value") for k, v in d.fields.items()
                                      if (v or {}).get("value") not in (None, "")},
                           "other_fields": [{"label": o.get("label"), "value": o.get("value")}
                                            for o in d.other_fields],
                           # value, confidence and OCR check per field, for the review screen
                           "field_details": {k: {"value": (v or {}).get("value"),
                                                 "confidence": (v or {}).get("confidence"),
                                                 "grounding": (v or {}).get("grounding")}
                                             for k, v in d.fields.items()
                                             if (v or {}).get("value") not in (None, "")}}
                          for d in docs],
        "documents": [{"file": d.file_name, "type": d.document_type,
                       "validity": d.validity_status, "valid_until": d.valid_until,
                       "critical_issues": [i["code"] for i in d.issues
                                           if i.get("severity") == "CRITICAL"]} for d in docs],
    }


_EMAIL_RE = re.compile(r"^[A-Za-z0-9._%+'-]+@[A-Za-z0-9-]+(\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}$")


def email_format_ok(value) -> bool:
    """Format only (name@domain.tld): what the sales team entered is accepted as given."""
    return bool(_EMAIL_RE.match(str(value or "").strip()))


def _contact_mobile(c: dict) -> tuple[str | None, str | None]:
    """(raw value, '+63 9XX XXX XXXX' or None): the Mobile field; the Phone field when Mobile
    is empty or not a PH mobile number (e.g. a landline in Mobile, the cell in Phone)."""
    for raw in (c.get("mobile"), c.get("phone")):
        if policy.ph_mobile(raw):
            return raw, policy.ph_mobile(raw)
    return c.get("mobile") or c.get("phone"), None


def _proposal_for(proposals: list[dict], field: str) -> dict | None:
    return next((p for p in proposals if p["zoho_field"] == field), None)


def _field_check(key: str, label: str, field: str, current, best, matcher, proposals,
                 ) -> dict:
    """PASS when the Account holds the document value; AFTER_UPDATE when an update of this
    field is proposed (it counts only if it is applied automatically, see status_decision);
    FAIL otherwise."""
    p = _proposal_for(proposals, field)
    if best is None:
        return {"key": key, "label": label, "status": "FAIL", "field": field,
                "detail": "not found on the documents"}
    if current not in (None, "") and matcher(current, best.value) in (SAME, LIKELY_SAME):
        return {"key": key, "label": label, "status": "PASS", "field": field,
                "detail": f"matches {best.document_type}: {best.value}"}
    if p and p["action"] in ("FILL", "CORRECT"):
        return {"key": key, "label": label, "status": "AFTER_UPDATE", "field": field,
                "detail": f"{'empty' if current in (None, '') else current!s} - to be "
                          f"{'filled' if p['action'] == 'FILL' else 'corrected'} with "
                          f"{p['proposed_value']}"}
    return {"key": key, "label": label, "status": "FAIL", "field": field,
            "detail": ("empty in Zoho" if current in (None, "") else
                       f"Zoho has {current}, documents say {best.value}")}


def _filled_check(key: str, label: str, field: str, current, proposals) -> dict:
    """Wet Market: the field only needs a value (it is not compared with the documents)."""
    p = _proposal_for(proposals, field)
    if current not in (None, "", "-None-"):
        return {"key": key, "label": label, "status": "PASS", "field": field,
                "detail": f"filled: {current} (Wet Market: matching not required)"}
    if p and p["action"] == "FILL":
        return {"key": key, "label": label, "status": "AFTER_UPDATE", "field": field,
                "detail": f"empty - to be filled with {p['proposed_value']}"}
    return {"key": key, "label": label, "status": "FAIL", "field": field,
            "detail": "empty in Zoho (fill it in the Account)"}


def activation_checks(snap: dict, facts: dict, proposals: list[dict], form: str,
                      wet_market: bool = False) -> list[dict]:
    """rules-1.2: the Account data an Active (COD) customer must have, checked against the
    documents."""
    out = []
    terms = snap.get("Credit_Terms")
    out.append({"key": "payment_terms", "label": "Payment Terms is COD",
                "status": "PASS" if policy.is_cod(terms) else "FAIL", "field": "Credit_Terms",
                "detail": f"Payment Terms: {terms or 'empty'}"})

    contacts = snap.get("_contacts")
    label = "Accounting or primary contact (name, PH mobile; email optional)"
    if contacts is None:
        status, detail = "FAIL", "Contacts could not be read"
    else:
        eligible = [c for c in contacts if c.get("primary") or any(
            role in str(v).upper() for v in (c.get("roles") or {}).values()
            for role in policy.ACCOUNTING_ROLES)]
        # rules-1.8: a name and a PH mobile number are required; an email is optional
        complete = sorted([c for c in eligible if c.get("name") and _contact_mobile(c)[1]],
                          key=lambda c: email_format_ok(c.get("email")), reverse=True)
        if complete:
            c = complete[0]
            status = "PASS"
            email = str(c.get("email") or "").strip()
            reach = [_contact_mobile(c)[1]]
            if email_format_ok(email):
                reach.append(email)
            elif email:
                reach.append(f"email {email} not in a valid format (optional)")
            detail = (f"{c['name']}, {', '.join(reach)}"
                      + (" (primary contact)" if c.get("primary") else " (Accounting)"))
        elif eligible:
            named = [c for c in eligible if c.get("name")]
            c = named[0] if named else eligible[0]
            raw_mobile, _ = _contact_mobile(c)
            if not c.get("name"):
                need = "a name and a mobile number in Philippine format, e.g. 0917 123 4567"
            else:
                need = ("a mobile number in Philippine format, e.g. 0917 123 4567 "
                        f"(has {raw_mobile or 'none'}); an email alone is not enough")
            status, detail = "FAIL", f"{c.get('name') or 'The contact'} needs {need}"
        else:
            status, detail = "FAIL", ("no Contact with Contact of = Accounting or marked as the "
                                      "primary contact")
    out.append({"key": "accounting_contact", "label": label, "status": status, "field": None,
                "detail": detail})

    zoho_tin = snap.get("Tax_Identification_Number_TIN")
    if wet_market and not official(facts["tin"]):
        out.append({"key": "tin", "label": "TIN matches the BIR 2303", "status": "PASS",
                    "field": "Tax_Identification_Number_TIN",
                    "detail": (f"Zoho has {zoho_tin}; no TIN on the documents" if zoho_tin else
                               "no TIN (not required for Wet Market)")})
    else:
        out.append(_field_check("tin", "TIN matches the BIR 2303",
                                "Tax_Identification_Number_TIN", zoho_tin,
                                _best(official(facts["tin"])),
                                lambda a, b: match_tin(a, b) or DIFFERENT, proposals))
    if wet_market:
        city = snap.get("Billing_City") or (snap.get("Billing_City1") or {}).get("name") \
            if isinstance(snap.get("Billing_City1"), dict) else snap.get("Billing_City")
        out.append(_filled_check("invoice_name", "Invoice Company Name is filled",
                                 "Invoice_Company_Name", snap.get("Invoice_Company_Name"),
                                 proposals))
        street = snap.get("Billing_Street")
        out.append(_filled_check("billing_address", "Billing Address is filled", "Billing_Street",
                                 ", ".join(str(v) for v in (street, city) if v not in
                                           (None, "", "-None-")) if street else None, proposals))
        return out
    name_attr = "registered_name" if form in ("CORPORATION", "PARTNERSHIP") else "business_name"
    out.append(_field_check("invoice_name", "Invoice Company Name matches the documents",
                            "Invoice_Company_Name", snap.get("Invoice_Company_Name"),
                            _best(facts[name_attr]) or _best(facts["business_name"]),
                            lambda a, b: match_business(a, b) or DIFFERENT, proposals))
    city = snap.get("Billing_City") or (snap.get("Billing_City1") or {}).get("name") \
        if isinstance(snap.get("Billing_City1"), dict) else snap.get("Billing_City")
    address = ", ".join(str(v) for v in (snap.get("Billing_Street"), city,
                                         snap.get("Billing_Province") or snap.get("Billing_State"),
                                         snap.get("Billing_Code"))
                        if v not in (None, "", "-None-"))
    out.append(_field_check("billing_address", "Billing Address matches the BIR 2303",
                            "Billing_Street", address or None, _best(official(facts["address"])),
                            lambda a, b: match_address(a, b) or DIFFERENT, proposals))
    return out


def _recommend(checks, requirements, docs, wet_valid: list[str] | None = None
               ) -> tuple[str, list[str]]:
    reasons_review, reasons_inactive, to_collect, expired_alerts = [], [], [], []
    alert_only = policy.EXPIRED_REQUIRED_DOCUMENT == "ALERT"
    # with rules-1.4 an expired document still counts as present (its values can be checked)
    present = ("VALID", "NO_EXPIRY", "EXPIRED") if alert_only else ("VALID", "NO_EXPIRY")
    valid = [r["document_type"] for r in requirements if r["status"] in present]
    valid += [t for t in wet_valid or [] if t not in valid]       # rules-1.5 Wet Market
    any_one = policy.ACTIVATION_DOCUMENTS == "ANY_ONE" and bool(valid)
    for c in checks:
        if c["status"] == "CONFLICT" and c["severity"] == "CRITICAL":
            values = " vs ".join(f"{v['value']} ({v['type']})" for v in c["values"])
            reasons_review.append(f"Documents disagree on {c['attribute']}: {values}")
    for r in requirements:
        if r["status"] == "NOT_THIS_CUSTOMER":
            reasons_review.append(f"Required document of another business: {r['document_type']} "
                                  f"({r.get('identity_note') or 'does not match the Account'})")
        elif r["status"] == "MISSING":
            (to_collect if any_one else reasons_review).append(
                f"Required document missing: {r['document_type']}")
        elif r["status"] == "UNKNOWN" and r["document_type"] in EXPIRING_DOCUMENTS:
            (to_collect if any_one else reasons_review).append(
                f"Validity of required document could not be determined: "
                f"{r['document_type']} (check its expiry date)")
        elif r["status"] == "EXPIRED":
            msg = f"Required document expired: {r['document_type']} (until {r['valid_until']})"
            if alert_only:
                expired_alerts.append(msg)
            else:
                (reasons_inactive if policy.EXPIRED_REQUIRED_DOCUMENT == "INACTIVE"
                 else reasons_review).append(msg)
    for d in docs:
        for i in d.issues:
            if i.get("severity") == "CRITICAL" and i.get("code") != "EXPIRED":
                reasons_review.append(f"{d.file_name}: {i['code']} - {i['message']}")
    if reasons_review:
        return "MANUAL_REVIEW", reasons_review + reasons_inactive
    if reasons_inactive:
        return "INACTIVE", reasons_inactive
    if expired_alerts:
        return "ACTIVE", (expired_alerts
                          + ["Expired documents do not block activation (rules-1.4): collect "
                             "the renewal."] + to_collect)
    if to_collect:
        return "ACTIVE", ([f"Valid document: {v}" for v in valid]
                          + ["One valid document is enough (rules-1.3); still to collect:"]
                          + to_collect)
    return "ACTIVE", ["All required documents present and valid; documents agree."]
