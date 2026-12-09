"""Shows which CRM user groups people belong to (read-only). Run inside the api container:

python -m app.tools.user_groups ivan espinosa
python -m app.tools.user_groups            (everybody)
"""

import json
import sys

from app.api import zoho as zoho_api
from app.config import get_settings
from app.domain.sales_team import name_key


def main(argv: list[str] | None = None) -> int:
    words = [name_key(w) for w in (sys.argv[1:] if argv is None else argv)]
    zoho = zoho_api.zoho_factory(get_settings())
    out = []
    for u in zoho.users():
        name = str(u.get("full_name") or u.get("name") or "")
        if words and not all(w in name_key(name) for w in words):
            continue
        out.append({"user": name, "role": (u.get("role") or {}).get("name"), "groups": zoho.user_group_names(str(u.get("id")))})  # fmt: skip
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
