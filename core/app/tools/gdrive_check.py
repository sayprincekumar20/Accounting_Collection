"""Checks that the Google Drive copy of the statements works: puts a tiny test file in the folder, then removes it.
Nothing goes to any client.

    python -m app.tools.gdrive_check
"""

import sys

from app.config import get_settings
from app.senders import gdrive


def main() -> int:
    s = get_settings()
    if not gdrive.configured(s):
        print(
            "Not set up: GDRIVE_CLIENT_ID, GDRIVE_CLIENT_SECRET (or the GMAIL_ ones), GDRIVE_REFRESH_TOKEN and GDRIVE_FOLDER_ID are all needed."
        )
        return 1
    try:
        fid = gdrive.upload(s, "rgf-drive-check.txt", b"test", mime="text/plain")
        gdrive.delete(s, fid)
    except Exception as exc:  # the reason is printed without any secret
        print(f"Drive check FAILED: {type(exc).__name__} {str(exc)[:160]}")
        return 1
    print("Drive check ok: a test file was added to the folder and removed again.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
