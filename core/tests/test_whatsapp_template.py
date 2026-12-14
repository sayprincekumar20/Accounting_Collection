"""WhatsApp on the backend: approved template outside the 24-hour window, delivery receipts to the backend, the PDF
link Twilio fetches, and the AR team's 'Send overdue reminder template' button."""

import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from app.config import Settings
from app.models import ClientMessage, Statement

NOW = datetime(2026, 12, 14, 3, 0, tzinfo=UTC)  # 11:00 Manila
S = Settings(
    outbound_enabled=True, twilio_account_sid="AC1", whatsapp_auth_token="tok", twilio_whatsapp_number="+639170000001",
    public_base_url="https://core.example", service_api_key="k" * 32, whatsapp_template_sid="HXv4",
)  # fmt: skip


class Http:
    def __init__(self):
        self.calls = []

    def post(self, url, **kw):
        self.calls.append((url, kw))

        class R:
            def raise_for_status(self):
                return None

            def json(self):
                return {"sid": "SMx"}

        return R()


def statement(**kw):
    base = dict(client_id="C1", company_key="zoho form test account", client_name="ZOHO FORM TEST ACCOUNT", version=1,
                content_hash="h", file_key="k/1.pdf", size_bytes=4, invoice_numbers=["INV-1"], overdue="304.12",
                current="-", total="304.12", as_of="12/14/2026", confirmed_by="t")  # fmt: skip
    return Statement(**(base | kw))


# ---- sender ---------------------------------------------------------------------------------------------------------
def test_every_whatsapp_send_asks_for_receipts_at_the_backend():
    from app.senders.twilio_whatsapp import send_whatsapp

    http = Http()
    send_whatsapp(S, phone="639171234567", text="hi", http=http)
    data = http.calls[0][1]["data"]
    assert data["StatusCallback"] == "https://core.example/v1/webhooks/whatsapp/status"
    assert data["To"] == "whatsapp:+639171234567" and data["From"] == "whatsapp:+639170000001"


def test_the_template_goes_with_its_variables_and_no_free_text():
    from app.senders.twilio_whatsapp import send_whatsapp_template

    http = Http()
    out = send_whatsapp_template(
        S, phone="+639171234567", variables={"1": "Rishi\n TEST", "2": "304.12"}, http=http
    )
    data = http.calls[0][1]["data"]
    assert out == {"provider_id": "SMx"}
    assert data["ContentSid"] == "HXv4" and "Body" not in data
    assert json.loads(data["ContentVariables"]) == {
        "1": "Rishi TEST",
        "2": "304.12",
    }  # WhatsApp refuses newlines
    assert data["StatusCallback"].endswith("/v1/webhooks/whatsapp/status")


def test_no_template_configured_is_a_clear_error():
    from app.senders.twilio_whatsapp import TemplateNotSet, send_whatsapp_template

    with pytest.raises(TemplateNotSet):
        send_whatsapp_template(S.model_copy(update={"whatsapp_template_sid": ""}), phone="639171234567",
                               variables={}, http=Http())  # fmt: skip


def test_template_sends_respect_the_outbound_lock():
    from app.outbound import OutboundDisabled
    from app.senders.twilio_whatsapp import send_whatsapp_template

    with pytest.raises(OutboundDisabled):
        send_whatsapp_template(S.model_copy(update={"outbound_enabled": False}), phone="639171234567",
                               variables={}, http=Http())  # fmt: skip


# ---- what the template says -----------------------------------------------------------------------------------------
def test_template_variables_come_from_the_confirmed_statement():
    from app.services.whatsapp import template_variables

    v = template_variables(statement(id=7), "Rishi TEST", media="7-1-abc.pdf")
    assert v == {"1": "Rishi TEST", "2": "304.12", "3": "0.00", "4": "304.12", "5": "December 14, 2026",
                 "6": "7-1-abc.pdf"}  # fmt: skip


def test_the_template_text_is_kept_for_the_conversation_log():
    from app.services.whatsapp import TEMPLATE_BODY, template_text

    v = {"1": "Rishi", "2": "1.00", "3": "0.00", "4": "1.00", "5": "December 14, 2026", "6": "x"}
    assert "{{1}}" in TEMPLATE_BODY and "{{5}}" in TEMPLATE_BODY
    assert template_text(v).startswith("Hello Rishi, as of December 14, 2026 your account statement")


