"""Catalogue tools.

The behaviours that matter are the ones that stop a wrong answer: surfacing the cast
hint, telling the model to read the view rather than the raw table, refusing a hidden
table, and saying plainly when a table is empty instead of letting zero pass as a
business result.
"""
import pytest
from sqlalchemy import select

from app.ai.ch_ai import ChResult
from app.ai.tools import ToolContext, all_tools, definitions, get
from app.ai.tools.catalog import describe_table, find_examples, sample_values, search_catalog
from app.models.ai_catalog import (
    AiCatalogColumn, AiCatalogTable, AiGlossaryTerm, AiQueryExample,
)


def fake_ch(rows=(), columns=("v",)):
    def run(sql, params=None):
        return ChResult(columns=tuple(columns), rows=list(rows), elapsed_ms=1)
    return run


@pytest.fixture
async def seeded(db_session):
    task = AiCatalogTable(
        database="ct_master", table_name="scwt_task_current", kind="master_current",
        domain="labour", description="Warehouse tasks, latest state per task.",
        grain="latest row per primary key", needs_final=True,
        preferred_view="ct_master.v_scwt_task", entity_key=["task_id"],
        row_count=221851, search_text="scwt task current warehouse tasks labour",
    )
    task.columns = [
        AiCatalogColumn(name="task_id", ch_type="Int32", ordinal=0, role="key",
                        search_text="task id"),
        AiCatalogColumn(name="task_status", ch_type="String", ordinal=1, role="dimension",
                        low_cardinality=True, sample_values=["C", "R", "P"],
                        search_text="task status"),
        AiCatalogColumn(name="complete_time", ch_type="String", ordinal=2, role="time",
                        cast_hint="parseDateTimeBestEffortOrNull(concat(toString(complete_date), ' ', complete_time))",
                        search_text="complete time"),
        AiCatalogColumn(name="event_id", ch_type="String", ordinal=3, role="meta",
                        search_text="event id"),
    ]
    pick = AiCatalogTable(
        database="ct_events", table_name="perform_a_pick_raw", kind="event_raw",
        domain="labour", description="One row per pick event.", needs_final=True,
        row_count=0, search_text="perform a pick raw pick event labour",
    )
    pick.columns = [
        AiCatalogColumn(name="pick_qty", ch_type="Nullable(String)", ordinal=0,
                        role="measure", cast_hint="toFloat64OrNull(pick_qty)",
                        search_text="pick qty quantity"),
    ]
    legacy = AiCatalogTable(
        database="ct_events", table_name="events", kind="other", domain="other",
        hidden=True, row_count=0, search_text="events legacy",
    )
    db_session.add_all([task, pick, legacy])
    db_session.add(AiGlossaryTerm(
        term="PR", expansion="Planned Receipt", definition="An inbound planned receipt.",
        verified=True, search_text="pr planned receipt inbound"))
    db_session.add(AiGlossaryTerm(
        term="wave", expansion="Release wave", definition="A batch of demand released together.",
        verified=False, search_text="wave release batch demand"))
    db_session.add(AiQueryExample(
        question="How many tasks by status?",
        sql="SELECT task_status, count() FROM ct_master.v_scwt_task GROUP BY 1",
        verified=True, search_text="how many tasks by status"))
    db_session.add(AiQueryExample(
        question="Unverified thing", sql="SELECT 1", verified=False,
        search_text="unverified thing"))
    await db_session.commit()
    return db_session


def ctx_for(db, ch=None):
    return ToolContext(db=db, ch_ai=ch or fake_ch(), owner="maya")


# ------------------------------------------------------------------ registry

def test_registry_is_sorted_and_carries_schemas():
    names = [t.name for t in all_tools()]
    assert names == sorted(names)
    assert "search_catalog" in names and "describe_table" in names
    for d in definitions():
        assert d.json_schema.get("type") == "object"
        assert d.description


def test_read_only_filter_keeps_the_catalogue_tools():
    """The write tools themselves are covered in test_tools_metrics."""
    read_only = {t.name for t in all_tools(include_write=False)}
    assert {"search_catalog", "describe_table", "sample_values", "find_examples"} <= read_only


def test_get_returns_none_for_an_unknown_tool():
    assert get("no_such_tool") is None


# ------------------------------------------------------------------ search

@pytest.mark.asyncio
async def test_search_finds_a_table_and_says_which_view_to_read(seeded):
    out = await search_catalog(ctx_for(seeded), query="warehouse tasks")
    refs = [r["ref"] for r in out["results"]]
    assert "ct_master.scwt_task_current" in refs
    row = next(r for r in out["results"] if r["ref"] == "ct_master.scwt_task_current")
    assert "v_scwt_task" in row["context"]


@pytest.mark.asyncio
async def test_search_never_returns_a_hidden_table(seeded):
    out = await search_catalog(ctx_for(seeded), query="events legacy")
    assert all("events" != r["ref"].split(".")[-1] for r in out["results"])


@pytest.mark.asyncio
async def test_search_finds_a_column_and_shows_its_cast(seeded):
    out = await search_catalog(ctx_for(seeded), query="pick quantity", kind="column")
    assert out["results"], out
    assert any("toFloat64OrNull" in r["context"] for r in out["results"])


@pytest.mark.asyncio
async def test_search_marks_an_unverified_glossary_term(seeded):
    out = await search_catalog(ctx_for(seeded), query="release wave", kind="term")
    assert any("[unverified definition]" in r["context"] for r in out["results"])


