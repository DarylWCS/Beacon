"""The Pipeline page in ct-config: the four stages warehouse data passes through (CSnx, then
ct_master, ct_reporting and ct_metric) with their objects and the best description we have
for each one.

A description comes from, in order: the registry row, the catalogue (descriptions edited on
an object's Schema page), then what the object's origin says -- the feed for replica and
rv_/rh_ objects, the measure for kv_/agg_ objects.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.accumulator import Accumulator
from app.models.ai_catalog import AiCatalogTable
from app.models.batch_feed import BatchFeed
from app.models.schema import SchemaObject

DATABASES = ("ct_master", "ct_reporting", "ct_metric")
KINDS = ("table", "view", "materialized_view", "dictionary")

SUPPORT_TEXT = {
    "kv__catalog": "Every measure and metric: name, unit, breakdowns and source.",
    "kv__status": "Freshness of each pre-aggregated measure; stale after two refresh intervals.",
    "kv__thresholds": "Red and amber rules for each metric, plus per-company overrides.",
    "kv__metrics": "Every metric: its formula, the measures it uses, breakdowns, unit and thresholds.",
}


def _feed_text(name: str, base: str) -> str | None:
    for test, text in (
        (lambda n: n.startswith("rv_"), "current rows, for reporting"),
        (lambda n: n.startswith("rh_"), "change history, for reporting"),
        (lambda n: n.startswith("vh_"), "change history (one row per change)"),
        (lambda n: n.startswith("v_"), "current rows (latest version of each key)"),
        (lambda n: n.endswith("_raw"), "every change captured, partitioned by commit time"),
        (lambda n: n.endswith("_current"), "latest version of each row (ReplacingMergeTree)"),
    ):
        if test(name):
            return f"{base}: {text}."
    return None


def _measure_text(name: str, acc: Accumulator) -> str:
    source = acc.source_view if acc.source_kind == "view" else "events"
    if name.endswith("_mv"):
        return f"Refreshes the pre-aggregated parts of {acc.display_name}."
    if name.startswith("agg_"):
        return f"Pre-aggregated parts of {acc.display_name} ({acc.type} over {source})."
    return f"Measure: {acc.display_name} ({acc.type} over {source})."


def _source_name(feed: BatchFeed) -> str:
    cfg = feed.source_config or {}
    return str(cfg.get("table") or feed.name)


async def overview(db: AsyncSession) -> dict:
    feeds = {f.id: f for f in (await db.execute(select(BatchFeed))).scalars()}
    measures = {a.id: a for a in (await db.execute(select(Accumulator))).scalars()}
    catalogue = {(t.database, t.table_name): t.description
                 for t in (await db.execute(select(AiCatalogTable).where(
                     AiCatalogTable.database.in_(DATABASES)))).scalars() if t.description}

    csnx = []
    for f in sorted(feeds.values(), key=_source_name):
        if f.load_mode != "cdc" or not f.enabled:
            continue
        cfg = f.source_config or {}
        csnx.append({
            "id": f"feed:{f.id}", "name": _source_name(f),
            "kind": "csv file" if f.source_type == "csv" else "db2 table",
            "description": f.description,
            "detail": f"→ {f.target_schema}.{f.target_table}"
                      + (" (audit stream)" if cfg.get("audit") else ""),
            "link": f"/batch-feeds/{f.id}",
        })

    rows = (await db.execute(select(SchemaObject).where(
        SchemaObject.retired_at.is_(None), SchemaObject.database.in_(DATABASES),
        SchemaObject.kind.in_(KINDS)).order_by(SchemaObject.name))).scalars().all()
    layers: dict[str, list[dict]] = {d: [] for d in DATABASES}
    for o in rows:
        text = o.description or catalogue.get((o.database, o.name))
        if not text and o.origin == "feed" and (feed := feeds.get(o.origin_ref or "")):
            text = _feed_text(o.name, feed.description or feed.name)
        if not text and o.origin == "measure":
            if acc := measures.get(o.origin_ref or ""):
                text = _measure_text(o.name, acc)
            else:
                text = SUPPORT_TEXT.get(o.name)
        layers[o.database].append({
            "id": o.id, "name": o.name, "kind": o.kind, "origin": o.origin,
            "description": text, "detail": None, "link": None,
        })
    return {"csnx": csnx, **layers}
