"""Client folders in Zoho WorkDrive.

For every verified Account: <Client Documents> / <Account Name>+<Customer Number> /
  1. Orders Documents, 2. Company Documents, 3. Other Documents.
The files in the Account's Zoho Attachments are copied into "2. Company Documents" (a file whose
name is already there is skipped, so re-checks never duplicate). Never changes verification:
every problem becomes a job warning.
"""

import logging
import re

from app.zoho.workdrive import WorkDriveClient

log = logging.getLogger(__name__)

SUBFOLDERS = ("1. Orders Documents", "2. Company Documents", "3. Other Documents")
COMPANY_DOCUMENTS = SUBFOLDERS[1]


def folder_name(account_name: str | None, customer_number: str | None) -> str | None:
    """'GABRIEL FEDERICO+RGFC-03069'. None when the Account has no name or number."""
    name = re.sub(r'[\\/:*?"<>|]+', "-", str(account_name or "")).strip(" .")
    number = re.sub(r'[\\/:*?"<>|]+', "-", str(customer_number or "")).strip(" .")
    if not name or not number:
        return None
    return f"{name}+{number}"


def _find_or_create(wd: WorkDriveClient, parent_id: str, name: str) -> str:
    for c in wd.list_children(parent_id):
        if c["is_folder"] and (c["name"] or "").strip().lower() == name.lower():
            return c["id"]
    return wd.create_folder(parent_id, name)


def sync_client_folder(wd: WorkDriveClient, parent_folder_id: str, account_name: str | None,
                       customer_number: str | None, files: list[tuple[str, bytes]]) -> dict:
    """Create the folders (if missing) and copy the files. Returns a summary dict."""
    name = folder_name(account_name, customer_number)
    if name is None:
        return {"skipped": "no Account name or Customer Number"}
    client_id = _find_or_create(wd, parent_folder_id, name)
    subs = {s: _find_or_create(wd, client_id, s) for s in SUBFOLDERS}
    copied, existing = [], []
    if files:
        have = {(c["name"] or "").lower() for c in wd.list_children(subs[COMPANY_DOCUMENTS])}
        sent: dict[str, list[bytes]] = {}     # name -> contents copied in this run
        for file_name, data in files:
            if data in sent.get(file_name.lower(), []):
                continue                     # the very same file attached twice
            if file_name.lower() in have and file_name.lower() not in sent:
                existing.append(file_name)   # copied by an earlier check
                continue
            target = file_name
            if file_name.lower() in sent:    # same name, different content: keep both
                stem, dot, ext = file_name.rpartition(".")
                n = 2
                while True:
                    target = f"{stem} ({n}).{ext}" if dot else f"{file_name} ({n})"
                    if target.lower() not in have:
                        break
                    n += 1
            wd.upload_file(subs[COMPANY_DOCUMENTS], target, data)
            have.add(target.lower())
            sent.setdefault(file_name.lower(), []).append(data)
            copied.append(target)
    return {"folder": name, "folder_id": client_id, "copied": copied, "already_there": existing}