@pytest.mark.asyncio
async def test_search_can_filter_by_domain(seeded):
    empty = await search_catalog(ctx_for(seeded), query="warehouse tasks", domain="finance")
    assert empty["results"] == []


@pytest.mark.asyncio
async def test_search_with_no_match_explains_what_to_try(seeded):
    out = await search_catalog(ctx_for(seeded), query="cryptocurrency")
    assert out["results"] == []
    assert "note" in out


@pytest.mark.asyncio
async def test_search_with_only_stopwords_is_not_an_error(seeded):
    out = await search_catalog(ctx_for(seeded), query="show me the")
    assert out["results"] == []


# ------------------------------------------------------------------ describe

@pytest.mark.asyncio
async def test_describe_tells_the_model_to_read_the_view(seeded):
    out = await describe_table(ctx_for(seeded), database="ct_master", table="scwt_task_current")
    assert "v_scwt_task" in out["how_to_read"]
    assert out["grain"] == "latest row per primary key"
    assert out["entity_key"] == ["task_id"]


@pytest.mark.asyncio
async def test_describe_surfaces_cast_hints_and_sample_values(seeded):
    out = await describe_table(ctx_for(seeded), database="ct_master", table="scwt_task_current")
    by_name = {c["name"]: c for c in out["columns"]}
    assert "parseDateTimeBestEffort" in by_name["complete_time"]["cast"]
    assert by_name["task_status"]["values"] == ["C", "R", "P"]


@pytest.mark.asyncio
async def test_describe_separates_meta_columns_from_business_ones(seeded):
    out = await describe_table(ctx_for(seeded), database="ct_master", table="scwt_task_current")
    assert "event_id" not in [c["name"] for c in out["columns"]]
    assert "event_id" in out["meta_columns"]


@pytest.mark.asyncio
async def test_describe_warns_when_a_table_is_empty(seeded):
    out = await describe_table(ctx_for(seeded), database="ct_events", table="perform_a_pick_raw")
    assert "empty" in out["warning"].lower()


@pytest.mark.asyncio
async def test_describe_says_final_when_there_is_no_view(seeded):
    out = await describe_table(ctx_for(seeded), database="ct_events", table="perform_a_pick_raw")
    assert "FINAL" in out["how_to_read"]


@pytest.mark.asyncio
async def test_describe_refuses_a_hidden_table(seeded):
    out = await describe_table(ctx_for(seeded), database="ct_events", table="events")
    assert "error" in out


@pytest.mark.asyncio
async def test_describe_suggests_near_matches_for_a_typo(seeded):
    out = await describe_table(ctx_for(seeded), database="ct_master", table="scwt_task_curent")
    assert "error" in out
    assert "scwt_task_current" in out["error"]


# ------------------------------------------------------------------ samples

@pytest.mark.asyncio
async def test_sample_values_prefers_the_catalogue_over_a_query(seeded):
    def explode(sql, params=None):
        raise AssertionError("must not query when the catalogue already has values")
    out = await sample_values(ctx_for(seeded, explode), database="ct_master",
                              table="scwt_task_current", column="task_status")
    assert out["values"] == ["C", "R", "P"]
    assert out["source"] == "catalogue"


@pytest.mark.asyncio
async def test_sample_values_queries_when_the_catalogue_has_none(seeded):
    task = (await seeded.execute(
        select(AiCatalogTable).where(AiCatalogTable.table_name == "scwt_task_current")
    )).scalar_one()
    seeded.add(AiCatalogColumn(table_id=task.id, name="task_whse", ch_type="String",
                               ordinal=9, role="dimension", search_text="task whse"))
    await seeded.commit()
    ch = fake_ch(rows=[("DC1", 10), ("DC2", 4)], columns=("task_whse", "n"))
    out = await sample_values(ctx_for(seeded, ch), database="ct_master",
                              table="scwt_task_current", column="task_whse")
    assert out["values"] == ["DC1", "DC2"]
    assert out["source"] == "query"


@pytest.mark.asyncio
async def test_sample_values_on_an_unknown_column_is_an_error_not_a_raise(seeded):
    out = await sample_values(ctx_for(seeded), database="ct_master",
                              table="scwt_task_current", column="nope")
    assert "error" in out


@pytest.mark.asyncio
async def test_sample_values_on_an_empty_table_says_so(seeded):
    out = await sample_values(ctx_for(seeded), database="ct_events",
                              table="perform_a_pick_raw", column="pick_qty")
    assert out["values"] == []


# ------------------------------------------------------------------ examples

@pytest.mark.asyncio
async def test_find_examples_returns_only_verified_ones(seeded):
    out = await find_examples(ctx_for(seeded), question="how many tasks by status")
    assert len(out["examples"]) == 1
    assert "v_scwt_task" in out["examples"][0]["sql"]


@pytest.mark.asyncio
async def test_find_examples_with_no_match_is_empty(seeded):
    out = await find_examples(ctx_for(seeded), question="cryptocurrency prices")
    assert out["examples"] == []


# ------------------------------------------------------------------ context

@pytest.mark.asyncio
async def test_known_tables_excludes_hidden_and_caches_for_the_turn(seeded):
    ctx = ctx_for(seeded)
    known = await ctx.known_tables()
    assert "ct_master.scwt_task_current" in known
    assert "ct_events.events" not in known
    # second call must not re-query
    ctx.db = None
    assert await ctx.known_tables() == known
