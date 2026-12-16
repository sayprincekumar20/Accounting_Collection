"""The statement PDF goes as a FILE on Viber, WhatsApp and email (never as a link in the text)."""

import base64
import email
from datetime import UTC, datetime

from app.config import Settings
from app.engine.delivery import ProviderSender, StatementFile
from app.senders.gmail_send import send_email
from app.senders.telerivet import send_text
from app.senders.twilio_whatsapp import send_whatsapp
from app.services.statement_link import sign, verify

PDF = b"%PDF-1.4 test"


class R:
    def __init__(self, body):
        self.b = body

    def raise_for_status(self):
        pass

    def json(self):
        return self.b


class Http:
    def __init__(self):
        self.posts = []

    def post(self, url, **kw):
        self.posts.append((url, kw))
        return R({"access_token": "t", "id": "m1", "sid": "s1"})


S = Settings(outbound_enabled=True, telerivet_api_key="k", telerivet_viber_project_id="P", sms_viber_route_id="R",
             telerivet_project_id="P", telerivet_sms_phone_id="R2", twilio_account_sid="AC", whatsapp_auth_token="x",
             twilio_whatsapp_number="whatsapp:+15550001111", gmail_client_id="c", gmail_client_secret="s",
             gmail_refresh_token="r", gmail_business_email="ar@example.com", public_base_url="https://core.example.com",
             service_api_key="svc")  # fmt: skip


def test_viber_carries_the_pdf_inline_as_a_media_item():
    http = Http()
    send_text(S, channel="viber", phone="639171234567", text="hi", file=("A.pdf", PDF), http=http)
    media = http.posts[-1][1]["json"]["media"][0]
    assert media["filename"] == "A.pdf" and media["type"] == "application/pdf"
    assert base64.b64decode(media["url"].split(",", 1)[1]) == PDF


def test_email_attaches_the_pdf():
    http = Http()
    send_email(S, to="a@example.com", subject="Statement", text="hi", attachment=("A.pdf", PDF), http=http)
    raw = base64.urlsafe_b64decode(http.posts[1][1]["json"]["raw"])
    parts = list(email.message_from_bytes(raw).walk())
    pdf = next(p for p in parts if p.get_content_type() == "application/pdf")
    assert pdf.get_filename() == "A.pdf" and pdf.get_payload(decode=True) == PDF


def test_whatsapp_sends_a_media_url_that_expires():
    http = Http()
    send_whatsapp(S, phone="639171234567", text="hi", media_url="https://core.example.com/x", http=http)
    assert http.posts[0][1]["data"]["MediaUrl"] == "https://core.example.com/x"


def test_signed_links_verify_until_they_expire_and_only_for_their_statement():
    now = datetime(2026, 12, 9, tzinfo=UTC)
    exp, sig = sign("svc", 7, now, minutes=30)
    assert verify("svc", 7, exp, sig, now)
    assert not verify("svc", 8, exp, sig, now) and not verify("other", 7, exp, sig, now)
    assert not verify("svc", 7, exp, sig, datetime(2026, 12, 9, 1, tzinfo=UTC))


def test_provider_sender_needs_the_statement_for_file_channels_and_sends_it(monkeypatch):
    http = Http()
    ps = ProviderSender(S, http=http)
    blocked = ps.send(channel="viber", to="639171234567", text="t", statement=None, ref="1")
    assert blocked.outcome == "BLOCKED" and blocked.error_code == "NO_STATEMENT"
    ok = ps.send(channel="viber", to="639171234567", text="t", statement=StatementFile("A.pdf", PDF), ref="1")
    assert ok.outcome == "SENT" and "media" in http.posts[-1][1]["json"]
    assert ps.can_send("email") and ps.can_send("viber") and ps.can_send("sms")
    assert not ProviderSender(Settings(outbound_enabled=True)).can_send(
        "whatsapp"
    )  # no public address to link from


def test_release_attaches_the_confirmed_statement_to_file_channels(db, tmp_path):
    from app.engine.delivery import release_batch
    from app.models import EngineCycle, ReminderQueue, Statement
    from app.storage import LocalStatementStore

    LocalStatementStore(str(tmp_path)).save("k/1.pdf", PDF)
    st = Statement(client_id="C1", company_key="c", client_name="Famous Group", version=1, content_hash="h", file_key="k/1.pdf",
                   size_bytes=len(PDF), invoice_numbers=[], overdue="1", current="0", total="1", as_of="12/9/2026",
                   confirmed_by="t")  # fmt: skip
    cyc = EngineCycle(
        start_at=datetime(2026, 12, 8, 16, tzinfo=UTC),
        end_at=datetime(2026, 12, 15, 16, tzinfo=UTC),
        status="open",
    )
    db.add_all([st, cyc])
    db.flush()
    r = ReminderQueue(cycle_id=cyc.id, group_key="G1", kind="TEXT", channel="viber", status="PENDING",
                      contact_number="639171112222", invoice_snapshot={"payer": "Famous Group", "invoices": []},
                      statement_id=st.id)  # fmt: skip
    db.add(r)
    db.commit()

    class Fake:
        calls = []

        def can_send(self, c):
            return True

        def send(self, **kw):
            from app.engine.delivery import SendResult

            self.calls.append(kw)
            return SendResult("SENT", "fake", provider_message_id="x")

    f = Fake()
    release_batch(db, Settings(outbound_enabled=True, statements_dir=str(tmp_path)),
                  datetime(2026, 12, 9, 5, tzinfo=UTC), real_sender=f)  # fmt: skip
    assert f.calls and f.calls[0]["statement"].content == PDF
    assert f.calls[0]["statement"].filename.endswith(".pdf") and f.calls[0]["statement"].statement_id == st.id


def test_gateway_sends_ask_for_delivery_receipts_at_the_public_webhook():
    s = S.model_copy(update={"sms_webhook_secrets": "first-secret,other"})
    http = Http()
    send_text(s, channel="sms", phone="639171234567", text="hi", http=http)
    body = http.posts[0][1]["json"]
    assert body["status_url"] == "https://core.example.com/v1/webhooks/sms"
    assert body["status_secret"] == "first-secret"


def test_no_receipt_address_without_a_public_base_url():
    s = S.model_copy(update={"public_base_url": "", "sms_webhook_secrets": "x"})
    http = Http()
    send_text(s, channel="sms", phone="639171234567", text="hi", http=http)
    assert "status_url" not in http.posts[0][1]["json"]
