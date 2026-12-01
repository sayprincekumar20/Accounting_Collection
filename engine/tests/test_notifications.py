"""Cliq messages + Google Sheet rows: verification, approved review, expiry reminders."""

import json
from datetime import date, datetime, timedelta

import httpx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.db.models import FieldUpdate, JobAssessment, JobStatus, VerificationJob
from app.notify.cliq import CliqClient
from app.notify.events import check_expiry, notify_applied_reviews, notify_verification
from app.notify.notifier import MANILA, Notifier
from app.notify.sheets import SheetsClient

ACC = "5906238000035917292"
TODAY = date(2026, 11, 2)


class Recorder:
    def __init__(self):
        self.messages, self.rows, self.emails = [], [], []

    def send(self, to, cc, subject, text, html=None):
        self.emails.append({"to": to, "cc": cc, "subject": subject, "text": text, "html": html})
        return True

    def post(self, text):
        self.messages.append(text)
        return True

    def ensure_tabs(self, tabs):
        pass

    def append(self, tab, rows):
        self.rows += [(tab, r) for r in rows]
        return True


def notifier():
    rec = Recorder()
    return Notifier(rec, rec, rec), rec


def _job(db, until="2026-12-31", status="VALID", created=None):
    job = VerificationJob(account_id=ACC, status=JobStatus.ASSESSED, reason="for activation",
                          requested_by_email="rep@example.com",
                          account_snapshot={"Account_Name": "EXAMPLE CAFE INC.",
                                            "Inventory_Customer_Number": "RGFC-00001",
                                            "Owner": {"name": "Owner Rep",
                                                      "email": "owner@example.com"}})
    db.add(job)
    db.flush()
    a = {"recommendation": "ACTIVE", "documents": [{}, {}],
         "requirements": [{"document_type": "BIR_2303", "status": "NO_EXPIRY", "file": "2303.pdf",
                           "valid_until": None},
                          {"document_type": "MAYORS_PERMIT", "status": status,
                           "file": "permit.jpg", "valid_until": until}],
         "activation_checks": [{"key": "payment_terms", "label": "COD", "status": "PASS"},
                               {"key": "tin", "label": "TIN", "status": "PASS"}]}
    db.add(JobAssessment(job_id=job.id, rules_version="rules-1.2", recommendation="ACTIVE",
                         assessment=a, zoho_review_id=None,
                         **({"created_at": created} if created else {})))
    db.commit()
    return job


def test_verification_message_and_rows_once(db):
    job = _job(db)
    db.add(FieldUpdate(job_id=job.id, account_id=ACC, zoho_field="Tax_Identification_Number_TIN",
                       action="FILL", old_value=None, new_value="600-111-222-00000",
                       confidence=0.98, grounding="EXACT", sources=[], mode="on",
                       status="APPLIED"))
    db.add(FieldUpdate(job_id=job.id, account_id=ACC, zoho_field="Customer_Status",
                       action="ACTIVATE", old_value=None, new_value="Active", confidence=None,
                       grounding=None, sources=[], mode="on", status="APPLIED"))
    db.commit()
    n, rec = notifier()
    notify_verification(db, job, n)
    notify_verification(db, job, n)                       # second call: nothing new
    assert len(rec.messages) == 1
    text = rec.messages[0]
    assert text.startswith("✅ Verification done: EXAMPLE CAFE INC. (RGFC-00001)")
    assert "Requested by rep@example.com · ACTIVE · activation checks 2/2" in text
    assert "Updated automatically: TIN" in text and "Customer Status → Active" in text
    tabs = [t for t, _ in rec.rows]
    assert tabs == ["Verifications", "Field Updates", "Activations"]


class FakeZoho:
    def __init__(self, reviews=None, attachments=None):
        self.reviews = reviews or {}
        self.attachments = attachments or []

    def search_records(self, module, criteria):
        status = criteria.split(":equals:")[1].rstrip(")")
        return [{"id": rid, "Modified_Time": r["Modified_Time"]}
                for rid, r in self.reviews.items() if r["Review_Status"] == status]

    def get_record(self, module, rid):
        if module == "Accounts":
            return {"Inventory_Customer_Number": "RGFC-00001"}
        return self.reviews[rid]

    def list_attachments(self, module, rid):
        return self.attachments

    def list_notes(self, module, rid):
        return []


