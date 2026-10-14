"""Shape checks for the catalogue, transcript and provider tables.

These are cheap but catch the two mistakes that would be expensive later: a secret
column creeping onto the provider table, and the append-only guarantee on the
transcript silently not being enforced.
"""
import pytest
from sqlalchemy import select
from sqlalchemy.orm import selectinload
from sqlalchemy.exc import IntegrityError

from app.models.ai_catalog import (
    AiCatalogTable, AiCatalogColumn, AiGlossaryTerm, AiQueryExample,
)
from app.models.ai_chat import ChatSession, ChatMessage
from app.models.ai_provider import AiProvider
from app.models.atlas import Board, Card


# --------------------------------------------------------------- catalogue

@pytest.mark.asyncio
async def test_catalog_table_with_columns_round_trips(db_session):
    t = AiCatalogTable(
        database="ct_events", table_name="perform_a_pick_raw", kind="event_raw",
        domain="outbound", grain="one row per pick event",
        needs_final=True, entity_key=["assignment"], time_column="timestamp",
        source_ref="event_type:abc", tags=["picks"], search_text="perform a pick raw",
    )
    t.columns = [
        AiCatalogColumn(name="pick_qty", ch_type="Nullable(String)", ordinal=5,
                        role="measure", cast_hint="toFloat64OrNull(pick_qty)",
                        search_text="pick qty"),
        AiCatalogColumn(name="warehouse", ch_type="Nullable(String)", ordinal=1,
                        role="dimension", low_cardinality=True,
                        sample_values=["DC-WEST", "DC-SOUTH"], search_text="warehouse"),
    ]
    db_session.add(t)
    await db_session.commit()
    # Reload eagerly: order_by on the relationship only applies on a fresh load, and
    # a lazy load would need greenlet context under asyncio. selectinload is what the
    # real read path uses too.
    db_session.expire_all()
    got = (await db_session.execute(
        select(AiCatalogTable)
        .options(selectinload(AiCatalogTable.columns))
        .where(AiCatalogTable.table_name == "perform_a_pick_raw")
    )).scalar_one()
    assert got.qualified == "ct_events.perform_a_pick_raw"
    assert got.needs_final is True
    assert got.entity_key == ["assignment"]
    # ordered by ordinal, not insertion
    assert [c.name for c in got.columns] == ["warehouse", "pick_qty"]
    assert got.columns[1].cast_hint == "toFloat64OrNull(pick_qty)"
    assert got.columns[0].sample_values == ["DC-WEST", "DC-SOUTH"]


@pytest.mark.asyncio
async def test_catalog_table_is_unique_per_database_and_name(db_session):
    db_session.add(AiCatalogTable(database="ct", table_name="dup", kind="batch"))
    await db_session.commit()
    db_session.add(AiCatalogTable(database="ct", table_name="dup", kind="batch"))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


@pytest.mark.asyncio
async def test_glossary_and_examples(db_session):
    db_session.add(AiGlossaryTerm(
        term="PR", expansion="Planned Receipt",
        definition="An inbound receipt planned against a warehouse.",
        see_also=["PR Booked", "PR Arrived"], search_text="pr planned receipt",
    ))
    db_session.add(AiQueryExample(
        question="How many tasks by status?",
        sql="SELECT task_status, count() FROM ct_master.v_scwt_task GROUP BY 1",
        verified=True, tags=["labour"], search_text="tasks by status",
    ))
    await db_session.commit()

    term = (await db_session.execute(
        select(AiGlossaryTerm).where(AiGlossaryTerm.term == "PR"))).scalar_one()
    assert term.expansion == "Planned Receipt"
    ex = (await db_session.execute(select(AiQueryExample))).scalars().all()
    assert len(ex) == 1 and ex[0].verified is True


# --------------------------------------------------------------- transcript

@pytest.mark.asyncio
async def test_chat_messages_store_content_blocks_not_text(db_session):
    """Replaying a turn needs the blocks back verbatim -- tool_use included."""
    s = ChatSession(owner="maya", board_id="b1", title="Picks")
    db_session.add(s)
    await db_session.flush()
    blocks = [
        {"type": "text", "text": "Let me look that up."},
        {"type": "tool_use", "id": "tu_1", "name": "describe_table",
         "input": {"database": "ct_master", "table": "v_scwt_task"}},
    ]
    db_session.add(ChatMessage(session_id=s.id, seq=0, role="user",
                               content=[{"type": "text", "text": "how many tasks?"}]))
    db_session.add(ChatMessage(session_id=s.id, seq=1, role="assistant",
                               content=blocks, usage={"input_tokens": 10}))
    await db_session.commit()

    got = (await db_session.execute(
        select(ChatMessage).where(ChatMessage.seq == 1))).scalar_one()
    assert got.content[1]["type"] == "tool_use"
    assert got.content[1]["input"]["table"] == "v_scwt_task"
    assert got.usage["input_tokens"] == 10


@pytest.mark.asyncio
async def test_chat_message_seq_is_unique_per_session(db_session):
    """The append-only guarantee: two writers at the same seq must not interleave."""
    s = ChatSession(owner="maya")
    db_session.add(s)
    await db_session.flush()
    db_session.add(ChatMessage(session_id=s.id, seq=0, role="user", content=[]))
    await db_session.commit()
    db_session.add(ChatMessage(session_id=s.id, seq=0, role="assistant", content=[]))
    with pytest.raises(IntegrityError):
        await db_session.commit()
    await db_session.rollback()


# --------------------------------------------------------------- provider

def test_provider_table_has_no_column_that_could_hold_a_secret():
    """api_key_env names an environment variable; the value is read from the process.

    This asserts the shape rather than trusting a convention -- a column called
    api_key/secret/token appearing here later would be a real leak.
    """
    names = {c.name for c in AiProvider.__table__.columns}
    forbidden = {"api_key", "apikey", "secret", "token", "password", "credential"}
    assert not (names & forbidden), f"secret-shaped column on ai_providers: {names & forbidden}"
    assert "api_key_env" in names


@pytest.mark.asyncio
async def test_provider_defaults_to_anthropic(db_session):
    p = AiProvider(id="claude", model="claude-opus-5-5", display_name="Claude", is_default=True)
    db_session.add(p)
    await db_session.commit()
    got = (await db_session.execute(select(AiProvider))).scalar_one()
    assert got.kind == "anthropic"
    assert got.api_key_env == "ANTHROPIC_API_KEY"
    assert got.effort == "medium"
    assert got.max_tool_rounds == 12
    assert got.base_url is None


# --------------------------------------------------------------- card binding

@pytest.mark.asyncio
async def test_card_carries_a_query_binding(db_session):
    b = Board(name="Ops", owner="maya")
    db_session.add(b)
    await db_session.flush()
    binding = {
        "sql": "SELECT task_status, count() FROM ct_master.v_scwt_task GROUP BY 1 LIMIT 200",
        "columns": [{"k": "task_status", "label": "Status"},
                    {"k": "c", "label": "Tasks", "align": "right", "mono": True}],
        "refresh_s": 300,
    }
    db_session.add(Card(board_id=b.id, key="ai_query", type="table", title="Tasks by status",
                        span=2, position=0, data={}, query_binding=binding))
    await db_session.commit()

    got = (await db_session.execute(select(Card))).scalar_one()
    assert got.query_binding["refresh_s"] == 300
    assert got.metric_binding is None
    assert len(got.query_binding["columns"]) == 2