# ---- the PDF link Twilio fetches ------------------------------------------------------------------------------------
def test_media_token_round_trips_and_expires():
    from app.services.statement_link import media_token, read_media_token

    tok = media_token("k" * 32, 7, NOW)
    assert tok.endswith(".pdf")
    assert read_media_token("k" * 32, tok, NOW) == 7
    assert read_media_token("k" * 32, tok, NOW + timedelta(hours=2)) is None
    assert read_media_token("k" * 32, tok.replace("7-", "8-", 1), NOW) is None
    assert read_media_token("k" * 32, "nonsense", NOW) is None


# ---- the 24-hour window ---------------------------------------------------------------------------------------------
def msg(db, *, direction="in", channel="whatsapp", at=NOW - timedelta(hours=2), key="zoho form test account"):
    db.add(ClientMessage(client_id="C1", company_key=key, channel=channel, direction=direction, body="hi",
                         occurred_at=at, cycle_start=at))  # fmt: skip
    db.commit()


def test_window_is_open_for_24_hours_after_the_client_writes_on_whatsapp(db):
    from app.services.whatsapp import window_open

    assert not window_open(db, "zoho form test account", NOW)
    msg(db, at=NOW - timedelta(hours=25))
    assert not window_open(db, "zoho form test account", NOW)
    msg(db, channel="sms")
    msg(db, direction="out")
    assert not window_open(
        db, "zoho form test account", NOW
    )  # only the client's own WhatsApp message opens it
    msg(db)
    assert window_open(db, "zoho form test account", NOW)
    assert not window_open(db, "another company", NOW)


# ---- the PDF link route Twilio fetches -------------------------------------------------------------------------------
PDF = b"%PDF-1.4 test"


def stored_statement(db, tmp_path, **kw):
    from app.storage import LocalStatementStore

    LocalStatementStore(str(tmp_path)).save("k/1.pdf", PDF)
    st = statement(size_bytes=len(PDF), **kw)
    db.add(st)
    db.commit()
    return st


def test_twilio_can_fetch_the_pdf_by_token_and_nothing_else(hooks, db, tmp_path, monkeypatch):
    from app.config import get_settings
    from app.services.statement_link import media_token

    monkeypatch.setenv("STATEMENTS_DIR", str(tmp_path))
    get_settings.cache_clear()
    st = stored_statement(db, tmp_path)
    tok = media_token(get_settings().service_api_key, st.id, datetime.now(UTC))
    r = hooks.get(f"/v1/webhooks/media/wa/{tok}")
    assert r.status_code == 200 and r.content == PDF and r.headers["content-type"] == "application/pdf"
    assert hooks.get(f"/v1/webhooks/media/wa/{st.id}-1-bad.pdf").status_code == 403


# ---- the reminder engine ---------------------------------------------------------------------------------------------
class Sender:
    def __init__(self):
        self.calls = []

    def send(self, **kw):
        from app.engine.delivery import SendResult

        self.calls.append(kw)
        return SendResult("SENT", "fake", provider_message_id="SM1")


def wa_row(db, st):
    from app.models import EngineCycle, ReminderQueue

    cyc = EngineCycle(start_at=NOW - timedelta(days=1), end_at=NOW + timedelta(days=6), status="open")
    db.add(cyc)
    db.flush()
    r = ReminderQueue(cycle_id=cyc.id, group_key="G1", kind="TEXT", channel="whatsapp", status="PROCESSING",
                      contact_number="639171234567", parent_key="zoho form test account", claimed_at=NOW,
                      statement_id=st.id, invoice_snapshot={"payer": "ZOHO FORM TEST ACCOUNT", "person": "Rishi TEST",
                      "invoices": [{"number": "INV-1", "balance": 304.12, "overdue": True}]})  # fmt: skip
    db.add(r)
    db.commit()
    return r


def file_of(st):
    from app.engine.delivery import StatementFile

    return StatementFile("statement.pdf", PDF, st.id)


def test_outside_the_window_the_engine_sends_the_template(db, tmp_path):
    from app.engine.delivery import deliver_text
    from app.models import ReminderAttempt

    st = stored_statement(db, tmp_path)
    r, f = wa_row(db, st), Sender()
    assert deliver_text(db, r, S, NOW, f, file_of(st)) == "SENT"
    v = f.calls[0]["template_vars"]
    assert v["1"] == "Rishi TEST" and v["4"] == "304.12" and v["5"] == "December 14, 2026"
    att = db.scalar(select(ReminderAttempt))
    assert att.message_text.startswith(
        "Hello Rishi TEST, as of December 14, 2026"
    )  # what the client actually read


