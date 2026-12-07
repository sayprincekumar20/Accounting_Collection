import httpx

from app.pipeline import client_folders
from app.pipeline.client_folders import COMPANY_DOCUMENTS, SUBFOLDERS, folder_name
from app.zoho.auth import ZohoTokenProvider
from app.zoho.workdrive import WorkDriveClient
from tests.fakes import JPEG, FakeZoho
from tests.test_collect import run


class FakeWD:
    """In-memory WorkDrive: folders = {id: {"name", "parent", "folder"}}."""
    def __init__(self):
        self.items, self.n, self.uploads = {}, 0, []

    def add(self, parent, name, folder=True):
        self.n += 1
        self.items[f"i{self.n}"] = {"name": name, "parent": parent, "folder": folder}
        return f"i{self.n}"

    def list_children(self, parent):
        return [{"id": k, "name": v["name"], "is_folder": v["folder"]}
                for k, v in self.items.items() if v["parent"] == parent]

    def create_folder(self, parent, name):
        return self.add(parent, name)

    def rename(self, file_id, name):
        self.items[file_id]["name"] = name

    def upload_file(self, parent, name, data):
        self.add(parent, name, folder=False)
        self.uploads.append((parent, name, data))


def test_folder_name_is_name_plus_customer_number():
    assert folder_name("GABRIEL FEDERICO", "RGFC-03069") == "GABRIEL FEDERICO (RGFC-03069)"
    assert (folder_name("(CAVITE WET MARKET) A/B: SHOP", "RGFC-1")
            == "(CAVITE WET MARKET) A-B- SHOP (RGFC-1)")
    assert folder_name("GABRIEL", None) is None and folder_name(None, "RGFC-1") is None


def test_creates_folder_tree_and_copies_files_once():
    wd = FakeWD()
    parent = "root"
    files = [("Mayors Permit (RGFC-03069).jpg", b"1", "s1"),
             ("BIR 2303 (RGFC-03069).pdf", b"2", "s2")]
    out = client_folders.sync_client_folder(wd, parent, "GABRIEL FEDERICO", "RGFC-03069", files)
    assert out["folder"] == "GABRIEL FEDERICO (RGFC-03069)"
    assert out["copied"] == ["Mayors Permit (RGFC-03069).jpg", "BIR 2303 (RGFC-03069).pdf"]
    client = next(k for k, v in wd.items.items() if v["parent"] == parent)
    names = sorted(v["name"] for v in wd.items.values() if v["parent"] == client)
    assert names == sorted(SUBFOLDERS)
    company = next(k for k, v in wd.items.items() if v["name"] == COMPANY_DOCUMENTS)
    assert {u[0] for u in wd.uploads} == {company}
    # a second check: same contents skipped; a renewed BIR 2303 (new content) is numbered
    before = {tuple(f) for f in out["files"]}
    out2 = client_folders.sync_client_folder(
        wd, parent, "GABRIEL FEDERICO", "RGFC-03069",
        files + [("BIR 2303 (RGFC-03069).pdf", b"3", "s3")], before)
    assert out2["copied"] == ["BIR 2303 (RGFC-03069) (2).pdf"]
    assert len(out2["already_there"]) == 2
    assert sum(1 for v in wd.items.values() if v["name"] == "GABRIEL FEDERICO (RGFC-03069)") == 1


def test_copy_deleted_from_workdrive_is_made_again():
    wd = FakeWD()
    f = [("BIR 2303 (RGFC-1).pdf", b"1", "s1")]
    out = client_folders.sync_client_folder(wd, "root", "A", "RGFC-1", f)
    wd.items = {k: v for k, v in wd.items.items() if v["folder"]}     # someone deleted the file
    out2 = client_folders.sync_client_folder(wd, "root", "A", "RGFC-1", f,
                                             {tuple(x) for x in out["files"]})
    assert out2["copied"] == ["BIR 2303 (RGFC-1).pdf"]


def test_drive_file_name_uses_detected_type_and_customer_number():
    n = client_folders.drive_file_name
    assert (n("MAYORS_PERMIT", "WAREEN MAYORS PERMIT.jpeg", "RGFC-00545")
            == "Mayors Permit (RGFC-00545).jpeg")
    assert n("BIR_2303", "scan.PDF", "RGFC-00545") == "BIR 2303 (RGFC-00545).pdf"
    assert n("OTHER", "IMG_0012.jpg", "RGFC-00545") == "IMG_0012 (RGFC-00545).jpg"
    assert n(None, "notes.docx", "RGFC-1") == "notes (RGFC-1).docx"


def test_no_customer_number_makes_no_folder():
    wd = FakeWD()
    out = client_folders.sync_client_folder(wd, "root", "GABRIEL", None, [("a.jpg", b"1", "s1")])
    assert out == {"skipped": "no Account name or Customer Number"} and not wd.items


