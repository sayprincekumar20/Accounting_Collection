"""Copy a verification's files to the client's WorkDrive folder (see client_folders).

Readable files are copied after reading, named by the detected document type
("BIR 2303 (RGFC-00545).pdf"); files the engine cannot read are copied by collect under their
own name. Never fails the job: every problem becomes a job warning."""

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import Settings
from app.db.models import (
    AuditEvent,
    Document,
    DocumentExtraction,
    FileReading,
    StoredFile,
    VerificationJob,
)
from app.services.audit import record_event
from app.storage.base import Storage

log = logging.getLogger(__name__)


def _warn(job: VerificationJob, code: str, message: str) -> None:
    job.warnings = [*(job.warnings or []), {"code": code, "message": message}]


def wanted(settings: Settings, job: VerificationJob) -> bool:
    return settings.workdrive_enabled and (job.source != "batch" or settings.workdrive_in_batches)


def copied_before(db: Session, account_id: str) -> set[tuple[str, str]]:
    """(name, sha256) of every copy earlier checks of this Account made."""
    rows = db.scalars(select(AuditEvent.payload).join(VerificationJob,
                                                      AuditEvent.job_id == VerificationJob.id)
                      .where(AuditEvent.event_type == "WORKDRIVE_SYNCED",
                             VerificationJob.account_id == account_id))
    out = set()
    for payload in rows:
        for item in (payload or {}).get("files") or []:
            if isinstance(item, list | tuple) and len(item) == 2:
                out.add((str(item[0]), str(item[1])))
    return out


def sync_to_workdrive(db: Session, job: VerificationJob, settings: Settings,
                      account: dict[str, Any], files: list[tuple[str, bytes, str]]) -> None:
    try:
        from app.pipeline.client_folders import sync_client_folder
        from app.zoho.factory import get_workdrive_client
        if not settings.workdrive_parent_folder_id:
            _warn(job, "WORKDRIVE_NOT_CONFIGURED", "WORKDRIVE_PARENT_FOLDER_ID is empty.")
            return
        wd = get_workdrive_client()
        if hasattr(wd, "reset_stats"):
            wd.reset_stats()
        result = sync_client_folder(
            wd, settings.workdrive_parent_folder_id,
            account.get("Account_Name"),
            account.get("Inventory_Customer_Number") or job.customer_number,
            files, copied_before(db, job.account_id))
        result["api"] = dict(getattr(wd, "stats", {}) or {})
        if result.get("skipped"):
            _warn(job, "WORKDRIVE_SKIPPED", f"WorkDrive folder not made: {result['skipped']}")
        record_event(db, "WORKDRIVE_SYNCED", result.get("folder") or "", job.id, result)
        log.info("WorkDrive synced: %s, %d copied, %d already there, api %s",
                 result.get("folder") or result.get("skipped"), len(result.get("copied") or []),
                 len(result.get("already_there") or []), result["api"],
                 extra={"job_id": str(job.id), "account_id": job.account_id,
                        "event": "WORKDRIVE_SYNCED"})
    except Exception as exc:  # noqa: BLE001 - WorkDrive problems never stop a verification
        stats = dict(getattr(locals().get("wd"), "stats", {}) or {})
        record_event(db, "WORKDRIVE_FAILED", str(exc)[:300], job.id, {"api": stats})
        log.exception("WorkDrive sync failed (api %s)", stats,
                      extra={"job_id": str(job.id), "account_id": job.account_id,
                             "event": "WORKDRIVE_FAILED"})
        _warn(job, "WORKDRIVE_FAILED", f"WorkDrive folder/copy failed: {exc}"[:300])


def _detected_type(db: Session, sha: str, extraction_version: str | None) -> str | None:
    if extraction_version:
        row = db.get(DocumentExtraction, (sha, extraction_version))
        if row is not None and row.document_type:
            return row.document_type
    return db.scalar(select(FileReading.document_type).where(FileReading.sha256 == sha)
                     .order_by(FileReading.created_at.desc()).limit(1))


def sync_read_documents(db: Session, job: VerificationJob, settings: Settings, storage: Storage,
                        extraction_version: str | None) -> None:
    """After reading: copy the job's readable files, named by detected document type."""
    if not wanted(settings, job):
        return
    from app.pipeline.client_folders import drive_file_name
    snap = job.account_snapshot or {}
    number = snap.get("Inventory_Customer_Number") or job.customer_number
    files, seen = [], set()
    docs = db.scalars(select(Document).where(Document.job_id == job.id,
                                             Document.sha256.is_not(None))
                      .order_by(Document.created_at))
    for d in docs:
        if d.source not in settings.workdrive_sources or d.sha256 in seen:
            continue
        seen.add(d.sha256)
        stored = db.get(StoredFile, d.sha256)
        if stored is None:
            continue
        try:
            data = storage.get(stored.storage_key)
        except Exception:  # noqa: BLE001
            _warn(job, "WORKDRIVE_FAILED", f"Stored copy of {d.file_name} is missing")
            continue
        name = d.file_name or f"file.{stored.extension}"
        if "." not in name:
            name = f"{name}.{stored.extension}"
        dtype = _detected_type(db, d.sha256, extraction_version)
        files.append((drive_file_name(dtype, name, number), data, d.sha256))
    sync_to_workdrive(db, job, settings, snap, files)