def _review(status="Applied", modified=None, activate=True):
    modified = modified or datetime.now(MANILA).isoformat()
    return {"Name": "DV12", "Review_Status": status, "Modified_Time": modified,
            "Account": {"id": ACC, "name": "EXAMPLE CAFE INC."},
            "Reviewer": {"name": "Prince Kumar"},
            "Reviewer_Notes": " | Write-back | Owner_Name: written"
                              + (" | Customer Status set to Active (reviewer decision)"
                                 if activate else ""),
            "Proposed_Changes": [
                {"Field_Label": "Owner Name", "Zoho_Field": "Owner_Name", "Decision": "Approve",
                 "Auto_Applied": "Applied", "Current_Value": "", "Proposed_Value": "ANA REYES",
                 "Confidence": 0.98},
                {"Field_Label": "TIN", "Zoho_Field": "Tax_Identification_Number_TIN",
                 "Decision": "Edit", "Auto_Applied": "Skipped", "Current_Value": "1",
                 "Proposed_Value": "2"},
                {"Field_Label": "Account Name", "Zoho_Field": "Account_Name",
                 "Decision": "Reject", "Auto_Applied": "No"}]}


def test_approved_review_announced_once_old_ones_silent(db):
    old = (datetime.now(MANILA) - timedelta(days=10)).isoformat()
    zoho = FakeZoho({"1": _review(), "2": _review(modified=old)})
    n, rec = notifier()
    assert notify_applied_reviews(db, zoho, n) == 1
    assert notify_applied_reviews(db, zoho, n) == 0
    assert len(rec.messages) == 1
    msg = rec.messages[0]
    assert msg.startswith("👍 DV12 approved by Prince Kumar for EXAMPLE CAFE INC.: 1 field(s) "
                          "updated (Owner Name); 1 not written")
    assert "Customer Status → Active (reviewer decision)" in msg
    fu = [r for t, r in rec.rows if t == "Field Updates"]
    assert [r[4] for r in fu] == ["Owner Name", "TIN"] and fu[1][-1] == "Conflict"
    assert [t for t, _ in rec.rows].count("Activations") == 1


class S:
    expiry_alert_days = "30,7,0"


def test_expiry_levels_sent_once(db):
    _job(db, until=(TODAY + timedelta(days=25)).isoformat())
    n, rec = notifier()
    assert check_expiry(db, FakeZoho(), n, S, lambda _: None, TODAY)["alerts"] == 1
    assert check_expiry(db, FakeZoho(), n, S, lambda _: None, TODAY)["alerts"] == 0
    assert rec.messages == []                                  # email only (no Cliq)
    mail = rec.emails[0]
    assert mail["to"] == ["owner@example.com"] and mail["cc"] == ["rep@example.com"]
    assert mail["subject"] == "Mayor's permit expiring: EXAMPLE CAFE INC."
    assert "(in 25 days)" in mail["text"]
    # 6 days left: the 7-day level is a new reminder
    assert check_expiry(db, FakeZoho(), n, S, lambda _: None,
                        TODAY + timedelta(days=19))["alerts"] == 1
    assert len(rec.emails) == 2


def test_expiry_in_cliq_only_when_switched_on(db):
    class WithCliq(S):
        expiry_cliq = True
    _job(db, until=(TODAY + timedelta(days=25)).isoformat())
    n, rec = notifier()
    check_expiry(db, FakeZoho(), n, WithCliq, lambda _: None, TODAY)
    assert "Mayor's permit of EXAMPLE CAFE INC. (RGFC-00001) expires on" in rec.messages[0]


def test_new_attachment_triggers_recheck_instead_of_alert(db):
    _job(db, until=(TODAY + timedelta(days=5)).isoformat(),
         created=datetime(2026, 10, 1, tzinfo=MANILA))
    zoho = FakeZoho(attachments=[{"id": "9001", "File_Name": "renewed permit.pdf",
                                  "Created_Time": "2026-11-01T10:00:00+08:00"}])
    n, rec = notifier()
    queued = []
    summary = check_expiry(db, zoho, n, S, queued.append, TODAY)
    assert summary == {"alerts": 0, "rechecks": 1} and len(queued) == 1 and rec.messages == []


def test_renewed_document_announced(db):
    _job(db, until=(TODAY + timedelta(days=3)).isoformat(),
         created=datetime(2026, 10, 1, tzinfo=MANILA))
    n, rec = notifier()
    check_expiry(db, FakeZoho(), n, S, lambda _: None, TODAY)
    renewed = _job(db, until="2027-12-31")
    notify_verification(db, renewed, n)
    assert any(m.startswith("♻️ Mayor's permit of EXAMPLE CAFE INC. renewed: valid until "
                            "31 Dec 2027") for m in rec.messages)
    assert ("Document Expiry", ) == (next(t for t, r in rec.rows if r[-1] == "Renewed"),)


