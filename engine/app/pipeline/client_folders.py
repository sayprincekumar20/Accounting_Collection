"""Client folders in Zoho WorkDrive.

For every verified Account: <Client Documents> / <Account Name> (<Customer Number>) /
  1. Order Documents, 2. Company Documents, 3. Other Documents.
An existing client folder is reused: found by its exact name, or by the customer number at the
end of its name ("... (RGFC-00545)", or the older "...+RGFC-00545", which is renamed). Missing
subfolders are created; existing ones are reused.
The files in the Account's Zoho Attachments are copied into "2. Company Documents", named by
the detected document type: "BIR 2303 (RGFC-00545).pdf" (a file of unknown type keeps its own name
plus the customer number). Content copied before is skipped, so re-checks never duplicate.
Never changes verification:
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


# short names for the copies in "2. Company Documents": "<name> (<customer number>).<ext>"
DRIVE_NAMES = {
    "BIR_2303": "BIR 2303",
    "DTI_BN_CERT": "DTI Certificate",
    "SEC_CERT": "SEC Certificate",
    "MAYORS_PERMIT": "Mayors Permit",
    "GIS": "GIS",
    "BARANGAY_CLEARANCE": "Barangay Clearance",
    "GOVERNMENT_ID": "Government ID",
    "FOOD_SAFETY_PERMIT": "Food Safety Permit",
}
_BAD = r'[\\/:*?"<>|]+'


def drive_file_name(document_type: str | None, original: str | None,
                    customer_number: str | None) -> str:
    """'BIR 2303 (RGFC-00545).pdf'. A file of no known type keeps its own name:
    'IMG_0012 (RGFC-00545).jpg'."""
    original = original or "file"
    stem, dot, ext = original.rpartition(".")
    if not dot or len(ext) > 5 or " " in ext:
        stem, ext = original, ""
    base = DRIVE_NAMES.get(document_type or "") or stem
    number = re.sub(_BAD, "-", str(customer_number or "")).strip(" .")
    name = re.sub(_BAD, "-", f"{base} ({number})" if number else base).strip(" .")
    return f"{name}.{ext.lower()}" if ext else name


def _numbered(name: str, n: int) -> str:
    stem, dot, ext = name.rpartition(".")
    return f"{stem} ({n}).{ext}" if dot and " " not in ext else f"{name} ({n})"


def sync_client_folder(wd: WorkDriveClient, parent_folder_id: str, account_name: str | None,
                       customer_number: str | None, files: list[tuple[str, bytes, str]],
                       copied_before: set[tuple[str, str]] | frozenset = frozenset()) -> dict:
    """Create the folders (if missing) and copy the files into 2. Company Documents.

    files: (name to use in WorkDrive, content, sha256). copied_before: (name, sha256) of copies
    made by earlier checks of this Account. A file is skipped when the same content was copied
    before and that copy is still in the folder; otherwise it is uploaded, numbered
    'BIR 2303 (RGFC-00545) (2).pdf' when the name is taken (e.g. a renewed document)."""
    name = folder_name(account_name, customer_number)
    if name is None:
        return {"skipped": "no Account name or Customer Number"}
    number = re.sub(_BAD, "-", str(customer_number)).strip(" .")
    client_id, created = _client_folder(wd, parent_folder_id, name, number)
    subs = {s: _find_or_create(wd, client_id, s) for s in SUBFOLDERS}
    copied, existing, records = [], [], []
    if files:
        have = {(c["name"] or "").lower() for c in wd.list_children(subs[COMPANY_DOCUMENTS])}
        before = {(n.lower(), sha) for n, sha in copied_before}
        done: set[str] = set()
        for target, data, sha in files:
            if sha in done:
                continue                         # the very same file attached twice
            done.add(sha)
            kept = [n for n, s in before if s == sha and n in have]
            if kept:
                existing.append(kept[0])         # copied by an earlier check, still there
                continue
            final, n = target, 2
            while final.lower() in have:
                final, n = _numbered(target, n), n + 1
            wd.upload_file(subs[COMPANY_DOCUMENTS], final, data)
            have.add(final.lower())
            copied.append(final)
            records.append([final, sha])
    return {"folder": name, "folder_id": client_id, "created": created, "copied": copied,
            "already_there": existing, "files": records}
