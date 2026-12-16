"""A number the backend writes to on Viber joins the AR Viber group first, so its replies reach the AI Reply Agent and
not the Sales agent (Telerivet routes Viber replies by that group; n8n did the same, Prince 16 Dec 2026)."""

import httpx
import pytest

from app.senders import telerivet
from app.senders.telerivet import send_text
from tests.test_statement_files import Http, S

S2 = S.model_copy(update={"telerivet_viber_project_id": "PV", "ar_viber_group_id": "CG1"})


def test_a_viber_send_first_puts_the_number_in_the_ar_group_then_sends():
    http = Http()
    send_text(S2, channel="viber", phone="639171234567", text="hi", http=http)
    (url1, kw1), (url2, _) = http.posts
    assert url1.endswith("/projects/PV/contacts")
    assert kw1["json"] == {"phone_number": "+639171234567", "add_group_ids": ["CG1"]}
    assert url2.endswith("/projects/PV/messages/send")


def test_an_sms_send_does_not_touch_any_group():
    http = Http()
    send_text(S2, channel="sms", phone="639171234567", text="hi", http=http)
    assert [u for u, _ in http.posts] == ["https://api.telerivet.com/v1/projects/P/messages/send"]


class GroupFails(Http):
    def post(self, url, **kw):
        if url.endswith("/contacts"):
            self.posts.append((url, kw))
            raise httpx.HTTPStatusError("forbidden", request=None, response=httpx.Response(403))
        return super().post(url, **kw)


def test_the_message_still_goes_out_when_the_group_cannot_be_set_and_the_ar_team_is_told(monkeypatch):
    told = []
    monkeypatch.setattr(telerivet, "_group_failed", lambda phone, exc: told.append((phone, str(exc))))
    http = GroupFails()
    out = send_text(S2, channel="viber", phone="639171234567", text="hi", http=http)
    assert out["provider_id"] == "m1" and http.posts[-1][0].endswith("/messages/send")
    assert told and told[0][0] == "639171234567"


def test_without_a_group_id_nothing_is_added():
    http = Http()
    send_text(S2.model_copy(update={"ar_viber_group_id": ""}), channel="viber", phone="639171234567", text="hi",
              http=http)  # fmt: skip
    assert len(http.posts) == 1


@pytest.mark.parametrize("phone", ["+639171234567", "639171234567"])
def test_the_number_is_written_once_with_a_plus(phone):
    http = Http()
    send_text(S2, channel="viber", phone=phone, text="hi", http=http)
    assert http.posts[0][1]["json"]["phone_number"] == "+639171234567"