def test_expired_document_alert():
    from app.notify.events import _level
    assert _level(-3, [0, 7, 30]) == "expired" and _level(0, [0, 7, 30]) == "today"
    assert _level(7, [0, 7, 30]) == "7 days" and _level(31, [0, 7, 30]) is None


def test_cliq_client_posts_text_with_webhook_token():
    seen = {}

    def handler(request):
        seen.update(url=str(request.url), body=json.loads(request.content))
        return httpx.Response(204)
    c = CliqClient("https://cliq.zoho.com/company/1/api/v2/channelsbyname/accountactivation/message",
                   "TOKEN", http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert c.post("hello") is True
    assert seen["url"].endswith("/message?zapikey=TOKEN") and seen["body"] == {"text": "hello"}


def test_sheets_client_creates_tabs_and_appends():
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
                            serialization.NoEncryption()).decode()
    calls = []

    def handler(request):
        calls.append((request.method, request.url.path))
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        assert request.headers["Authorization"] == "Bearer tok"
        if request.method == "GET":
            return httpx.Response(200, json={"sheets": [{"properties": {"title": "Sheet1"}}]})
        return httpx.Response(200, json={})
    s = SheetsClient("SHEET", {"client_email": "dv@x.iam.gserviceaccount.com",
                               "private_key": pem},
                     http=httpx.Client(transport=httpx.MockTransport(handler)))
    s.ensure_tabs({"Verifications": ["Date"]})
    assert s.append("Verifications", [["2026-11-02", None]]) is True
    paths = [p for _, p in calls]
    assert "/v4/spreadsheets/SHEET:batchUpdate" in paths
    assert paths[-1] == "/v4/spreadsheets/SHEET/values/'Verifications'!A1:append"


def test_verification_emails_requester_cc_owner(db):
    job = _job(db)
    db.add(FieldUpdate(job_id=job.id, account_id=ACC, zoho_field="Customer_Status",
                       action="ACTIVATE", old_value=None, new_value="Active", confidence=None,
                       grounding=None, sources=[], mode="on", status="APPLIED"))
    db.commit()
    n, rec = notifier()
    notify_verification(db, job, n)
    mail = rec.emails[0]
    assert mail["to"] == ["rep@example.com"] and mail["cc"] == ["owner@example.com"]
    assert mail["subject"] == "Account activated: EXAMPLE CAFE INC."


def test_verification_needing_review_lists_reasons(db):
    job = _job(db)
    row = db.get(JobAssessment, job.id)
    row.assessment = {**row.assessment, "recommendation": "MANUAL_REVIEW",
                      "reasons": ["Required document missing: SEC_CERT"],
                      "requirements": row.assessment["requirements"] + [
                          {"document_type": "SEC_CERT", "status": "MISSING", "file": None,
                           "valid_until": None}],
                      "activation_checks": [{"key": "tin", "label": "TIN", "status": "FAIL",
                                             "detail": "empty in Zoho"}]}
    db.commit()
    n, rec = notifier()
    notify_verification(db, job, n)
    mail = rec.emails[0]
    assert mail["subject"] == "Verification in review: EXAMPLE CAFE INC."
    assert ("MISSING DOCUMENTS - STILL TO COLLECT\n  - SEC Certificate of Registration"
            in mail["text"])
    assert "ACTIVATION CHECKS NOT MET\n  - TIN: empty in Zoho" in mail["text"]
    assert mail["text"].count("TIN") == 1                  # each problem once
    assert "Missing documents - still to collect" in mail["html"] and "http" not in mail["text"]


def _engine_review(db, status, notes="", activated=None):
    from app.db.models import Review
    job = _job(db)
    r = Review(number=7, job_id=job.id, account_id=ACC, account_name="EXAMPLE CAFE INC.",
               status=status, recommendation="MANUAL_REVIEW", summary={}, pages=[],
               requested_by="rep@example.com", reviewer="Ana", reviewer_notes=notes,
               activated=activated,
               rows=[{"id": "1", "zoho_field": "Owner_Name", "field_label": "Owner Name",
                      "decision": "Approve", "outcome": "APPLIED", "current_value": "",
                      "proposed_value": "ANA REYES", "edited_value": None}])
    db.add(r)
    db.commit()
    return r


def test_review_decision_emails(db):
    from app.notify.events import notify_engine_review
    n, rec = notifier()
    notify_engine_review(db, _engine_review(db, "Applied", activated=True), n)
    mail = rec.emails[-1]
    assert mail["subject"] == "Verification approved: EXAMPLE CAFE INC."
    assert "approved by Ana" in mail["text"]
    assert "UPDATED IN ZOHO CRM\n  - Owner Name: empty -> ANA REYES" in mail["text"]
    assert "Customer Status: Active." in mail["text"]
    assert mail["to"] == ["rep@example.com"] and mail["cc"] == ["owner@example.com"]


