"""Reviews in the Accounts dashboard (ENGINE_REVIEWS=true): created after each verification,
decided through the review API, written back to the Zoho Account with the same safety rules
as the Zoho review module (app/review/apply.py: apply_rows)."""

import logging
from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db.models import (
    Document,
    DocumentStatus,
    FilePage,
    JobAssessment,
    Review,
    VerificationJob,
    utcnow,
)
from app.pipeline.read import PIPELINE_VERSION
from app.review.apply import apply_rows
from app.services.audit import record_event
from app.storage.base import Storage
from app.zoho.client import ZohoClient
from app.zoho.review_record import DEFAULT_NAMES, build_record, short_name

log = logging.getLogger(__name__)

OPEN = ("Pending Review", "In Review")
CLOSED = ("Applied", "Conflict", "Failed", "Rejected", "Waiting for Documents", "No Action")
DECISIONS = ("Pending", "Approve", "Edit", "Reject")


class ReviewError(ValueError):
    """A reviewer action that is not allowed (shown to the dashboard as HTTP 409/422)."""


def create_engine_review(db: Session, job: VerificationJob, storage: Storage,
                         max_images: int = 40) -> Review | None:
    row = db.get(JobAssessment, job.id)
    if row is None:
        return None
    existing = db.scalar(select(Review).where(Review.job_id == job.id))
    if existing:
        return existing
    f, sf = DEFAULT_NAMES["fields"], DEFAULT_NAMES["subform_fields"]
    rec = build_record(row.assessment, job.account_id, job_id=str(job.id),
                       requested_by=job.requested_by_email, request_reason=job.reason,
                       names=DEFAULT_NAMES)
    rows = [{"id": str(i), "zoho_field": r.get(sf["Zoho Field"]),
             "field_label": r.get(sf["Field Label"]), "current_value": r.get(sf["Current Value"]),
             "proposed_value": r.get(sf["Proposed Value"]), "action": r.get(sf["Action"]),
             "confidence": r.get(sf["Confidence"]), "ocr_check": r.get(sf["OCR Check"]),
             "evidence": r.get(sf["Evidence"]), "auto_applied": r.get(sf["Auto Applied"]),
             "decision": r.get(sf["Decision"]) or "Pending", "edited_value": None,
             "comment": None, "outcome": None, "outcome_detail": None}
            for i, r in enumerate(rec.get(f["Proposed Changes"]) or [], 1)]
    status = rec.get(f["Review Status"]) or "Pending Review"
    if job.source == "batch" and not needs_decision(row.assessment, rows):
        status = "No Action"        # batch check: nothing to decide; still browsable
    snap = job.account_snapshot or {}
    review = Review(
        number=(db.scalar(select(func.max(Review.number))) or 0) + 1, job_id=job.id,
        account_id=job.account_id, account_name=snap.get("Account_Name"),
        customer_number=snap.get("Inventory_Customer_Number") or job.customer_number,
        status="No Action" if status == "Applied" else status,
        recommendation=row.assessment["recommendation"],
        summary={"alerts": rec.get(f["Alerts"]),
                 "recommendation_reasons": rec.get(f["Recommendation Reasons"]),
                 "required_documents": rec.get(f["Required Documents"]),
                 "documents_found": rec.get(f["Documents Found"]),
                 "lowest_confidence": rec.get(f["Lowest Confidence"]),
                 "activation_checks": row.assessment.get("activation_checks") or [],
                 "rules_version": row.rules_version, "request_reason": job.reason},
        rows=rows, pages=[], requested_by=job.requested_by_email)
    if review.status in CLOSED:
        review.closed_at = utcnow()
    db.add(review)
    db.flush()
    review.pages = _copy_pages(db, job, storage, review, max_images)
    record_event(db, "ENGINE_REVIEW_CREATED", f"DV-{review.number}: {review.status}", job.id,
                 {"review_id": str(review.id), "pages": len(review.pages)})
    db.commit()
    return review


BATCH_PROBLEMS = {"DOCUMENT_NOT_THIS_CUSTOMER", "DOCUMENT_UNCONFIRMED", "UNREADABLE_DOCUMENT",
                  "READ_BY_AI_ONLY", "CONFLICT"}


