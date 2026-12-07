from datetime import UTC, datetime, timedelta

from app.db.models import JobStatus, VerificationJob
from app.services import jobs, liveness

ACC = "5906238000000000001"


def _job(db, status=JobStatus.READING, idle_min=15, **kw):
    t = datetime.now(UTC) - timedelta(minutes=idle_min)
    j = VerificationJob(account_id=kw.pop("account_id", ACC), status=status, created_at=t,
                        updated_at=t, heartbeat_at=t, **kw)
    db.add(j)
    db.commit()
    return j


def _recover(db, settings, now=None):
    queued = []
    out = jobs.recover_jobs(db, lambda stage, jid: queued.append((stage, jid)), now=now,
                            settings=settings)
    return out, queued


def test_job_lock_stops_a_second_delivery():
    with liveness.job_lock("j1") as first:
        assert first is True
        with liveness.job_lock("j1") as second:
            assert second is False
        assert liveness.is_locked("j1")
    assert not liveness.is_locked("j1")
    with liveness.job_lock("j1") as again:
        assert again is True


def test_no_redis_means_no_lock_but_work_goes_on():
    liveness.use_redis(None)
    with liveness.job_lock("j2") as mine:
        assert mine is True
    assert liveness.is_locked("j2") is False


def test_idle_job_is_requeued_at_its_step(db, settings):
    j = _job(db, JobStatus.READING)
    out, queued = _recover(db, settings)
    assert out["requeued"] == 1 and queued == [("read", str(j.id))]
    db.refresh(j)
    assert j.recoveries == 1 and j.status == JobStatus.READING


def test_job_with_recent_progress_is_left_alone(db, settings):
    _job(db, JobStatus.EXTRACTING, idle_min=3)
    out, queued = _recover(db, settings)
    assert queued == [] and out["requeued"] == 0


def test_job_held_by_a_worker_is_never_requeued(db, settings):
    j = _job(db, JobStatus.EXTRACTING, idle_min=60)
    with liveness.job_lock(j.id):
        out, queued = _recover(db, settings)
    assert queued == [] and out["busy"] == 1
    db.refresh(j)
    assert j.status == JobStatus.EXTRACTING


def test_after_max_recoveries_the_job_is_closed(db, settings):
    j = _job(db, JobStatus.COLLECTED, recoveries=3)
    out, queued = _recover(db, settings)
    db.refresh(j)
    assert queued == [] and out["failed"] == 1
    assert j.status == JobStatus.FAILED and "recovery attempt" in j.error


def test_not_requeued_while_tasks_wait_in_the_queue(db, settings, _fake_redis):
    _fake_redis.lists["verification"] = ["task"]
    _job(db, JobStatus.QUEUED)
    out, queued = _recover(db, settings)
    assert queued == [] and out["waiting"] == 1


def test_stages_cover_every_active_status():
    from app.db.models import ACTIVE_JOB_STATUSES
    assert set(ACTIVE_JOB_STATUSES) <= set(jobs.STAGE_OF)


def test_heartbeat_counts_as_progress(db, settings):
    j = _job(db, JobStatus.READING, idle_min=60)
    liveness.beat(db, j)
    db.commit()
    out, queued = _recover(db, settings)
    assert queued == []


def test_duplicate_task_delivery_is_skipped(db, settings, monkeypatch):
    from app.workers import tasks
    j = _job(db, JobStatus.COLLECTED, idle_min=0)
    with liveness.job_lock(j.id):
        assert tasks.read_documents.run(str(j.id)) == "busy"


# ---------------------------------------------------------------- alerts
class Mail:
    def __init__(self):
        self.sent = []

    def send(self, to, cc, subject, text, html):
        self.sent.append((to, subject, text))
        return True


def _batch(db, statuses, completed=False):
    from app.db.models import BatchItem, BatchRun
    b = BatchRun(number=7, channel="General Trade - Traders", size=len(statuses),
                 status="Completed" if completed else "Running",
                 completed_at=datetime.now(UTC) if completed else None)
    db.add(b)
    db.flush()
    for i, st in enumerate(statuses):
        db.add(BatchItem(batch_id=b.id, position=i, account_id=f"a{i}", status=st))
    db.commit()
    return b