def test_workdrive_client_calls(settings):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        if req.url.path.endswith("/oauth/v2/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        seen.append((req.method, req.url.path, req.url.query.decode()))
        if req.method == "GET":
            return httpx.Response(200, json={"data": [
                {"id": "f1", "attributes": {"name": "X", "type": "folder"}},
                {"id": "f2", "attributes": {"name": "a.pdf", "type": "file"}}]})
        if req.url.path.endswith("/upload"):
            return httpx.Response(200, json={"data": [{"attributes": {}}]})
        return httpx.Response(201, json={"data": {"id": "new1"}})

    http = httpx.Client(transport=httpx.MockTransport(handler))
    wd = WorkDriveClient(settings, ZohoTokenProvider(settings, http=http), http=http,
                         sleep=lambda _: None)
    assert wd.list_children("p") == [{"id": "f1", "name": "X", "is_folder": True},
                                     {"id": "f2", "name": "a.pdf", "is_folder": False}]
    assert wd.create_folder("p", "N") == "new1"
    wd.upload_file("p", "a.pdf", b"x")
    assert [s[:2] for s in seen] == [("GET", "/api/v1/files/p/files"), ("POST", "/api/v1/files"),
                                     ("POST", "/api/v1/upload")]


def _on(settings, **kw):
    return settings.model_copy(update={"workdrive_enabled": True,
                                       "workdrive_parent_folder_id": "root", **kw})


def test_readable_files_copied_after_reading_with_detected_type(db, settings, monkeypatch):
    from app.pipeline.drive_sync import sync_read_documents
    fake = FakeZoho()
    fake.attachments = [{"id": "187", "name": "WAREEN MAYORS PERMIT.jpg", "data": JPEG + b"a"}]
    wd = FakeWD()
    monkeypatch.setattr("app.zoho.factory.get_workdrive_client", lambda: wd)
    monkeypatch.setattr("app.pipeline.drive_sync._detected_type", lambda *_: "MAYORS_PERMIT")
    s = _on(settings)
    job, storage = run(db, s, fake)
    assert wd.uploads == []                       # nothing readable copied before reading
    sync_read_documents(db, job, s, storage, "v1")
    assert [u[1] for u in wd.uploads] == ["Mayors Permit (EXAMPLE-001).jpg"]
    assert any(v["name"] == "Example Market (EXAMPLE-001)" for v in wd.items.values())
    db.commit()
    sync_read_documents(db, job, s, storage, "v1")  # same check again: no second copy
    assert len(wd.uploads) == 1


def test_unreadable_attachment_copied_at_collect_under_own_name(db, settings, monkeypatch):
    fake = FakeZoho()
    fake.attachments = [{"id": "187", "name": "price list.xyz", "data": b"\x00\x01binary"}]
    wd = FakeWD()
    monkeypatch.setattr("app.zoho.factory.get_workdrive_client", lambda: wd)
    run(db, _on(settings), fake)
    assert [u[1] for u in wd.uploads] == ["price list (EXAMPLE-001).xyz"]


def test_workdrive_errors_become_a_warning(db, settings, monkeypatch):
    from app.pipeline.drive_sync import sync_read_documents

    class Boom:
        def list_children(self, *_):
            raise RuntimeError("scope missing")
    monkeypatch.setattr("app.zoho.factory.get_workdrive_client", lambda: Boom())
    fake = FakeZoho()
    fake.attachments = [{"id": "187", "name": "permit.jpg", "data": JPEG + b"a"}]
    s = _on(settings)
    job, storage = run(db, s, fake)
    sync_read_documents(db, job, s, storage, None)
    assert any(w["code"] == "WORKDRIVE_FAILED" for w in job.warnings)


def test_same_type_twice_in_one_check_is_numbered_and_exact_duplicates_skipped():
    wd = FakeWD()
    out = client_folders.sync_client_folder(wd, "root", "A", "RGFC-1", [
        ("Government ID (RGFC-1).jpg", b"1", "s1"), ("Government ID (RGFC-1).jpg", b"2", "s2"),
        ("Government ID (RGFC-1).jpg", b"2", "s2")])
    assert out["copied"] == ["Government ID (RGFC-1).jpg", "Government ID (RGFC-1) (2).jpg"]


def test_existing_client_folder_is_reused_and_missing_subfolders_are_created():
    wd = FakeWD()
    # made by hand earlier: other name spelling, only one subfolder (spacing differs)
    mine = wd.add("root", "Zoho Form Test (RGFC-00545)")
    company = wd.add(mine, "2.Company Documents")
    wd.add(company, "old.pdf", folder=False)
    out = client_folders.sync_client_folder(wd, "root", "ZOHO FORM TEST ACCOUNT", "RGFC-00545",
                                            [("old.pdf", b"1", "s1"), ("new.jpg", b"2", "s2")],
                                            {("old.pdf", "s1")})
    assert out["folder_id"] == mine and out["created"] is False
    assert out["copied"] == ["new.jpg"] and out["already_there"] == ["old.pdf"]
    subs = sorted(v["name"] for v in wd.items.values() if v["parent"] == mine)
    assert subs == ["1. Order Documents", "2.Company Documents", "3. Other Documents"]
    assert sum(1 for v in wd.items.values() if v["parent"] == "root") == 1


def test_old_plus_style_folder_is_renamed_not_duplicated():
    wd = FakeWD()
    old = wd.add("root", "ZOHO FORM TEST ACCOUNT+RGFC-00545")
    out = client_folders.sync_client_folder(wd, "root", "ZOHO FORM TEST ACCOUNT", "RGFC-00545", [])
    assert out["folder_id"] == old
    assert wd.items[old]["name"] == "ZOHO FORM TEST ACCOUNT (RGFC-00545)"


def test_new_folder_uses_name_and_number_in_brackets():
    wd = FakeWD()
    out = client_folders.sync_client_folder(wd, "root", "ZOHO FORM TEST ACCOUNT", "RGFC-00545", [])
    assert out["created"] is True and out["folder"] == "ZOHO FORM TEST ACCOUNT (RGFC-00545)"


def test_old_orders_documents_subfolder_is_renamed():
    wd = FakeWD()
    mine = wd.add("root", "ZOHO FORM TEST ACCOUNT (RGFC-00545)")
    orders = wd.add(mine, "1. Orders Documents")
    client_folders.sync_client_folder(wd, "root", "ZOHO FORM TEST ACCOUNT", "RGFC-00545", [])
    assert wd.items[orders]["name"] == "1. Order Documents"
    subs = sorted(v["name"] for v in wd.items.values() if v["parent"] == mine)
    assert subs == ["1. Order Documents", "2. Company Documents", "3. Other Documents"]


def test_batch_checks_also_copy_unless_switched_off(db, settings, monkeypatch):
    from types import SimpleNamespace

    from app.pipeline.drive_sync import wanted
    batch = SimpleNamespace(source="batch")
    assert wanted(_on(settings), batch) is True
    assert wanted(_on(settings, workdrive_in_batches=False), batch) is False
    assert wanted(_on(settings, workdrive_in_batches=False), SimpleNamespace(source="crm_button"))


def _wd_client(settings, handler, **kw):
    http = httpx.Client(transport=httpx.MockTransport(handler))
    slept = []
    wd = WorkDriveClient(settings, ZohoTokenProvider(settings, http=http), http=http,
                         sleep=slept.append, rand=lambda: 0.5, **kw)
    return wd, slept


def _token_or(handler):
    def h(req):
        if req.url.path.endswith("/oauth/v2/token"):
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return handler(req)
    return h


def test_f7008_is_retried_with_backoff_and_counted(settings):
    calls = {"n": 0}

    def handler(req):
        calls["n"] += 1
        if calls["n"] <= 2:   # WorkDrive throttles with HTTP 400 + F7008, not only 429
            return httpx.Response(400, json={"errors": [{"id": "F7008",
                                  "title": "Request rate limit exceeded."}]})
        return httpx.Response(200, json={"data": []})

    wd, slept = _wd_client(settings, _token_or(handler))
    assert wd.list_children("p") == []
    assert wd.stats["throttled"] == 2 and wd.stats["retries"] == 2 and wd.stats["calls"] == 3
    assert slept == [1.5, 3.0]          # 2s and 4s base, equal jitter at 0.5


def test_f7008_gives_up_after_max_retries(settings):
    from app.zoho.errors import ZohoTransientError
    s = settings.model_copy(update={"workdrive_max_retries": 2})
    wd, _ = _wd_client(s, _token_or(lambda r: httpx.Response(
        400, json={"errors": [{"id": "F7008"}]})))
    import pytest
    with pytest.raises(ZohoTransientError):
        wd.list_children("p")
    assert wd.stats["throttled"] == 3


def test_other_4xx_is_not_retried(settings):
    from app.zoho.errors import ZohoAPIError
    wd, slept = _wd_client(settings, _token_or(lambda r: httpx.Response(
        404, json={"errors": [{"id": "R002"}]})))
    import pytest
    with pytest.raises(ZohoAPIError):
        wd.list_children("p")
    assert slept == []


def test_rate_limiter_paces_calls():
    from app.services.throttle import RateLimiter
    now = {"t": 1000.0}
    slept = []

    def sleep(s):
        slept.append(s)
        now["t"] += s
    rl = RateLimiter("x", 120, sleep=sleep, clock=lambda: now["t"])   # 2 per second
    for _ in range(3):
        rl.acquire()
    assert len(slept) == 1 and 0.9 < slept[0] <= 1.01


def test_semaphore_local_fallback_limits_holders():
    from app.services.throttle import Semaphore
    sem = Semaphore("y", 1)
    with sem.hold():
        assert sem._local.acquire(blocking=False) is False
    assert sem._local.acquire(blocking=False) is True