def needs_decision(assessment: dict, rows: list[dict]) -> bool:
    """Batch check: a person must decide when a document is another business's, unreadable or
    unconfirmed, documents conflict, or field changes wait for approval. Missing or expired
    documents alone go through document requests."""
    from datetime import date

    from app.assessment.alerts import build_alerts
    if any(r["status"] in ("NOT_THIS_CUSTOMER", "UNKNOWN")
           for r in assessment.get("requirements") or []):
        return True
    alerts = build_alerts(assessment, date.today())
    if any(a.get("code") in BATCH_PROBLEMS or a.get("code", "").startswith("CONFLICT")
           for a in alerts):
        return True
    return any(r.get("action") in ("FILL", "CORRECT") and r.get("decision") == "Pending"
               for r in rows)


def _copy_pages(db, job, storage, review, max_images) -> list[dict]:
    """Copies of the cleaned page images, kept for the reviewer (the job's own copies are
    deleted after the job). Every file gets its first page before any file gets more, so a file
    is never left out because earlier files used up the limit."""
    docs = db.scalars(select(Document).where(Document.job_id == job.id,
                                             Document.status == DocumentStatus.STORED)
                      .order_by(Document.file_name)).all()
    per_doc = [(doc, db.scalars(select(FilePage).where(
        FilePage.sha256 == doc.sha256, FilePage.pipeline_version == PIPELINE_VERSION)
        .order_by(FilePage.page_number)).all()) for doc in docs]
    chosen: list[tuple] = []
    for round_ in range(max((len(p) for _, p in per_doc), default=0)):
        for doc, pages in per_doc:
            if round_ < len(pages) and pages[round_].image_key and len(chosen) < max_images:
                chosen.append((doc, pages[round_]))
    chosen.sort(key=lambda dp: (dp[0].file_name or "", dp[1].page_number))
    out = []
    for doc, page in chosen:
        key = f"reviews/{review.id}/{len(out) + 1:02d}.jpg"
        try:
            storage.put(key, storage.get(page.image_key), "image/jpeg")
        except Exception as exc:  # noqa: BLE001 - a missing image must not stop the review
            log.warning("Review page image not copied: %s", exc)
            continue
        out.append({"n": len(out) + 1, "file": short_name(doc.file_name),
                    "page": page.page_number, "key": key})
    return out


def create_problem_review(db: Session, job: VerificationJob, status: str,
                          reason: str) -> Review:
    """A job that stopped before a result (no downloadable documents, Zoho or reading error)
    still appears in the dashboard, closed, with the reason - never a silent end."""
    existing = db.scalar(select(Review).where(Review.job_id == job.id))
    if existing:
        return existing
    snap = job.account_snapshot or {}
    files = [f"{d.file_name or d.zoho_file_ref}: {d.status.lower().replace('_', ' ')}"
             + (f" - {d.status_detail}" if d.status_detail else "") for d in job.documents]
    review = Review(
        number=(db.scalar(select(func.max(Review.number))) or 0) + 1, job_id=job.id,
        account_id=job.account_id, account_name=snap.get("Account_Name"),
        customer_number=snap.get("Inventory_Customer_Number") or job.customer_number,
        status=status, recommendation="MANUAL_REVIEW",
        summary={"alerts": f"1. URGENT: {reason}",
                 "recommendation_reasons": f"NOT VERIFIED because:\n- {reason}",
                 "required_documents": "\n".join(files) or "No files were found on the Account.",
                 "documents_found": job.documents_found or 0, "lowest_confidence": None,
                 "activation_checks": [], "rules_version": None,
                 "request_reason": job.reason},
        rows=[], pages=[], requested_by=job.requested_by_email, closed_at=utcnow(),
        reviewer="System (no readable documents)" if status == "Waiting for Documents"
        else "System (check failed)", reviewer_notes=reason)
    db.add(review)
    db.flush()
    record_event(db, "ENGINE_REVIEW_CREATED", f"DV-{review.number}: {status} - {reason}",
                 job.id, {"review_id": str(review.id), "problem": True})
    db.commit()
    return review


# ---------------------------------------------------------------- reviewer actions
def _require_open(review: Review) -> None:
    if review.status not in OPEN:
        raise ReviewError(f"Review DV-{review.number} is {review.status}; it can no longer change")


