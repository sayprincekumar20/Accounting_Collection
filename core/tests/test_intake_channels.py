import base64
import hashlib
import hmac

from app.intake.channels import (
    client_by_phone,
    parse_sms_event,
    parse_whatsapp_form,
    phone_key,
    secret_ok,
    whatsapp_signature_ok,
)

CLIENTS = [{"client_id": "A___0917", "phone": "63917 123 4567"}, {"client_id": "B___x", "phone": ""}]


def test_every_way_of_writing_a_ph_number_finds_the_same_client():
    for raw in ("+63 917 123 4567", "09171234567", "9171234567", "whatsapp:+639171234567", "639171234567"):
        assert client_by_phone(CLIENTS, raw)["client_id"] == "A___0917", raw


def test_unknown_or_empty_number_finds_nobody():
    assert client_by_phone(CLIENTS, "09990000000") is None
    assert client_by_phone(CLIENTS, "") is None and client_by_phone(CLIENTS, None) is None
    assert phone_key("abc") == ""


def test_secret_check_accepts_any_listed_secret_and_rejects_empty():
    assert secret_ok("s2", "s1, s2") and not secret_ok("s3", "s1,s2")
    assert not secret_ok("", "s1") and not secret_ok("s1", "") and not secret_ok(None, "s1")


def sms(**o):
    return {
        "event": "incoming_message",
        "from_number": "+639171234567",
        "content": "hi",
        "id": "m1",
        "phone_id": "P1",
    } | o


def test_sms_event_is_read_and_viber_is_told_apart_by_route():
    assert parse_sms_event(sms(), viber_route_id="V9", own_number="")["channel"] == "sms"
    assert parse_sms_event(sms(phone_id="V9"), viber_route_id="V9", own_number="")["channel"] == "viber"
    assert parse_sms_event(sms(), viber_route_id="", own_number="")["channel"] == "sms"


def test_sms_events_to_ignore():
    assert parse_sms_event(sms(event="send_status"), viber_route_id="", own_number="") is None
    assert (
        parse_sms_event(sms(from_number="09171234567"), viber_route_id="", own_number="+63 917 123 4567")
        is None
    )
    assert parse_sms_event(sms(content="  "), viber_route_id="", own_number="") is None
    assert parse_sms_event(sms(id=""), viber_route_id="", own_number="") is None
    assert parse_sms_event(sms(from_number=""), viber_route_id="", own_number="") is None


def test_whatsapp_form_text_and_attachment():
    f = {"From": "whatsapp:+639171234567", "Body": "paid na", "MessageSid": "SM1", "NumMedia": "0"}
    assert parse_whatsapp_form(f)["text"] == "paid na"
    g = parse_whatsapp_form(f | {"Body": "", "NumMedia": "1", "MediaUrl0": "https://m/x"})
    assert g["has_attachment"] and "attachment" in g["text"]
    assert parse_whatsapp_form(f | {"Body": "", "NumMedia": "0"}) is None
    assert parse_whatsapp_form(f | {"MessageSid": ""}) is None


def sign(token, url, form):
    data = url + "".join(f"{k}{form[k]}" for k in sorted(form))
    return base64.b64encode(hmac.new(token.encode(), data.encode(), hashlib.sha1).digest()).decode()


def test_whatsapp_signature():
    form = {"From": "whatsapp:+639171234567", "Body": "hi", "MessageSid": "SM1"}
    url = "https://core.example/v1/webhooks/whatsapp"
    assert whatsapp_signature_ok("tok", url, form, sign("tok", url, form))
    assert not whatsapp_signature_ok("tok", url, form, sign("other", url, form))
    assert not whatsapp_signature_ok("tok", url + "x", form, sign("tok", url, form))
    assert not whatsapp_signature_ok("", url, form, "x") and not whatsapp_signature_ok("tok", url, form, "")
