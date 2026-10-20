"""ct-odata's settings in ct-api: odata_views, the OData connection, /odata/resolved and
/odata/check (docs/superpowers/plans/2026-10-19-control-tower-odata-api.md, Task 2)."""
import pytest

from app.clickhouse import get_ch_query
from app.main import app
from app.metrics.ddl import group_columns
from app.metrics.definition import normalise_breakdowns
from app.models.accumulator import Accumulator
from app.models.tenant import Tenant, TenantReader
from app.odata import seed
from app.odata.check import ALERT_ID

INTERNAL = {"X-Internal-Token": "tok123"}


@pytest.fixture(autouse=True)
def _keys(monkeypatch):
    # Mutate the settings singleton in place, as test_connections_resolved.py explains.
    import importlib

    from cryptography.fernet import Fernet

    from app import crypto
    from app.config import settings
    monkeypatch.setattr(settings, "internal_token", "tok123")
    monkeypatch.setattr(settings, "secret_key", Fernet.generate_key().decode())
    importlib.reload(crypto)


def fake_ch(date_cols: dict[str, list[str]]):
    def ch(sql, params=None):
        if sql == seed.VIEWS_SQL:
            return [(v,) for v in sorted(date_cols)]
        if sql == seed.DATE_COLUMNS_SQL:
            return [(v, c) for v, cols in sorted(date_cols.items()) for c in cols]
        if sql == seed.ROWS_SQL:
            return [(v, 1000 * (i + 1)) for i, v in enumerate(sorted(date_cols)) if v.startswith("rv_")]
        raise AssertionError(sql)
    return ch


# ------------------------------------------------------------------ odata_views CRUD

@pytest.mark.parametrize("view,body,reason", [
    ("kv_x", {"kind": "dimension", "key_columns": ["a"]}, "not an rv_ or dv_"),
    ("dv_x", {"kind": "cube", "key_columns": ["a"]}, "kind must be"),
    ("rv_x", {"kind": "fact", "date_column": "d"}, "always kind 'detail'"),
    ("dv_x", {"kind": "dimension", "date_column": "d", "key_columns": ["a"]}, "has no date column"),
    ("dv_x", {"kind": "fact", "key_columns": ["a"]}, "needs the date column"),
    ("dv_x", {"kind": "dimension"}, "needs key_columns"),
    ("dv_x", {"kind": "dimension", "key_columns": ["a; drop"]}, "not a column name"),
    ("rv_x", {"kind": "detail", "date_column": "d", "key_columns": []}, "at least one column"),
])
async def test_view_rules(client, view, body, reason):
    r = await client.put(f"/api/v1/odata/views/{view}", json=body)
    assert r.status_code == 422 and reason in r.json()["detail"], r.text


async def test_detail_view_may_be_read_whole(client):
    """An rv_ reference table has no business date: enabled without one, it is read whole.
    A dv_ fact view is always windowed (spec D8, amended 20 Oct 2026)."""
    r = await client.put("/api/v1/odata/views/rv_scwt_door", json={"kind": "detail", "enabled": True})
    assert r.status_code == 200 and r.json()["date_column"] is None and r.json()["enabled"] is True
    r = await client.put("/api/v1/odata/views/dv_x", json={"kind": "fact", "key_columns": ["a"], "enabled": True})
    assert r.status_code == 422 and "fact view needs the date column" in r.json()["detail"]


async def test_view_crud(client):
    body = {"kind": "detail", "date_column": "create_date", "enabled": True}
    assert (await client.put("/api/v1/odata/views/rv_scwt_task", json=body)).status_code == 200
    # a disabled detail view may wait for its date column
    assert (await client.put("/api/v1/odata/views/rv_vendor",
                             json={"kind": "detail", "enabled": False})).status_code == 200
    rows = (await client.get("/api/v1/odata/views")).json()
    assert [r["view"] for r in rows] == ["rv_scwt_task", "rv_vendor"]
    got = (await client.get("/api/v1/odata/views/rv_scwt_task")).json()
    assert got["date_column"] == "create_date" and got["key_columns"] is None
    assert (await client.delete("/api/v1/odata/views/rv_scwt_task")).status_code == 204
    assert (await client.get("/api/v1/odata/views/rv_scwt_task")).status_code == 404


# ------------------------------------------------------------------ seeds