def test_batch_failure_rate_alert_is_sent_once(db, settings):
    from app.services import alerts
    s = settings.model_copy(update={"alert_emails": "ops@example.com"})
    _batch(db, ["Failed", "Failed", "Done", "Done", "Done", "Checking"])
    mail = Mail()
    assert alerts.batch_alerts(db, s, mail) == 1
    assert "2 of 5 checks failed" in mail.sent[0][1] and mail.sent[0][0] == ["ops@example.com"]
    assert alerts.batch_alerts(db, s, mail) == 0          # once per batch


def test_completed_batch_sends_nothing_by_default(db, settings):
    from app.services import alerts
    s = settings.model_copy(update={"alert_emails": "ops@example.com"})
    _batch(db, ["Done"] * 9 + ["Failed"], completed=True)
    mail = Mail()
    assert alerts.batch_alerts(db, s, mail) == 0 and mail.sent == []


def test_low_failure_rate_no_alert_and_optional_completion_summary(db, settings):
    from app.services import alerts
    s = settings.model_copy(update={"alert_emails": "ops@example.com",
                                    "alert_batch_completed": True})
    _batch(db, ["Done"] * 9 + ["Failed"], completed=True)
    mail = Mail()
    alerts.batch_alerts(db, s, mail)
    assert [m[1] for m in mail.sent] == ["[Document Verification] Batch 7 (General Trade - "
                                         "Traders) completed"]
    assert "Done: 9" in mail.sent[0][2]


def test_no_recipients_still_logs_and_marks(db, settings):
    from app.services import alerts
    mail = Mail()
    assert alerts.send(db, settings, "k1", "subject", "text", mail) is False
    assert mail.sent == []


def test_many_failed_jobs_in_an_hour_alert(db, settings):
    from app.services import alerts
    s = settings.model_copy(update={"alert_emails": "ops@example.com"})
    for i in range(5):
        db.add(VerificationJob(account_id=f"x{i}", status=JobStatus.FAILED, error="Zoho down",
                               completed_at=datetime.now(UTC)))
    db.commit()
    mail = Mail()
    assert alerts.failed_jobs_alert(db, s, mail) is True
    assert alerts.failed_jobs_alert(db, s, mail) is False   # once per hour


def test_service_down_and_back_alerts(settings):
    from app.services import alerts
    s = settings.model_copy(update={"alert_emails": "ops@example.com"})
    mail = Mail()
    assert alerts.watch_service("scheduler", "Scheduler", s, mail) == "unknown"   # never seen
    liveness.service_beat("scheduler")
    later = datetime.now(UTC) + timedelta(minutes=30)
    assert alerts.watch_service("scheduler", "Scheduler", s, mail, now=later) == "down"
    assert alerts.watch_service("scheduler", "Scheduler", s, mail, now=later) == "down"
    assert len(mail.sent) == 1 and "not running" in mail.sent[0][1]
    liveness.service_beat("scheduler")
    assert alerts.watch_service("scheduler", "Scheduler", s, mail) == "back"
    assert "running again" in mail.sent[1][1]


# ---------------------------------------------------------------- execution logs
def _log(db, **kw):
    from app.db.models import ExecutionLog
    row = ExecutionLog(level=kw.pop("level", "INFO"), component=kw.pop("component", "worker"),
                       logger="app.x", message=kw.pop("message", "m"), **kw)
    db.add(row)
    db.commit()
    return row


