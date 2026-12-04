from sqlalchemy import func, select

from app.models import ReplyDraft
from app.tools.try_reply import run
from tests.fakes_agent import FakeZoho, ScriptedModel
from tests.test_context_api import fake_client

SUBMIT = [("", [("submit_reply", {"reply_text": "Thanks, noted.", "summary": "ack"})])]


def test_runs_only_on_the_test_account_and_stores_a_draft(db):
    test = fake_client("ZOHO FORM TEST ACCOUNT___pk@x.ph") | {"client_name": "ZOHO FORM TEST ACCOUNT"}
    out = run(
        db, model=ScriptedModel(script=SUBMIT), zoho=FakeZoho(), clients=[fake_client(), test], message="hi"
    )
    assert out["client"].startswith("ZOHO FORM TEST ACCOUNT") and out["reply_text"] == "Thanks, noted."
    assert db.scalar(select(func.count()).select_from(ReplyDraft)) == 1


def test_falls_back_to_a_bare_test_record_and_never_touches_a_real_client(db):
    out = run(db, model=ScriptedModel(script=SUBMIT), zoho=FakeZoho(), clients=[fake_client()], message="hi")
    assert out["client"] == "ZOHO FORM TEST ACCOUNT___pk8543264@gmail.com"
    assert db.scalar(select(ReplyDraft.client_id)) == out["client"]


def test_earlier_test_cases_do_not_hold_back_the_next_run(db):
    esc = [
        ("", [("notify_ar_team", {"reason": "r", "summary": "s"})]),
        ("", [("submit_reply", {"reply_text": "Hello", "summary": "x"})]),
    ]
    run(db, model=ScriptedModel(script=esc), zoho=FakeZoho(), clients=[fake_client()], message="a")
    out = run(db, model=ScriptedModel(script=SUBMIT), zoho=FakeZoho(), clients=[fake_client()], message="b")
    assert out["suppressed"] is False and out["reply_text"] == "Thanks, noted."