async def test_dimension_seed_is_insert_only(client, db_session):
    assert await seed.seed_dimension_views(db_session) == len(seed.DV_SEED)
    await client.put("/api/v1/odata/views/dv_task",
                     json={"kind": "fact", "date_column": "completed_ts", "key_columns": ["task_id"]})
    assert await seed.seed_dimension_views(db_session) == 0
    assert (await client.get("/api/v1/odata/views/dv_task")).json()["date_column"] == "completed_ts"
    line = (await client.get("/api/v1/odata/views/dv_assignment_line")).json()
    assert line["enabled"] is True                       # its duplicate rows were fixed 19 Oct


def test_seed_rows_follow_the_rules():
    from app.schemas.odata import OdataViewIn, check_view_row
    for view, kind, date_column, keys, enabled in seed.DV_SEED:
        check_view_row(view, OdataViewIn(kind=kind, date_column=date_column,
                                         key_columns=keys, enabled=enabled))


def test_window_column():
    assert seed.window_column(["maint_date", "create_date", "_commit_ts"]) == "create_date"
    assert seed.window_column(["maint_date"]) is None
    assert seed.window_column(["ship_date", "create_date", "maint_date"]) is None


async def test_detail_seed_and_candidates(client):
    app.dependency_overrides[get_ch_query] = lambda: fake_ch({
        "rv_scwt_task": ["create_date", "maint_date"], "rv_vendor": ["maint_date"],
        "rv_item_pack": [], "dv_task": ["created_date"]})
    r = (await client.post("/api/v1/odata/views/seed-detail")).json()
    assert r == {"added": 3, "enabled": 1}
    rows = {v["view"]: v for v in (await client.get("/api/v1/odata/views")).json()}
    assert rows["rv_scwt_task"]["enabled"] and rows["rv_scwt_task"]["date_column"] == "create_date"
    assert not rows["rv_vendor"]["enabled"] and rows["rv_vendor"]["date_column"] is None
    assert "dv_task" not in rows                          # dv_ rows come from DV_SEED only
    assert (await client.post("/api/v1/odata/views/seed-detail")).json() == {"added": 0, "enabled": 0}
    cands = {c["view"]: c for c in (await client.get("/api/v1/odata/views/candidates")).json()}
    assert cands["dv_task"] == {"view": "dv_task", "date_columns": ["created_date"], "configured": False,
                                "rows": None}
    assert cands["rv_item_pack"]["rows"] == 2000 and cands["rv_vendor"]["rows"] == 4000   # 1000 x place in name order
    assert cands["rv_vendor"]["configured"] is True


async def test_candidates_without_clickhouse_is_502(client):
    assert (await client.get("/api/v1/odata/views/candidates")).status_code == 502


# ------------------------------------------------------------------ connection + resolved

async def _odata_connection(client, user: str) -> str:
    conn = {"name": f"ch-{user}", "conn_type": "clickhouse",
            "fields": {"host": "h", "port": "8443", "user": user, "database": "ct_reporting",
                       "secure": True, "password": "pw"}}
    cid = (await client.post("/api/v1/connections", json=conn)).json()["id"]
    r = await client.put("/api/v1/settings/odata-clickhouse-connection", json={"connection_id": cid})
    assert r.status_code == 200 and r.json()["connection_id"] == cid
    return cid


async def test_odata_connection_has_no_fallback(client):
    assert (await client.get("/api/v1/connections/for-odata/resolved", headers=INTERNAL)).status_code == 404
    assert (await client.get("/api/v1/connections/for-odata/resolved")).status_code == 401
    cid = await _odata_connection(client, "ct_odata_reader")
    r = await client.get("/api/v1/connections/for-odata/resolved", headers=INTERNAL)
    assert r.status_code == 200 and r.json()["id"] == cid
    assert r.json()["secrets"]["password"] == "pw"
    assert (await client.delete(f"/api/v1/connections/{cid}")).status_code == 409