def test_log_search_filters_and_pages(db):
    from app.services import exec_logs
    for i in range(5):
        _log(db, message=f"read {i}", job_id="j1")
    _log(db, level="ERROR", message="boom", job_id="j2", component="scheduler")
    out = exec_logs.search(db, limit=3)
    assert len(out["items"]) == 3 and out["next_before_id"]
    more = exec_logs.search(db, limit=3, before_id=out["next_before_id"])
    assert len(more["items"]) == 3 and more["next_before_id"] is None
    assert [r["message"] for r in exec_logs.search(db, min_level="WARNING")["items"]] == ["boom"]
    assert len(exec_logs.search(db, job_id="j1")["items"]) == 5
    assert exec_logs.search(db, q="boom", component="scheduler")["items"][0]["level"] == "ERROR"


def test_db_log_handler_writes_rows(db, monkeypatch):
    import logging

    from sqlalchemy.orm import sessionmaker

    from app.db.models import ExecutionLog
    from app.logging import DatabaseLogHandler
    maker = sessionmaker(bind=db.get_bind())
    monkeypatch.setattr("app.db.session.get_sessionmaker", lambda: maker)
    h = DatabaseLogHandler("worker", flush_seconds=60)
    lg = logging.getLogger("app.test_db_handler")
    lg.addHandler(h)
    lg.setLevel(logging.INFO)
    lg.warning("TIN 123-456-789-000 failed", extra={"job_id": "j9", "event": "X"})
    logging.getLogger("other.lib").addHandler(h)
    logging.getLogger("other.lib").warning("ignored")
    h.flush_now()
    rows = db.query(ExecutionLog).all()
    assert len(rows) == 1 and rows[0].job_id == "j9" and rows[0].event == "X"
    assert "123-456-789" not in rows[0].message and rows[0].component == "worker"
    lg.removeHandler(h)


def test_health_and_purge(db, settings):
    from app.services import exec_logs
    liveness.service_beat("worker", "1 worker(s)")
    _job(db, JobStatus.READING, idle_min=30)
    old = _log(db, message="old")
    old.created_at = datetime.now(UTC) - timedelta(days=100)
    db.commit()
    h = exec_logs.health(db, settings)
    assert h["services"]["worker"]["ok"] and not h["services"]["scheduler"]["ok"]
    assert h["active_jobs"] == 1 and h["stuck_jobs"] == 1
    assert exec_logs.purge_old(db, 90) == 1


def test_logs_api(db):
    from fastapi.testclient import TestClient

    from app.db.session import get_db
    from app.main import create_app
    _log(db, message="hello", job_id="j1")
    app = create_app()
    app.dependency_overrides[get_db] = lambda: db
    c = TestClient(app)
    assert c.get("/v1/logs").status_code == 401
    r = c.get("/v1/logs", params={"job_id": "j1"}, headers={"X-API-Key": "test-key"})
    assert r.status_code == 200 and r.json()["items"][0]["message"] == "hello"
    h = c.get("/v1/logs/health", headers={"X-API-Key": "test-key"})
    assert h.status_code == 200 and "services" in h.json()


def test_record_event_is_logged_for_the_logs_tab(db, caplog):
    import logging

    from app.services.audit import record_event
    with caplog.at_level(logging.INFO, logger="app.events"):
        record_event(db, "JOB_FAILED", "Zoho down", None, {"batch_id": "b1"})
    rec = caplog.records[-1]
    assert rec.levelname == "WARNING" and rec.event == "JOB_FAILED" and rec.batch_id == "b1"


def test_collect_rerun_replaces_earlier_file_rows(db, settings):
    from tests.fakes import JPEG, FakeZoho
    from tests.test_collect import run
    fake = FakeZoho()
    fake.attachments = [{"id": "187", "name": "permit.jpg", "data": JPEG + b"a"}]
    job, storage = run(db, settings, fake)
    n = len(job.documents)
    from app.pipeline.collect import collect_job
    from app.zoho.auth import ZohoTokenProvider
    from app.zoho.client import ZohoClient
    http = fake.http()
    client = ZohoClient(settings, ZohoTokenProvider(settings, http=http), http=http,
                        sleep=lambda _: None)
    job.status = JobStatus.COLLECTING                     # as if interrupted and retried
    db.commit()
    collect_job(db, job, client, storage, settings)
    db.refresh(job)
    assert len(job.documents) == n
