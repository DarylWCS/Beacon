"""Reading entity sets through the app: paging, tokens, $count, tenancy, the window rule."""
from urllib.parse import parse_qs, urlparse

from fastapi.testclient import TestClient

from catalog import EntitySet, Model, Prop
from config import Config
from main import create_app
from settings import Settings
from tests.fakes import KEY, FakeRegistry, Result, basic, client_row

AUTH = basic("powerbi", KEY)


def _model():
    item = EntitySet("dv_item", "dimension", [
        Prop("tenant_id", "UInt16", "Edm.Int32", False),
        Prop("item_code", "String", "Edm.String", False),
        Prop("value", "Decimal(15, 5)", "Edm.Decimal", False, 15, 5)], key=["tenant_id", "item_code"])
    task = EntitySet("rv_scwt_task", "detail", [
        Prop("tenant_id", "UInt16", "Edm.Int32", False),
        Prop("task_id", "Int32", "Edm.Int32", False),
        Prop("create_date", "Date", "Edm.Date", False)], key=["tenant_id", "task_id"],
        date_column="create_date")
    door = EntitySet("rv_scwt_door", "detail", [
        Prop("tenant_id", "UInt16", "Edm.Int32", False),
        Prop("door", "String", "Edm.String", False)], key=["tenant_id", "door"])
    return Model("ct_reporting", {"dv_item": item, "rv_scwt_task": task, "rv_scwt_door": door}, [], None)


class Catalog:
    def model(self, db):
        return _model()

    def health(self):
        return {"entity_sets": 2, "last_catalog_refresh": None, "skipped": []}


class PagingCh:
    """Serves dv_item rows i1..i5 (sorted), honouring LIMIT and a keyset on item_code."""
    available = True
    ITEMS = [f"i{n}" for n in range(1, 6)]

    def __init__(self):
        self.queries = []

    def query(self, sql, params=None):
        self.queries.append((sql, params or {}))
        if sql.startswith("SELECT count()"):
            return Result(["c"], [(len(self.ITEMS),)])
        items = self.ITEMS
        if "k1" in (params or {}):
            items = [i for i in items if i > params["k1"]]
        limit = int(sql.rsplit("LIMIT ", 1)[1].split()[0])
        return Result([], [(1, i, 1.5, "1", i) for i in items[:limit]])

    def ping(self):
        return True

    def describe_target(self):
        return None


def client(scopes=("odata:measures", "odata:detail:*"), tenant=1, page=2, ch=None):
    s = Settings(Config())
    s.load({"tenant_id": tenant, "tenant_problem": None if tenant else "no OData connection designated",
            "views": [], "measures": []})
    app = create_app(Config(), registry=FakeRegistry(client_row(scopes=list(scopes), odata_page_size=page)),
                     settings=s, catalog=Catalog(), ch=ch or PagingCh())
    return TestClient(app), app


def test_pages_follow_next_link_to_the_end():
    c, app = client()
    seen, url, pages = [], "/odata/v1/dv_item", 0
    while url:
        r = c.get(url, headers=AUTH)
        assert r.status_code == 200, r.text
        body = r.json()
        seen += [v["item_code"] for v in body["value"]]
        url = body.get("@odata.nextLink")
        if url:
            assert url.startswith("http://testserver/odata/v1/dv_item?")
            url = url.replace("http://testserver", "")
        pages += 1
    assert seen == PagingCh.ITEMS and pages == 3
    assert body["@odata.context"] == "http://testserver/odata/v1/$metadata#dv_item"
    assert r.headers["content-type"].startswith("application/json;odata.metadata=minimal")


def test_values_are_typed():
    c, _ = client(page=10)
    v = c.get("/odata/v1/dv_item", headers=AUTH).json()["value"][0]
    assert v == {"tenant_id": 1, "item_code": "i1", "value": 1.5}


def test_tenant_guard_bound():
    ch = PagingCh()
    c, _ = client(ch=ch)
    c.get("/odata/v1/dv_item", headers=AUTH)
    sql, params = ch.queries[0]
    assert "WHERE `tenant_id` = %(tenant)s" in sql and params["tenant"] == 1


def test_top_spans_pages_and_stops():
    c, _ = client()
    r = c.get("/odata/v1/dv_item?$top=3", headers=AUTH).json()
    assert len(r["value"]) == 2 and "@odata.nextLink" in r
    nxt = c.get(r["@odata.nextLink"].replace("http://testserver", ""), headers=AUTH).json()
    assert [v["item_code"] for v in nxt["value"]] == ["i3"] and "@odata.nextLink" not in nxt


def test_tampered_and_replayed_tokens():
    c, _ = client()
    link = c.get("/odata/v1/dv_item", headers=AUTH).json()["@odata.nextLink"]
    token = parse_qs(urlparse(link).query)["$skiptoken"][0]
    bad = c.get(f"/odata/v1/dv_item?$skiptoken={token[:-2]}AA", headers=AUTH)
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "bad_token"
    replay = c.get(f"/odata/v1/dv_item?$select=item_code&$skiptoken={token}", headers=AUTH)
    assert replay.status_code == 400 and replay.json()["error"]["code"] == "bad_token"


