from app.intake.telerivet import TelerivetReader
from app.tools.check_viber import diagnose, render


class Http:
    def __init__(self, contacts=None, group=(200, {"id": "CG1", "name": "AR"}), fail=False):
        self.contacts, self.group, self.fail, self.urls = contacts or [], group, fail, []

    def get(self, url, **kw):
        self.urls.append(url)
        if self.fail:
            raise RuntimeError("boom")
        if "/groups/" in url:
            return Resp(*self.group)
        return Resp(200, {"data": self.contacts})


class Resp:
    def __init__(self, status, data):
        self.status_code, self.data = status, data

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"status {self.status_code}")

    def json(self):
        return self.data


def reader(http):
    return TelerivetReader("key", "PJ1", http=http)


def test_a_contact_in_the_ar_group_is_ours():
    r = diagnose(reader(Http([{"group_ids": ["CG1", "CG9"]}])), phone="639171234567", group_id="CG1")
    assert r["group_exists"] and r["contact_found"] and r["in_ar_group"] and r["group_ids"] == ["CG1", "CG9"]


def test_a_sales_only_contact_is_not_ours():
    r = diagnose(reader(Http([{"group_ids": ["CG9"]}])), phone="639171234567", group_id="CG1")
    assert r["contact_found"] and not r["in_ar_group"]


def test_an_unknown_phone_is_reported_as_not_found():
    r = diagnose(reader(Http([])), phone="639171234567", group_id="CG1")
    assert not r["contact_found"] and not r["in_ar_group"]


def test_a_wrong_group_id_is_called_out():
    r = diagnose(reader(Http([], group=(404, {}))), phone="639171234567", group_id="CGX")
    assert r["group_exists"] is False and "group" in render(r).lower()


def test_a_failing_lookup_is_shown_as_an_error_not_as_a_no():
    r = diagnose(reader(Http(fail=True)), phone="639171234567", group_id="CG1")
    assert r["error"] and "boom" in r["error"]


def test_it_only_ever_reads():
    http = Http([{"group_ids": ["CG1"]}])
    diagnose(reader(http), phone="639171234567", group_id="CG1")
    assert http.urls and all("/messages" not in u and "/send" not in u for u in http.urls)