def test_waiting_for_documents_and_rejected_emails(db):
    from app.notify.events import notify_engine_review
    n, rec = notifier()
    notify_engine_review(db, _engine_review(db, "Waiting for Documents",
                                            "Please upload the SEC certificate"), n)
    assert rec.emails[-1]["subject"] == "Documents needed: EXAMPLE CAFE INC."
    assert "Please upload the SEC certificate" in rec.emails[-1]["text"]
    assert "click Verify Account again" in rec.emails[-1]["text"]


def test_rejected_email(db):
    from app.notify.events import notify_engine_review
    n, rec = notifier()
    notify_engine_review(db, _engine_review(db, "Rejected", "Documents of another company"), n)
    assert rec.emails[-1]["subject"] == "Verification not approved: EXAMPLE CAFE INC."
    assert "REASON\n  - Documents of another company" in rec.emails[-1]["text"]


def test_recipients_rules():
    from app.notify.emails import recipients
    assert recipients("rep@x.com", "owner@x.com") == (["rep@x.com"], ["owner@x.com"])
    assert recipients("rep@x.com", "REP@x.com") == (["rep@x.com"], [])
    assert recipients(None, "owner@x.com") == (["owner@x.com"], [])
    assert recipients("not an email", None) == ([], [])


def test_gmail_client_sends_mime_with_to_cc_subject():
    import base64
    seen = {}

    def handler(request):
        if request.url.host == "oauth2.googleapis.com":
            return httpx.Response(200, json={"access_token": "tok", "expires_in": 3600})
        seen["auth"] = request.headers["Authorization"]
        raw = json.loads(request.content)["raw"]
        seen["mime"] = base64.urlsafe_b64decode(raw + "=" * (-len(raw) % 4)).decode()
        return httpx.Response(200, json={"id": "1"})
    from app.notify.gmail import GmailClient
    g = GmailClient("ar@rareglobalfood.com", "id", "secret", "refresh",
                    http=httpx.Client(transport=httpx.MockTransport(handler)))
    assert g.send(["rep@x.com"], ["owner@x.com"], "Account activated: X", "Hello") is True
    assert seen["auth"] == "Bearer tok"
    assert "To: rep@x.com" in seen["mime"] and "Cc: owner@x.com" in seen["mime"]
    assert "Subject: Account activated: X" in seen["mime"]
    assert "ar@rareglobalfood.com" in seen["mime"]


def test_activation_with_an_expired_document_is_flagged_in_email_and_cliq(db):
    job = _job(db, until="2026-01-31", status="EXPIRED")
    db.add(FieldUpdate(job_id=job.id, account_id=ACC, zoho_field="Customer_Status",
                       action="ACTIVATE", old_value="Inactive", new_value="Active",
                       confidence=None, grounding=None, sources=[], mode="on",
                       status="APPLIED"))
    db.commit()
    n, rec = notifier()
    notify_verification(db, job, n)
    mail = rec.emails[0]
    assert mail["subject"] == "Account activated - expired document to renew: EXAMPLE CAFE INC."
    assert "EXPIRED DOCUMENTS - RENEWAL NEEDED" in mail["text"]
    assert "Permit - expired on 31 Jan 2026" in mail["text"]
    assert "<div" in mail["html"] and "Expired documents - renewal needed" in mail["html"]
    assert "⚠️ Activated with expired documents" in rec.messages[0]



def test_files_already_verified_are_not_new(db):
    from app.db.models import Document
    from app.notify.events import new_files
    job = _job(db)
    db.add(Document(job_id=job.id, source="attachment", zoho_file_ref="9001",
                    file_name="permit.pdf", status="STORED"))
    db.commit()
    known = FakeZoho(attachments=[{"id": "9001", "File_Name": "permit.pdf"}])
    assert new_files(known, job) == []
    more = FakeZoho(attachments=[{"id": "9001", "File_Name": "permit.pdf"},
                                 {"id": "9002", "File_Name": "renewed permit.pdf"}])
    assert new_files(more, job) == ["renewed permit.pdf"]