async def test_resolved_tenant(client, db_session):
    db_session.add_all([Tenant(id=1, name="A", timezone="UTC"),
                        TenantReader(clickhouse_user="ct_odata_reader", tenant_id=1)])
    await db_session.commit()

    assert (await client.get("/api/v1/odata/resolved")).status_code == 401
    r = (await client.get("/api/v1/odata/resolved", headers=INTERNAL)).json()
    assert r["tenant_id"] is None and r["tenant_problem"] == "no OData connection designated"

    await _odata_connection(client, "default")
    r = (await client.get("/api/v1/odata/resolved", headers=INTERNAL)).json()
    assert r["tenant_id"] is None and "service account" in r["tenant_problem"]

    await _odata_connection(client, "someone")
    r = (await client.get("/api/v1/odata/resolved", headers=INTERNAL)).json()
    assert r["tenant_id"] is None and "not registered" in r["tenant_problem"]

    await _odata_connection(client, "ct_odata_reader")
    r = (await client.get("/api/v1/odata/resolved", headers=INTERNAL)).json()
    assert (r["clickhouse_user"], r["tenant_id"], r["tenant_problem"], r["tenant_tz"]) \
        == ("ct_odata_reader", 1, None, "UTC")


async def test_resolved_measure_keys_match_the_view(client, db_session):
    group_by = [{"field": "facl", "as": "facility_code"}, {"field": "whse", "as": "warehouse_code"},
                {"field": "section_code"}, {"field": "cpy_cd", "as": "company_code"}]
    db_session.add_all([
        Accumulator(id="picks", display_name="Picks", type="SUM", source_kind="view",
                    source_view="dv_assignment", value_column="case_qty", time_column="assign_date",
                    detail_level="1d", group_by=group_by),
        Accumulator(id="pickers", display_name="Pickers", type="DISTINCT", source_kind="view",
                    source_view="dv_assignment", value_column="employee_code",
                    time_column="assign_date", detail_level="1d", group_by=[]),
    ])
    await db_session.commit()
    resolved = (await client.get("/api/v1/odata/resolved", headers=INTERNAL)).json()
    ms = {m["id"]: m for m in resolved["measures"]}
    assert ms["picks"]["view"] == "kv_picks"
    assert ms["picks"]["key_columns"] == ["tenant_id", "company_code", "bucket", "facility_code",
                                          "warehouse_code", "section_code", "warehouse_key"]
    assert ms["pickers"]["key_columns"] == ["tenant_id", "company_code", "bucket", "distinct_key"]
    # the same function builds the view's GROUP BY
    bds = normalise_breakdowns(group_by, slug_fields=False)
    assert [c for c in group_columns(bds, "SUM") if c != "bucket_date"] == ms["picks"]["key_columns"]


# ------------------------------------------------------------------ nightly check

async def _alerts(client):
    return {a["id"]: a for a in (await client.get("/api/v1/alerts")).json()}


async def test_check_raises_then_clears(client):
    bad = {"ok": False, "problems": ["kv_picks is live but not in $metadata."], "entity_sets": 40,
           "tenant_problem": None, "checked_at": "2026-10-20T00:45:00+00:00"}
    assert (await client.post("/api/v1/odata/check", json=bad)).status_code == 401
    assert (await client.post("/api/v1/odata/check", json=bad, headers=INTERNAL)).status_code == 204
    a = (await _alerts(client))[ALERT_ID]
    assert a["sev"] == "med" and a["unread"] is True and "kv_picks" in a["detail"]["summary"]
    assert (await client.get("/api/v1/odata/check")).json()["problems"] == bad["problems"]

    unset = {**bad, "tenant_problem": "no OData connection designated",
             "problems": ["no OData connection designated"]}
    await client.post("/api/v1/odata/check", json=unset, headers=INTERNAL)
    a = (await _alerts(client))[ALERT_ID]
    assert a["sev"] == "high" and a["title"] == "OData API is serving no data"

    ok = {"ok": True, "problems": [], "entity_sets": 41, "checked_at": "2026-10-21T00:45:00+00:00"}
    await client.post("/api/v1/odata/check", json=ok, headers=INTERNAL)
    assert ALERT_ID not in await _alerts(client)


async def test_failing_check_needs_problems(client):
    r = await client.post("/api/v1/odata/check", headers=INTERNAL,
                          json={"ok": False, "checked_at": "2026-10-20T00:45:00+00:00"})
    assert r.status_code == 422


async def test_info_gives_the_public_url(client, monkeypatch):
    assert (await client.get("/api/v1/odata/info")).json() == {"public_url": "http://localhost:8004/odata/v1"}
    monkeypatch.setenv("ODATA_PUBLIC_URL", "https://api.example.com/odata/v1/")
    assert (await client.get("/api/v1/odata/info")).json()["public_url"] == "https://api.example.com/odata/v1"
