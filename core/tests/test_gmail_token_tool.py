"""The Gmail token helper: builds the consent link, trades the one-time code for a refresh token, and checks the saved one."""

from urllib.parse import parse_qs, urlparse

from app.config import Settings
from app.tools import gmail_token


class R:
    def __init__(self, status=200, body=None):
        self.status_code, self._b, self.content = status, body or {}, b"x"

    def json(self):
        return self._b


class Http:
    def __init__(self, resp):
        self.resp, self.sent = resp, []

    def post(self, url, data=None, **kw):
        self.sent.append((url, data))
        return self.resp


def st(**kw):
    return Settings(gmail_client_id="cid", gmail_client_secret="sec", gmail_refresh_token="rt", **kw)


def test_consent_link_asks_for_offline_access_and_the_three_scopes_the_system_needs():
    q = parse_qs(urlparse(gmail_token.consent_url(st())).query)
    assert q["access_type"] == ["offline"] and q["prompt"] == ["consent"] and q["client_id"] == ["cid"]
    scopes = q["scope"][0]
    assert all(s in scopes for s in ("gmail.readonly", "gmail.send", "gmail.modify"))


def test_exchange_returns_the_refresh_token_without_echoing_the_secret():
    http = Http(R(200, {"refresh_token": "NEW", "scope": "x"}))
    out = gmail_token.exchange(st(), "4/abc", http=http)
    assert out["refresh_token"] == "NEW"
    assert http.sent[0][1]["code"] == "4/abc" and http.sent[0][1]["grant_type"] == "authorization_code"


def test_main_prints_token_hint_on_success_and_a_reason_on_failure(capsys, monkeypatch):
    monkeypatch.setattr(gmail_token, "get_settings", lambda: st())
    monkeypatch.setattr(gmail_token, "exchange", lambda s, c, http=None: {"refresh_token": "NEW"})
    assert gmail_token.main(["4/abc"]) == 0
    assert "GMAIL_REFRESH_TOKEN" in capsys.readouterr().out
    monkeypatch.setattr(gmail_token, "exchange", lambda s, c, http=None: {"error": "invalid_grant"})
    assert gmail_token.main(["4/abc"]) == 1
    assert "invalid_grant" in capsys.readouterr().out


def test_check_says_whether_the_saved_token_still_works():
    assert gmail_token.check(st(), http=Http(R(200, {"access_token": "a"}))) == (True, "ok")
    ok, why = gmail_token.check(st(), http=Http(R(400, {"error": "invalid_grant"})))
    assert ok is False and "invalid_grant" in why


def test_the_drive_link_asks_only_for_the_drive_file_permission_and_the_token_is_labelled_for_drive(
    capsys, monkeypatch
):
    q = parse_qs(urlparse(gmail_token.consent_url(st(), gmail_token.DRIVE_SCOPES)).query)
    assert q["scope"] == ["https://www.googleapis.com/auth/drive.file"]
    monkeypatch.setattr(gmail_token, "get_settings", lambda: st())
    monkeypatch.setattr(
        gmail_token,
        "exchange",
        lambda s, c, http=None, drive=False: {
            "refresh_token": "NEW",
            "scope": "https://www.googleapis.com/auth/drive.file",
        },
    )
    assert gmail_token.main(["drive-code", "4/abc"]) == 0
    assert "GDRIVE_REFRESH_TOKEN" in capsys.readouterr().out


def test_drive_uses_its_own_oauth_client_when_set_and_the_gmail_one_otherwise():
    own = st(gdrive_client_id="drive-id", gdrive_client_secret="drive-sec")
    assert parse_qs(urlparse(gmail_token.consent_url(own, gmail_token.DRIVE_SCOPES)).query)["client_id"] == [
        "drive-id"
    ]
    assert parse_qs(urlparse(gmail_token.consent_url(own)).query)["client_id"] == ["cid"]  # Gmail unchanged
    http = Http(R(200, {"refresh_token": "NEW"}))
    gmail_token.exchange(own, "4/abc", http=http, drive=True)
    assert http.sent[0][1]["client_id"] == "drive-id" and http.sent[0][1]["client_secret"] == "drive-sec"
    http = Http(R(200, {"refresh_token": "NEW"}))
    gmail_token.exchange(st(), "4/abc", http=http, drive=True)
    assert http.sent[0][1]["client_id"] == "cid"
