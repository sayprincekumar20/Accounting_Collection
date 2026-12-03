"""Client folders in Zoho WorkDrive.

For every verified Account: <Client Documents> / <Account Name> (<Customer Number>) /
  1. Order Documents, 2. Company Documents, 3. Other Documents.
An existing client folder is reused: found by its exact name, or by the customer number at the
end of its name ("... (RGFC-00545)", or the older "...+RGFC-00545", which is renamed). Missing
subfolders are created; existing ones are reused.
The files in the Account's Zoho Attachments are copied into "2. Company Documents" (a file whose
name is already there is skipped, so re-checks never duplicate). Never changes verification:
every problem becomes a job warning.
"""

import logging
import re

from app.zoho.workdrive import WorkDriveClient

log = logging.getLogger(__name__)

SUBFOLDERS = ("1. Order Documents", "2. Company Documents", "3. Other Documents")
# earlier names of a subfolder: such a folder is renamed to the current name, not duplicated
OLD_NAMES = {"1. Order Documents": ("1. Orders Documents",)}
COMPANY_DOCUMENTS = SUBFOLDERS[1]


def folder_name(account_name: str | None, customer_number: str | None) -> str | None:
    """'ZOHO FORM TEST ACCOUNT (RGFC-00545)'. None when the Account has no name or number."""
    name = re.sub(r'[\\/:*?"<>|]+', "-", str(account_name or "")).strip(" .")
    number = re.sub(r'[\\/:*?"<>|]+', "-", str(customer_number or "")).strip(" .")
    if not name or not number:
        return None
    return f"{name} ({number})"


def _key(name: str | None) -> str:
    """Compare names ignoring case and spaces ('2.Company Documents' = '2. Company Documents')."""
    return re.sub(r"\s+", "", (name or "")).lower()


def _find_or_create(wd: WorkDriveClient, parent_id: str, name: str) -> str:
    folders = [c for c in wd.list_children(parent_id) if c["is_folder"]]
    for c in folders:
        if _key(c["name"]) == _key(name):
            return c["id"]
    old = {_key(n) for n in OLD_NAMES.get(name, ())}
    for c in folders:
        if _key(c["name"]) in old:
            try:
                wd.rename(c["id"], name)
            except Exception:  # noqa: BLE001 - the old name still works
                log.warning("WorkDrive rename failed", extra={"folder": c["name"]})
            return c["id"]
    return wd.create_folder(parent_id, name)


def _client_folder(wd: WorkDriveClient, parent_id: str, name: str, number: str) -> tuple[str, bool]:
    """(folder id, created). Reuses the folder with this name, else one whose name ends with
    the customer number; an old 'NAME+NUMBER' folder is renamed to the new style."""
    folders = [c for c in wd.list_children(parent_id) if c["is_folder"]]
    for c in folders:
        if _key(c["name"]) == _key(name):
            return c["id"], False
    num = _key(number)
    for c in folders:
        k = _key(c["name"])
        if k.endswith(f"({num})"):
            return c["id"], False
        if k.endswith(f"+{num}"):
            try:
                wd.rename(c["id"], name)
            except Exception:  # noqa: BLE001 - the old name still works
                log.warning("WorkDrive rename failed", extra={"folder": c["name"]})
            return c["id"], False
    return wd.create_folder(parent_id, name), True


def sync_client_folder(wd: WorkDriveClient, parent_folder_id: str, account_name: str | None,
                       customer_number: str | None, files: list[tuple[str, bytes]]) -> dict:
    """Create the folders (if missing) and copy the files. Returns a summary dict."""
    name = folder_name(account_name, customer_number)
    if name is None:
        return {"skipped": "no Account name or Customer Number"}
    number = re.sub(r'[\\/:*?"<>|]+', "-", str(customer_number)).strip(" .")
    client_id, created = _client_folder(wd, parent_folder_id, name, number)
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
    return {"folder": name, "folder_id": client_id, "created": created, "copied": copied,
            "already_there": existing}
