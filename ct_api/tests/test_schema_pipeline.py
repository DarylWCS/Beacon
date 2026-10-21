"""GET /schema/pipeline: the Pipeline page's four layers and their descriptions."""
from app.models.accumulator import Accumulator
from app.models.ai_catalog import AiCatalogTable
from app.models.batch_feed import BatchFeed
from app.models.schema import SchemaObject


def _obj(kind, database, name, origin, ref=None, **kw):
    return SchemaObject(id=f"{kind}:{database}.{name}", database=database, name=name, kind=kind,
                        layer=database.removeprefix("ct_"), origin=origin, origin_ref=ref, **kw)


async def test_pipeline_layers_and_descriptions(client, db_session):
    db_session.add_all([
        BatchFeed(id="f1", name="SCWT_ITEM", description="Item Master", source_type="csv",
                  source_config={"table": "SCWT_ITEM"}, target_type="clickhouse",
                  target_schema="ct_master", target_table="item_master", load_mode="cdc",
                  enabled=True, primary_key_columns=["item"]),
        BatchFeed(id="f2", name="OLD", source_type="db2", source_config={}, target_type="clickhouse",
                  target_schema="ct_master", target_table="old", load_mode="cdc", enabled=False,
                  primary_key_columns=["a"]),
        Accumulator(id="picks", display_name="Picks", type="SUM", source_kind="view",
                    source_view="dv_pick"),
        AiCatalogTable(database="ct_master", table_name="item_master_current", kind="current",
                       description="Items, latest state"),
        _obj("table", "ct_master", "item_master_current", "feed", "f1"),
        _obj("table", "ct_master", "item_master_raw", "feed", "f1"),
        _obj("view", "ct_reporting", "rv_item_master", "feed", "f1"),
        _obj("view", "ct_reporting", "dv_pick", "hand"),
        _obj("view", "ct_reporting", "kv_picks", "measure", "picks"),
        _obj("view", "ct_reporting", "kv__status", "measure"),
        _obj("table", "ct_metric", "agg_picks", "measure", "picks"),
        _obj("row_policy", "ct_metric", "tenant_scope@agg_picks", "tenant", "ct_metric.agg_picks"),
    ])
    await db_session.commit()
    r = await client.get("/api/v1/schema/pipeline")
    assert r.status_code == 200
    body = r.json()

    assert [o["name"] for o in body["csnx"]] == ["SCWT_ITEM"]           # disabled feed left out
    assert body["csnx"][0]["detail"] == "→ ct_master.item_master"
    assert body["csnx"][0]["link"] == "/batch-feeds/f1"

    master = {o["name"]: o["description"] for o in body["ct_master"]}
    assert master["item_master_current"] == "Items, latest state"       # catalogue wins
    assert master["item_master_raw"].startswith("Item Master: every change")

    reporting = {o["name"]: o["description"] for o in body["ct_reporting"]}
    assert reporting["rv_item_master"] == "Item Master: current rows, for reporting."
    assert reporting["dv_pick"] is None
    assert reporting["kv_picks"] == "Measure: Picks (SUM over dv_pick)."
    assert reporting["kv__status"].startswith("Freshness")

    assert [o["name"] for o in body["ct_metric"]] == ["agg_picks"]      # no row policies
    assert body["ct_metric"][0]["description"].startswith("Pre-aggregated parts of Picks")