def start_review(review: Review, reviewer: str) -> None:
    _require_open(review)
    review.status, review.reviewer = "In Review", reviewer


def set_row(review: Review, row_id: str, decision: str, value: str | None = None,
            comment: str | None = None, reviewer: str | None = None) -> dict:
    _require_open(review)
    if decision not in DECISIONS:
        raise ReviewError(f"Decision must be one of {', '.join(DECISIONS)}")
    rows = [dict(r) for r in review.rows]
    row = next((r for r in rows if r["id"] == str(row_id)), None)
    if row is None:
        raise ReviewError(f"Row {row_id} not found")
    if decision == "Edit" and not (value or "").strip():
        raise ReviewError("Edit needs the corrected value")
    row.update(decision=decision, edited_value=(value or "").strip() or None if decision == "Edit"
               else None, comment=comment if comment is not None else row.get("comment"))
    review.rows = rows                      # reassign: JSON column change tracking
    if review.status == "Pending Review":
        review.status = "In Review"
    if reviewer and not review.reviewer:
        review.reviewer = reviewer
    return row


def approve(db: Session, review: Review, client: ZohoClient, reviewer: str, *,
            values_compared: bool, activate_account: bool = False, notes: str | None = None,
            triggers: list[str] | None = None, activator=None) -> dict:
    _require_open(review)
    if not values_compared:
        raise ReviewError("Confirm that every approved value was compared with the document")
    rows = review.rows
    result = apply_rows(
        client, review.account_id,
        [{"id": r["id"], "zoho_field": r["zoho_field"], "decision": r["decision"],
          "value": r["edited_value"] if r["decision"] == "Edit" else r["proposed_value"],
          "current_value": r["current_value"]} for r in rows],
        dry_run=False, triggers=triggers, activate=activate_account,
        review_id=f"DV-{review.number}", activator=activator)
    if result.status is None:                          # e.g. the Account could not be read
        raise ReviewError(result.error or "Nothing was written")
    outcome = {r.row_id: r for r in result.rows}
    review.rows = [{**r, "outcome": outcome[r["id"]].outcome,
                    "outcome_detail": outcome[r["id"]].detail} for r in rows]
    review.status, review.reviewer = result.status, reviewer
    review.values_compared, review.activate_account = True, activate_account
    review.activated = result.activated
    review.reviewer_notes = "\n".join(filter(None, [notes, "Write-back:", *result.notes]))
    review.closed_at = utcnow()
    record_event(db, "ENGINE_REVIEW_APPROVED", f"DV-{review.number}: {result.status}",
                 review.job_id, {"reviewer": reviewer, "activated": result.activated,
                                 "rows": {r.zoho_field: r.outcome for r in result.rows}})
    return {"status": result.status, "activated": result.activated, "error": result.error,
            "notes": list(result.notes or []),
            "rows": [{"id": r.row_id, "field": r.zoho_field, "outcome": r.outcome,
                      "detail": r.detail} for r in result.rows]}


def close_without_writing(db: Session, review: Review, reviewer: str, status: str,
                          notes: str) -> None:
    _require_open(review)
    if not (notes or "").strip():
        raise ReviewError("A note is required (what is wrong / which documents are needed)")
    review.status, review.reviewer = status, reviewer
    review.reviewer_notes, review.closed_at = notes.strip(), utcnow()
    record_event(db, "ENGINE_REVIEW_" + status.upper().replace(" ", "_"),
                 f"DV-{review.number}: {notes.strip()[:200]}", review.job_id,
                 {"reviewer": reviewer})


def purge_old_review_images(db: Session, storage: Storage, days: int) -> int:
    """Delete page-image copies of reviews closed more than `days` ago."""
    cutoff = utcnow() - timedelta(days=days)
    purged = 0
    for review in db.scalars(select(Review).where(Review.closed_at.is_not(None),
                                                  Review.closed_at < cutoff,
                                                  Review.images_purged.is_(False))):
        for p in review.pages:
            try:
                storage.delete(p["key"])
            except Exception:  # noqa: BLE001
                pass
        review.images_purged = True
        purged += 1
    db.commit()
    return purged