def test_count():
    c, _ = client()
    body = c.get("/odata/v1/dv_item?$count=true", headers=AUTH).json()
    assert body["@odata.count"] == 5
    r = c.get("/odata/v1/dv_item/$count", headers=AUTH)
    assert r.status_code == 200 and r.text == "5"


def test_prefer_maxpagesize():
    c, _ = client(page=10)
    r = c.get("/odata/v1/dv_item", headers={**AUTH, "Prefer": "odata.maxpagesize=1"})
    assert len(r.json()["value"]) == 1 and r.headers["Preference-Applied"] == "odata.maxpagesize=1"


def test_detail_set_window_rule_and_preview():
    c, _ = client(ch=type("Ch", (PagingCh,), {"ITEMS": []})())
    r = c.get("/odata/v1/rv_scwt_task", headers=AUTH)
    assert r.status_code == 400 and r.json()["error"]["code"] == "window_required"
    assert "create_date" in r.json()["error"]["message"]
    assert c.get("/odata/v1/rv_scwt_task?$top=100", headers=AUTH).status_code == 200   # navigator preview
    assert c.get("/odata/v1/rv_scwt_task?$top=1001", headers=AUTH).status_code == 400
    assert c.get("/odata/v1/rv_scwt_task/$count", headers=AUTH).status_code == 400


def test_scope_404_501_405_503():
    c, _ = client(scopes=("odata:dimensions",))
    r = c.get("/odata/v1/rv_scwt_task?$top=5", headers=AUTH)
    assert r.status_code == 403 and "odata:detail:rv_scwt_task" in r.json()["error"]["message"]
    assert c.get("/odata/v1/nope", headers=AUTH).status_code == 404
    assert c.get("/odata/v1/dv_item('x')", headers=AUTH).status_code == 501
    assert c.get("/odata/v1/dv_item?$expand=x", headers=AUTH).status_code == 501
    assert c.post("/odata/v1/dv_item", headers=AUTH).status_code == 405
    assert c.post("/odata/v1/$batch", headers=AUTH).status_code == 501
    c2, _ = client(tenant=None)
    r = c2.get("/odata/v1/dv_item", headers=AUTH)
    assert r.status_code == 503 and r.json()["error"]["code"] == "tenant_unset"
    assert c2.get("/odata/v1/", headers=AUTH).status_code == 200      # documents still answer


def test_query_failure_is_504():
    class Broken(PagingCh):
        def query(self, sql, params=None):
            raise RuntimeError("Code: 241. Memory limit exceeded")
    c, _ = client(ch=Broken())
    r = c.get("/odata/v1/dv_item", headers=AUTH)
    assert r.status_code == 504 and "Memory limit" in r.json()["error"]["message"]


def test_audit_state_set():
    rows = []

    class Rec:
        def record(self, e):
            rows.append(e)

        def stats(self):
            return {}
    s = Settings(Config())
    s.load({"tenant_id": 1, "views": [], "measures": []})
    app = create_app(Config(), registry=FakeRegistry(client_row(odata_page_size=10)), settings=s,
                     catalog=Catalog(), ch=PagingCh(), audit=Rec())
    TestClient(app).get("/odata/v1/dv_item", headers=AUTH)
    assert rows[0]["dataset"] == "dv_item" and rows[0]["rows_returned"] == 5
    assert rows[0]["query_text"].startswith("SELECT `tenant_id`")


def test_window_through_the_app():
    ch = type("Ch", (PagingCh,), {"ITEMS": []})()
    c, _ = client(ch=ch)
    ok = "create_date ge 2026-09-01 and create_date lt 2026-10-01"
    r = c.get(f"/odata/v1/rv_scwt_task?$filter={ok}", headers=AUTH)
    assert r.status_code == 200, r.text
    sql, params = ch.queries[-1]
    assert "(`create_date` >= toDate(%(p1)s)) AND (`create_date` < toDate(%(p2)s))" in sql
    assert params["p1"] == "2026-09-01" and params["tenant"] == 1
    assert c.get(f"/odata/v1/rv_scwt_task/$count?$filter={ok}", headers=AUTH).status_code == 200
    wide = c.get("/odata/v1/rv_scwt_task?$filter=create_date ge 2026-01-01 and create_date le 2026-04-03",
                 headers=AUTH)
    assert wide.status_code == 400 and wide.json()["error"]["code"] == "window_too_wide"
    assert "93" in wide.json()["error"]["message"] and "92" in wide.json()["error"]["message"]
    one = c.get("/odata/v1/rv_scwt_task?$filter=create_date ge 2026-01-01", headers=AUTH)
    assert one.json()["error"]["code"] == "window_required"
    bad = c.get("/odata/v1/dv_item?$filter=nope eq 1", headers=AUTH)
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "bad_filter"


def test_detail_set_without_date_column_is_read_whole():
    c, _ = client(ch=type("Ch", (PagingCh,), {"ITEMS": []})())
    assert c.get("/odata/v1/rv_scwt_door", headers=AUTH).status_code == 200
    assert c.get("/odata/v1/rv_scwt_door/$count", headers=AUTH).status_code == 200
