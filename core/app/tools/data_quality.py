"""What to clean in Zoho (read-only). Prints the counts and the first examples of each finding.

python -m app.tools.data_quality            # summary
python -m app.tools.data_quality --all      # every finding (long)
"""

import argparse
import json
import os
import sys
from urllib.parse import quote

import httpx


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--all", action="store_true", help="print every finding, not just the first 8 of each")
    args = ap.parse_args(argv)
    base = os.environ.get("CORE_LOCAL_URL", "http://127.0.0.1:8000")
    headers = {"X-API-Key": os.environ.get("SERVICE_API_KEY", ""), "X-Acting-User": quote("data quality")}
    res = httpx.get(f"{base}/v1/data-quality", headers=headers, timeout=300)
    if not res.is_success:
        print(res.status_code, res.text)
        return 1
    data = res.json()
    out = {"counts": data["counts"]}
    for key, value in data.items():
        if key != "counts":
            out[key] = value if args.all else value[:8]
    print(json.dumps(out, indent=1, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