def test_inside_the_window_the_engine_sends_its_normal_text(db, tmp_path):
    from app.engine.delivery import deliver_text

    st = stored_statement(db, tmp_path)
    msg(db)
    r, f = wa_row(db, st), Sender()
    deliver_text(db, r, S, NOW, f, file_of(st))
    assert "template_vars" not in f.calls[0] and f.calls[0]["text"].startswith("Hi Rishi TEST")


def test_provider_sender_sends_the_template_with_the_pdf_token(db, tmp_path):
    from app.engine.delivery import ProviderSender

    st = stored_statement(db, tmp_path)
    http = Http()
    out = ProviderSender(S, http=http).send(channel="whatsapp", to="639171234567", text="x", statement=file_of(st),
                                            ref="1-1", template_vars={"1": "Rishi"})  # fmt: skip
    data = http.calls[0][1]["data"]
    assert out.outcome == "SENT" and data["ContentSid"] == "HXv4"
    token = json.loads(data["ContentVariables"])["6"]
    from app.services.statement_link import read_media_token

    assert read_media_token(S.service_api_key, token, datetime.now(UTC)) == st.id


def test_no_template_set_fails_the_whatsapp_attempt_with_a_clear_reason(db, tmp_path):
    from app.engine.delivery import ProviderSender

    st = stored_statement(db, tmp_path)
    out = ProviderSender(S.model_copy(update={"whatsapp_template_sid": ""}), http=Http()).send(
        channel="whatsapp",
        to="639171234567",
        text="x",
        statement=file_of(st),
        ref="1-1",
        template_vars={"1": "R"},
    )
    assert out.outcome == "FAILED" and out.error_code == "WA_TEMPLATE_NOT_SET"


# ---- the AR team's template button -------------------------------------------------------------------------------------
def test_template_button_sends_and_records_it(client, db, tmp_path, monkeypatch):
    from app.api import whatsapp_api
    from app.domain.approvals import company_key

    st = stored_statement(db, tmp_path, confirmed_at=datetime.now(UTC), company_key=company_key("C1"))
    sent = []
    monkeypatch.setattr(
        whatsapp_api,
        "known_client",
        lambda s, cfg, cid: {
            "client_id": cid,
            "client_name": "ZOHO FORM TEST ACCOUNT",
            "contact_person": "Rishi TEST",
            "phone": "639171234567",
        },
    )
    monkeypatch.setattr(
        whatsapp_api,
        "send_whatsapp_template",
        lambda settings, *, phone, variables: sent.append((phone, variables)) or {"provider_id": "SM9"},
    )
    r = client.post("/v1/clients/C1/whatsapp-template", json={"sent_by": "Prince"})
    assert r.status_code == 200, r.text
    assert r.json()["ok"] is True
    assert (
        sent[0][0] == "639171234567"
        and sent[0][1]["1"] == "Rishi TEST"
        and sent[0][1]["6"].startswith(f"{st.id}-")
    )
    m = db.scalar(select(ClientMessage).where(ClientMessage.direction == "out"))
    assert (
        m.channel == "whatsapp"
        and m.author == "ar"
        and m.sent_by == "Prince"
        and m.body.startswith("Hello Rishi")
    )


def test_template_button_needs_a_recent_statement(client, db, monkeypatch):
    from app.api import whatsapp_api

    monkeypatch.setattr(
        whatsapp_api,
        "known_client",
        lambda s, cfg, cid: {
            "client_id": cid,
            "client_name": "X",
            "contact_person": "",
            "phone": "639171234567",
        },
    )
    r = client.post("/v1/clients/C1/whatsapp-template", json={"sent_by": "Prince"})
    assert r.status_code == 409 and "statement" in r.json()["detail"].lower()


# ---- setup tool -------------------------------------------------------------------------------------------------------
class ContentHttp:
    def __init__(self, approval="approved", media="https://core.example/v1/webhooks/media/wa/{{6}}"):
        self.approval, self.media = approval, media

    def get(self, url, **kw):
        outer = self

        class R:
            status_code = 200

            def raise_for_status(self):
                return None

            def json(self):
                if url.endswith("/ApprovalRequests"):
                    return {"whatsapp": {"status": outer.approval, "name": "overdue_statement_v4"}}
                return {"friendly_name": "overdue_statement_v4", "types": {"twilio/media": {"body": "Hello {{1}}",
                        "media": [outer.media]}}}  # fmt: skip

        return R()


