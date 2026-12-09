"""Read-only check of the Viber ownership rule against Telerivet (run on staging with TELERIVET_API_KEY).

    python -m app.tools.check_viber --phone 639171234567

Shows whether AR_VIBER_GROUP_ID exists in the Viber project, whether the phone is a known contact, which groups it is in
and whether the backend would treat its Viber messages as accounting's. It only reads: nothing is sent or changed."""

import argparse
import sys
from typing import Any

from app.config import get_settings
from app.intake.telerivet import TelerivetReader


def diagnose(reader: TelerivetReader, *, phone: str, group_id: str) -> dict[str, Any]:
    out: dict[str, Any] = {
        "group_id": group_id, "group_exists": None, "contact_found": False, "group_ids": [],
        "in_ar_group": False, "error": "",
    }  # fmt: skip
    try:
        out["group_exists"] = reader.group_exists(group_id)
        out["group_ids"] = reader.contact_group_ids(phone=phone)
        # an empty list means unknown contact or a contact in no group; the second lookup separates nothing more
        out["contact_found"] = bool(out["group_ids"])
        out["in_ar_group"] = group_id in out["group_ids"]
    except Exception as exc:
        out["error"] = str(exc)
    return out


def render(r: dict[str, Any]) -> str:
    lines = []
    if r["error"]:
        lines.append(
            f"ERROR: the lookup failed ({r['error']}). This is not a 'no': fix the key or project first."
        )
    if r["group_exists"] is False:
        lines.append(
            f"PROBLEM: the group {r['group_id']} does not exist in the Viber project. Check AR_VIBER_GROUP_ID."
        )
    elif r["group_exists"]:
        lines.append(f"ok: the AR group {r['group_id']} exists")
    if not r["error"]:
        if not r["group_ids"]:
            lines.append(
                "contact: not found, or in no group -> its Viber messages are IGNORED by the backend"
            )
        else:
            lines.append(f"contact: in groups {', '.join(r['group_ids'])}")
            lines.append(
                "result: ACCOUNTING's conversation, the agent may answer"
                if r["in_ar_group"]
                else "result: NOT in the AR group (sales) -> ignored by the backend"
            )
    return "\n".join(lines)


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--phone", required=True, help="digits with country code, for example 639171234567")
    a = p.parse_args()
    s = get_settings()
    if not s.telerivet_api_key:
        print("TELERIVET_API_KEY is not set on this deployment.")
        return 1
    r = diagnose(
        TelerivetReader(s.telerivet_api_key, s.telerivet_viber_project_id),
        phone=a.phone,
        group_id=s.ar_viber_group_id,
    )
    print(render(r))
    return 1 if r["error"] or r["group_exists"] is False else 0


if __name__ == "__main__":
    sys.exit(main())