# ---------------------------------------------------------------- what the dashboard gets
def summary_view(r: Review) -> dict:
    checks = r.summary.get("activation_checks") or []
    return {"id": str(r.id), "number": f"DV-{r.number}", "account_id": r.account_id,
            "account_name": r.account_name, "customer_number": r.customer_number,
            "status": r.status, "recommendation": r.recommendation,
            "checks_met": f"{sum(c['status'] == 'PASS' for c in checks)}/{len(checks)}"
            if checks else None,
            "batch_id": str(r.batch_id) if r.batch_id else None,
            "rows_to_decide": sum(1 for x in r.rows if x["decision"] == "Pending"
                                  and x["action"] in ("FILL", "CORRECT", "REVIEW_CONFLICT",
                                                      "HOLD", "DIFFERS", "NO_PICKLIST_VALUE")),
            "requested_by": r.requested_by, "reviewer": r.reviewer,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "closed_at": r.closed_at.isoformat() if r.closed_at else None}


def _writable(row: dict) -> tuple[bool, str | None]:
    """Whether approving this row can write it, and why not (shown in the approve dialog)."""
    from app.review.apply import WRITABLE_FIELDS
    if row.get("action") == "ATTACH":
        return False, "File attachments are not written to Zoho (attach the file by hand)"
    if row.get("zoho_field") not in WRITABLE_FIELDS:
        return False, "This field is never changed by the verification"
    value = row.get("edited_value") if row.get("decision") == "Edit" else row.get("proposed_value")
    if value in (None, ""):
        return False, "No value from the documents"
    return True, None


_FIELD_NAMES = {"tin": "TIN", "sec_registration_no": "SEC registration no.",
                "dti_bn_no": "DTI business name no.", "bir_rdo": "BIR RDO"}


def _field_name(key: str) -> str:
    return _FIELD_NAMES.get(key, key.replace("_", " ").strip().capitalize())


def extracted_view(assessment: dict | None) -> list[dict]:
    """Every value read from each document (latest verification), for the review screen."""
    from app.assessment.alerts import label
    out = []
    for d in (assessment or {}).get("document_data") or []:
        details = d.get("field_details") or {k: {"value": v} for k, v in
                                               (d.get("fields") or {}).items()}
        out.append({
            "file": d.get("file"), "document_type": d.get("type"),
            "document": label(d.get("type")) if d.get("type") else "Document",
            "validity": d.get("validity"), "valid_until": d.get("valid_until"),
            "fields": [{"name": _field_name(k), "value": str(v.get("value")),
                        "confidence": v.get("confidence"), "check": v.get("grounding")}
                       for k, v in details.items()],
            "other_fields": [o for o in d.get("other_fields") or [] if o.get("value")],
        })
    return out


def _seen_values(assessment: dict | None) -> dict[str, list[dict]]:
    """Per Zoho field, the distinct values seen on the documents with the file they came from
    (display only: shown where the row has no value to write, e.g. Account Name that is never
    changed, or a TIN the documents disagree on)."""
    out: dict[str, list[dict]] = {}
    for p in (assessment or {}).get("proposals") or []:
        seen = out.setdefault(p["zoho_field"], [])
        for src in p.get("sources") or []:
            value = str(src.get("value") or "").strip()
            if value and not any(x["value"] == value and x["file"] == src.get("document")
                                 for x in seen):
                seen.append({"value": value, "file": src.get("document")})
    return out


def detail_view(r: Review, assessment: dict | None = None) -> dict:
    seen = _seen_values(assessment)
    rows = [{**row, "writable": _writable(row)[0], "not_writable_reason": _writable(row)[1],
             "seen_values": [] if row.get("proposed_value") else seen.get(row["zoho_field"], [])}
            for row in r.rows]
    return {**summary_view(r), "job_id": str(r.job_id), "summary": r.summary, "rows": rows,
            "pages": [{k: v for k, v in p.items() if k != "key"}
                      for p in ([] if r.images_purged else r.pages)],
            "reviewer_notes": r.reviewer_notes, "values_compared": r.values_compared,
            "activate_account": r.activate_account, "activated": r.activated,
            "extracted": extracted_view(assessment),
            "channel": (assessment or {}).get("channel"),
            "channel_rule": (assessment or {}).get("channel_rule")}
