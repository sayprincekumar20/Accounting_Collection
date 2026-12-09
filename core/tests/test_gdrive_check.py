from app.config import Settings
from app.senders import gdrive
from app.tools import gdrive_check


def test_the_check_says_what_is_missing_and_never_calls_google(capsys, monkeypatch):
    monkeypatch.setattr(gdrive_check, "get_settings", lambda: Settings())
    assert gdrive_check.main() == 1 and "GDRIVE_FOLDER_ID" in capsys.readouterr().out


def test_the_check_adds_a_test_file_and_removes_it(capsys, monkeypatch):
    s = Settings(gmail_client_id="c", gmail_client_secret="s", gdrive_refresh_token="r", gdrive_folder_id="f")
    calls = []
    monkeypatch.setattr(gdrive_check, "get_settings", lambda: s)
    monkeypatch.setattr(gdrive, "upload", lambda *a, **k: calls.append("up") or "id1")
    monkeypatch.setattr(gdrive, "delete", lambda *a, **k: calls.append("del"))
    assert gdrive_check.main() == 0 and calls == ["up", "del"] and "ok" in capsys.readouterr().out


def test_drive_is_set_up_with_its_own_client_even_when_the_gmail_client_is_empty():
    from app.senders import gdrive

    s = Settings(
        gdrive_client_id="c", gdrive_client_secret="s", gdrive_refresh_token="r", gdrive_folder_id="f"
    )
    assert gdrive.configured(s) and gdrive.client_pair(s) == ("c", "s")
    assert not gdrive.configured(Settings(gdrive_refresh_token="r", gdrive_folder_id="f"))
