from datetime import datetime
from types import SimpleNamespace as NS

import pytest

from app.clickhouse import get_ch_query
from app.main import app
from app.metrics.thresholds import thresholds_for
from app.models.accumulator import Accumulator
from app.models.metric import Metric
from app.models.tenant import TenantCompany
from app.tenancy import seed_tenants

DEFAULT = {"red": "< 95", "amber": "", "green": ">= 95"}
CLICK = {"tenant_id": 1, "company_code": "CLICK", "red": "< 99", "amber": "", "green": ">= 99"}


def test_thresholds_for_prefers_the_company_row():
    m = NS(thresholds=DEFAULT, company_thresholds=[CLICK])
    assert thresholds_for(m, 1, "CLICK")["red"] == "< 99"
    assert thresholds_for(m, 1, "OTHER") == DEFAULT        # no row: the metric's own
    assert thresholds_for(m, 2, "CLICK") == DEFAULT        # same code, other tenant
    assert thresholds_for(m, 1, None) == DEFAULT           # every company


@pytest.fixture
async def setup(db_session):
    await seed_tenants(db_session)
    db_session.add_all([TenantCompany(tenant_id=1, company_code="CLICK", name="Clicks"),
                        TenantCompany(tenant_id=1, company_code="MED", name="Medical")])
    db_session.add(Accumulator(id="picks", display_name="Picks", type="COUNT", source_kind="event",
                               event_sources=[{"event_type": "Perform a Pick", "field": ""}], filter="",
                               group_by=[{"field": "Warehouse", "as": "warehouse_code"}],
                               detail_level="1h", build_status="live", built_mode="view"))
    await db_session.commit()


@pytest.mark.asyncio
async def test_save_validates_companies(client, setup):
    body = {"id": "pick_count", "display_name": "Pick count", "formula": "picks",
            "thresholds": DEFAULT, "company_thresholds": [CLICK]}
    r = await client.post("/api/v1/metrics", json=body)
    assert r.status_code == 201, r.text
    assert r.json()["company_thresholds"][0]["company_code"] == "CLICK"
    r = await client.put("/api/v1/metrics/pick_count", json={"company_thresholds": [{**CLICK, "company_code": "NOPE"}]})
    assert r.status_code == 422 and "not a company of tenant 1" in r.text
    r = await client.put("/api/v1/metrics/pick_count", json={"company_thresholds": [CLICK, CLICK]})
    assert r.status_code == 422 and "twice" in r.text
    r = await client.put("/api/v1/metrics/pick_count",
                         json={"company_thresholds": [{"tenant_id": 1, "company_code": "MED"}]})
    assert r.status_code == 422 and "at least one band" in r.text
    r = await client.put("/api/v1/metrics/pick_count", json={"company_thresholds": []})
    assert r.status_code == 200 and r.json()["company_thresholds"] == []


class Rec:
    def __init__(self, total, groups=()):
        self.total, self.groups = total, list(groups)

    def __call__(self, sql, params):
        if "kv__status" in sql:
            return []
        if "max(bucket)" in sql:
            return [(datetime(2026, 10, 3, 10),)]
        if "GROUP BY g" in sql:
            return self.groups
        if "WITH FILL" in sql:
            return []
        return [(self.total,)]


@pytest.mark.asyncio
async def test_cards_colour_by_company(client, setup, db_session):
    db_session.add(Metric(id="pick_count", display_name="Pick count", formula="picks", unit="",
                          thresholds=DEFAULT, company_thresholds=[CLICK]))
    await db_session.commit()
    app.dependency_overrides[get_ch_query] = lambda: Rec(97)
    base = "/api/v1/values?metric=pick_count&window=3h&bucket=1h"
    assert (await client.get(base)).json()["rag"] == "green"                              # metric: >= 95
    assert (await client.get(base + "&filter=company_code:CLICK")).json()["rag"] == "red"  # CLICK: < 99
    assert (await client.get(base + "&filter=company_code:MED")).json()["rag"] == "green"

    app.dependency_overrides[get_ch_query] = lambda: Rec(0, groups=[("CLICK", 97), ("MED", 97)])
    groups = (await client.get(base + "&group_by=company_code")).json()["groups"]
    assert dict(zip(groups["labels"], groups["rag"])) == {"CLICK": "red", "MED": "green"}