def test_setup_tool_prints_what_to_create_and_where_to_point_twilio():
    from app.tools.whatsapp_setup import report

    out = report(S.model_copy(update={"whatsapp_template_sid": ""}), http=ContentHttp())
    assert "https://core.example/v1/webhooks/media/wa/{{6}}" in out
    assert (
        "https://core.example/v1/webhooks/whatsapp/status" in out
        and "https://core.example/v1/webhooks/whatsapp\n" in out
    )
    assert "WHATSAPP_TEMPLATE_SID is not set" in out and "{{5}}" in out


def test_setup_tool_checks_the_configured_template():
    from app.tools.whatsapp_setup import report

    assert "OK: template overdue_statement_v4 is approved" in report(S, http=ContentHttp())
    assert "not approved yet (pending)" in report(S, http=ContentHttp(approval="pending"))
    bad = report(S, http=ContentHttp(media="https://x.n8n.cloud/webhook/pdf-proxy/{{6}}"))
    assert "PROBLEM: its PDF link does not point at this backend" in bad


# ---- temporary bridge: the n8n-era template v3 (its PDF link is n8n's PDF Proxy, which reads the Drive copy) --------
V3 = S.model_copy(update={"whatsapp_template_media": "drive"})


def test_drive_mode_puts_the_drive_copy_id_in_the_pdf_variable(db, tmp_path):
    from app.engine.delivery import deliver_text

    st = stored_statement(db, tmp_path, drive_file_id="1AbcDriveId")
    r, f = wa_row(db, st), Sender()
    deliver_text(db, r, V3, NOW, f, file_of(st))
    assert f.calls[0]["template_vars"]["6"] == "1AbcDriveId"


def test_provider_sender_keeps_a_given_pdf_variable(db, tmp_path):
    from app.engine.delivery import ProviderSender

    st = stored_statement(db, tmp_path)
    http = Http()
    ProviderSender(V3, http=http).send(channel="whatsapp", to="639171234567", text="x", statement=file_of(st),
                                       ref="1-1", template_vars={"1": "R", "6": "1AbcDriveId"})  # fmt: skip
    assert json.loads(http.calls[0][1]["data"]["ContentVariables"])["6"] == "1AbcDriveId"


def test_drive_mode_without_a_drive_copy_fails_clearly(db, tmp_path):
    from app.engine.delivery import ProviderSender, deliver_text

    st = stored_statement(db, tmp_path)  # no Drive copy
    r = wa_row(db, st)
    out = deliver_text(db, r, V3, NOW, ProviderSender(V3, http=Http()), file_of(st))
    from app.models import ReminderAttempt

    att = db.scalar(select(ReminderAttempt))
    assert out in ("FAILED", "FALLBACK") and att.error_code == "WA_NO_DRIVE_COPY"


def test_button_in_drive_mode_uses_the_drive_copy(client, db, tmp_path, monkeypatch):
    from app.api import whatsapp_api
    from app.config import get_settings
    from app.domain.approvals import company_key

    monkeypatch.setenv("WHATSAPP_TEMPLATE_MEDIA", "drive")
    get_settings.cache_clear()
    stored_statement(db, tmp_path, confirmed_at=datetime.now(UTC), company_key=company_key("C1"),
                     drive_file_id="1AbcDriveId")  # fmt: skip
    sent = []
    monkeypatch.setattr(
        whatsapp_api,
        "known_client",
        lambda s, cfg, cid: {
            "client_id": cid,
            "client_name": "X",
            "contact_person": "Rishi",
            "phone": "639171234567",
        },
    )
    monkeypatch.setattr(
        whatsapp_api,
        "send_whatsapp_template",
        lambda settings, *, phone, variables: sent.append(variables) or {"provider_id": "SM9"},
    )
    assert client.post("/v1/clients/C1/whatsapp-template", json={"sent_by": "P"}).status_code == 200
    assert sent[0]["6"] == "1AbcDriveId"


def test_setup_tool_in_drive_mode_says_it_is_temporary():
    from app.tools.whatsapp_setup import report

    out = report(V3, http=ContentHttp(media="https://x.n8n.cloud/webhook/pdf-proxy/{{6}}/statement.pdf"))
    assert "TEMPORARY" in out and "PROBLEM" not in out
