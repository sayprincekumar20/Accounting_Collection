import httpx

from app.pipeline import client_folders
from app.pipeline.client_folders import COMPANY_DOCUMENTS, SUBFOLDERS, folder_name
from app.zoho.auth import ZohoTokenProvider
from app.zoho.workdrive import WorkDriveClient
from tests.fakes import ACCOUNT_ID, JPEG, FakeZoho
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
    assert folder_name("(CAVITE WET MARKET) A/B: SHOP", "RGFC-1") == "(CAVITE WET MARKET) A-B- SHOP (RGFC-1)"
    assert folder_name("GABRIEL", None) is None and folder_name(None, "RGFC-1") is None


def test_creates_folder_tree_and_copies_attachments_once():
    wd = FakeWD()
    parent = "root"
    out = client_folders.sync_client_folder(wd, parent, "GABRIEL FEDERICO", "RGFC-03069",
                                            [("permit.jpg", b"1"), ("bir.pdf", b"2")])
    assert out["folder"] == "GABRIEL FEDERICO (RGFC-03069)" and out["copied"] == ["permit.jpg", "bir.pdf"]
    client = next(k for k, v in wd.items.items() if v["parent"] == parent)
    names = sorted(v["name"] for v in wd.items.values() if v["parent"] == client)
    assert names == sorted(SUBFOLDERS)
    company = next(k for k, v in wd.items.items() if v["name"] == COMPANY_DOCUMENTS)
    assert {u[0] for u in wd.uploads} == {company}
    # a second run: nothing duplicated, new file added
    out2 = client_folders.sync_client_folder(wd, parent, "GABRIEL FEDERICO", "RGFC-03069",
                                             [("permit.jpg", b"1"), ("new.png", b"3")])
    assert out2["copied"] == ["new.png"] and out2["already_there"] == ["permit.jpg"]
    assert sum(1 for v in wd.items.values() if v["name"] == "GABRIEL FEDERICO (RGFC-03069)") == 1


def test_no_customer_number_makes_no_folder():
    wd = FakeWD()
    out = client_folders.sync_client_folder(wd, "root", "GABRIEL", None, [("a.jpg", b"1")])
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


def test_collect_copies_attachments_and_survives_workdrive_errors(db, settings, monkeypatch):
    fake = FakeZoho()
    fake.attachments = [{"id": "187", "name": "permit.jpg", "data": JPEG + b"a"}]
    wd = FakeWD()
    monkeypatch.setattr("app.zoho.factory.get_workdrive_client", lambda: wd)
    s = settings.model_copy(update={"workdrive_enabled": True,
                                    "workdrive_parent_folder_id": "root"})
    job, _ = run(db, s, fake)
    assert [u[1] for u in wd.uploads] == ["permit.jpg"]
    assert any(v["name"] == "Example Market (EXAMPLE-001)" for v in wd.items.values())


def test_collect_survives_workdrive_errors(db, settings, monkeypatch):
    class Boom:
        def list_children(self, *_):
            raise RuntimeError("scope missing")
    monkeypatch.setattr("app.zoho.factory.get_workdrive_client", lambda: Boom())
    s = settings.model_copy(update={"workdrive_enabled": True,
                                    "workdrive_parent_folder_id": "root"})
    fake = FakeZoho()
    fake.attachments = [{"id": "187", "name": "permit.jpg", "data": JPEG + b"a"}]
    job2, _ = run(db, s, fake)
    assert any(w["code"] == "WORKDRIVE_FAILED" for w in job2.warnings)


def test_two_attachments_with_the_same_name_are_both_kept():
    wd = FakeWD()
    out = client_folders.sync_client_folder(wd, "root", "A", "RGFC-1", [
        ("scan.jpg", b"1"), ("scan.jpg", b"2"), ("scan.jpg", b"2"), ("scan", b"3")])
    assert out["copied"] == ["scan.jpg", "scan (2).jpg", "scan"]


def test_existing_client_folder_is_reused_and_missing_subfolders_are_created():
    wd = FakeWD()
    # made by hand earlier: other name spelling, only one subfolder (spacing differs)
    mine = wd.add("root", "Zoho Form Test (RGFC-00545)")
    company = wd.add(mine, "2.Company Documents")
    wd.add(company, "old.pdf", folder=False)
    out = client_folders.sync_client_folder(wd, "root", "ZOHO FORM TEST ACCOUNT", "RGFC-00545",
                                            [("old.pdf", b"1"), ("new.jpg", b"2")])
    assert out["folder_id"] == mine and out["created"] is False
    assert out["copied"] == ["new.jpg"] and out["already_there"] == ["old.pdf"]
    subs = sorted(v["name"] for v in wd.items.values() if v["parent"] == mine)
    assert subs == ["1. Order Documents", "2.Company Documents", "3. Other Documents"]
    assert sum(1 for v in wd.items.values() if v["parent"] == "root") == 1


def test_old_plus_style_folder_is_renamed_not_duplicated():
    wd = FakeWD()
    old = wd.add("root", "ZOHO FORM TEST ACCOUNT+RGFC-00545")
    out = client_folders.sync_client_folder(wd, "root", "ZOHO FORM TEST ACCOUNT", "RGFC-00545", [])
    assert out["folder_id"] == old and wd.items[old]["name"] == "ZOHO FORM TEST ACCOUNT (RGFC-00545)"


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


def test_batch_checks_also_make_the_folder_unless_switched_off(db, settings, monkeypatch):
    from app.db.models import VerificationJob
    wd = FakeWD()
    monkeypatch.setattr("app.zoho.factory.get_workdrive_client", lambda: wd)
    real_add = db.add

    def as_batch(obj):
        if isinstance(obj, VerificationJob):
            obj.source = "batch"
        return real_add(obj)
    monkeypatch.setattr(db, "add", as_batch)
    fake = FakeZoho()
    fake.attachments = [{"id": "187", "name": "permit.jpg", "data": JPEG + b"a"}]
    s = settings.model_copy(update={"workdrive_enabled": True,
                                    "workdrive_parent_folder_id": "root"})
    job, _ = run(db, s, fake)
    assert job.source == "batch" and [u[1] for u in wd.uploads] == ["permit.jpg"]