def test_expired_reminder_repeats_weekly_until_renewed(db):
    _job(db, until=(TODAY - timedelta(days=1)).isoformat(), status="EXPIRED")
    n, rec = notifier()
    sent = [check_expiry(db, FakeZoho(), n, S, lambda _: None, TODAY + timedelta(days=d))["alerts"]
            for d in (0, 3, 6, 7, 13, 14)]
    assert sent == [1, 0, 0, 1, 0, 1]                # day 1, 8, 15 after expiry
    assert all(m["to"] == ["owner@example.com"] for m in rec.emails)


def test_renewal_email_goes_to_the_account_owner(db):
    _job(db, until=(TODAY + timedelta(days=3)).isoformat(),
         created=datetime(2026, 10, 1, tzinfo=MANILA))
    n, rec = notifier()
    check_expiry(db, FakeZoho(), n, S, lambda _: None, TODAY)
    notify_verification(db, _job(db, until="2027-12-31"), n)
    renewal = next(m for m in rec.emails if m["subject"].startswith("Mayor's permit renewed"))
    assert renewal["to"] == ["owner@example.com"] and "valid until 31 Dec 2027" in renewal["text"]


def test_expiry_overview_lists_documents_with_days_left(db):
    from app.review.expiry import expiry_overview
    _job(db, until=(TODAY + timedelta(days=5)).isoformat())
    rows = {r["document_type"]: r for r in expiry_overview(db, TODAY)}
    assert rows["MAYORS_PERMIT"]["days_left"] == 5
    assert rows["MAYORS_PERMIT"]["state"] == "Expiring in 7 days"
    assert rows["BIR_2303"]["state"] == "No expiry date"
    assert rows["MAYORS_PERMIT"]["account_owner"] == "Owner Rep"


def test_weekly_scan_reverifies_accounts_with_new_files(db):
    from app.notify.events import scan_for_new_files
    _job(db, until=(TODAY + timedelta(days=40)).isoformat())
    queued = []
    zoho = FakeZoho(attachments=[{"id": "9002", "File_Name": "renewed permit.pdf"}])
    summary = scan_for_new_files(db, zoho, S, queued.append, TODAY)
    assert summary == {"checked": 1, "rechecks": 1} and len(queued) == 1


def test_expiry_overview_lists_every_document_read_not_one_per_type(db):
    """DV-34: four files read (a permit, an SEC certificate, two BIR-type files)."""
    from app.db.models import JobAssessment
    from app.review.expiry import expiry_overview
    job = _job(db, until=(TODAY + timedelta(days=40)).isoformat())
    row = db.query(JobAssessment).filter_by(job_id=job.id).one()
    row.assessment = {**row.assessment, "document_data": [
        {"file": "BUSINESS PERMIT.pdf", "type": "MAYORS_PERMIT", "validity": "VALID",
         "valid_until": (TODAY + timedelta(days=40)).isoformat()},
        {"file": "SEC - FAMOUS.pdf", "type": "SEC_CERT", "validity": "NO_EXPIRY",
         "valid_until": None},
        {"file": "COR FGIC.pdf", "type": "BIR_2303", "validity": "VALID", "valid_until": None},
        {"file": "CIS.pdf", "type": "CUSTOMER_INFO_SHEET", "validity": "NO_EXPIRY",
         "valid_until": None}]}
    db.commit()
    files = [r["file"] for r in expiry_overview(db, TODAY)]
    assert sorted(files) == ["BUSINESS PERMIT.pdf", "CIS.pdf", "COR FGIC.pdf", "SEC - FAMOUS.pdf"]


def test_gmail_subject_with_a_line_break_is_cleaned_and_transient_errors_retry(monkeypatch):
    import httpx

    from app.notify.gmail import GmailClient
    calls = []

    class Http:
        def post(self, url, **kw):
            calls.append(kw)
            return httpx.Response(503 if len(calls) < 3 else 200, text="busy")
    monkeypatch.setattr("time.sleep", lambda s: None)
    g = GmailClient("sender@example.com", "id", "secret", "refresh", http=Http())
    g._token = ("tok", 9e12)
    assert g.send(["a@example.com"], [], "Documents\nBcc: evil@example.com", "hi") is True
    assert len(calls) == 3                                   # two 503s, then accepted


def test_gmail_gives_up_on_a_permanent_error_without_retrying(monkeypatch):
    import httpx

    from app.notify.gmail import GmailClient
    calls = []

    class Http:
        def post(self, url, **kw):
            calls.append(1)
            return httpx.Response(403, text="forbidden")
    monkeypatch.setattr("time.sleep", lambda s: None)
    g = GmailClient("sender@example.com", "id", "secret", "refresh", http=Http())
    g._token = ("tok", 9e12)
    assert g.send(["a@example.com"], [], "Subject", "hi") is False and len(calls) == 1
