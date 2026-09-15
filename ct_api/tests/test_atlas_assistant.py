"""POST /assistant/message.

Replaces the tests for the keyword matcher this endpoint used to call. The envelope is
the same, so the existing UI is unaffected; what changed is that trace now carries real
tool steps and the card comes from a tool rather than a phrase lookup.

The provider is faked at the protocol boundary, so no test calls a real API.
"""
import pytest

from app.ai.agent import reset_catalog_cache
from app.ai.ch_ai import ChResult, get_ch_ai_query
from app.main import app
from app.models.accumulator import Accumulator
from app.models.ai_catalog import AiCatalogTable
from app.models.metric import Metric
from tests.ai.conftest import FakeProvider, refusal_turn, text_turn, tool_turn


@pytest.fixture(autouse=True)
def _fresh_cache():
    reset_catalog_cache()
    yield
    reset_catalog_cache()


def _fake_ch():
    def run(sql, params=None):
        return ChResult(columns=("task_status", "n"), rows=[("C", 220353)], elapsed_ms=3)
    return run


@pytest.fixture
def use_provider(monkeypatch):
    """Install a scripted provider and a stub ClickHouse for one test."""
    def install(script, capabilities=None):
        provider = FakeProvider(script, capabilities=capabilities)

        async def resolve(_db):
            from app.ai.runtime import ResolvedProvider
            return ResolvedProvider(provider=provider, effort="medium", max_tool_rounds=6)

        import app.api.routes.atlas_assistant as mod
        monkeypatch.setattr(mod, "resolve_provider", resolve)
        app.dependency_overrides[get_ch_ai_query] = lambda: _fake_ch()
        return provider

    yield install
    app.dependency_overrides.pop(get_ch_ai_query, None)


async def _board(client):
    return (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]


@pytest.mark.asyncio
async def test_a_plain_answer_returns_the_reply(client, use_provider):
    use_provider([text_turn("There are 220,353 completed tasks.")])
    bid = await _board(client)
    r = await client.post("/api/v1/assistant/message",
                          json={"text": "how many completed tasks?", "board_id": bid})
    assert r.status_code == 200
    body = r.json()
    assert "220,353" in body["reply"]
    assert body["card"] is None


@pytest.mark.asyncio
async def test_the_trace_carries_real_tool_steps(client, use_provider, db_session):
    db_session.add(AiCatalogTable(database="ct_master", table_name="v_scwt_task",
                                  kind="master_view", domain="labour",
                                  row_count=221851, search_text="v scwt task"))
    await db_session.commit()
    use_provider([
        tool_turn(("t1", "describe_table",
                   {"database": "ct_master", "table": "v_scwt_task"})),
        text_turn("It holds the latest state of every task."),
    ])
    bid = await _board(client)
    r = await client.post("/api/v1/assistant/message",
                          json={"text": "what is in the task table?", "board_id": bid})
    body = r.json()
    assert body["trace"], body
    assert any("v_scwt_task" in step for step in body["trace"])


@pytest.mark.asyncio
async def test_a_card_is_returned_and_persisted(client, use_provider, db_session):
    db_session.add(Accumulator(id="pick_count", display_name="Picks", type="COUNT",
                               event_sources=[{"event_type": "Perform a Pick", "field": ""}],
                               filter="", group_by=[]))
    db_session.add(Metric(id="picks", display_name="Picks", formula="pick_count", unit=""))
    await db_session.commit()
    bid = await _board(client)

    use_provider([
        tool_turn(("t1", "bind_card", {"board_id": bid, "type": "kpi", "title": "Picks",
                                       "metric_id": "picks", "window": "24h",
                                       "bucket": "1h"})),
        text_turn("Added a Picks card."),
    ])
    r = await client.post("/api/v1/assistant/message",
                          json={"text": "add a picks kpi", "board_id": bid})
    body = r.json()
    assert body["card"] is not None
    assert body["card"]["title"] == "Picks"
    cards = (await client.get(f"/api/v1/boards/{bid}/cards")).json()
    assert cards[0]["metric_binding"]["metric_id"] == "picks"


@pytest.mark.asyncio
async def test_a_refusal_becomes_the_reply_rather_than_a_500(client, use_provider):
    use_provider([refusal_turn("That request was declined.")],
                 capabilities={"server_fallbacks": False})
    bid = await _board(client)
    r = await client.post("/api/v1/assistant/message",
                          json={"text": "something disallowed", "board_id": bid})
    assert r.status_code == 200
    assert "declined" in r.json()["reply"].lower()


@pytest.mark.asyncio
async def test_an_unconfigured_provider_answers_with_chips_not_an_error(client, monkeypatch):
    """No API key is the normal state of a fresh install; it must not look broken."""
    import app.api.routes.atlas_assistant as mod
    from app.ai.providers import ProviderError

    async def boom(_db):
        raise ProviderError("ANTHROPIC_API_KEY is not set.")

    monkeypatch.setattr(mod, "resolve_provider", boom)
    bid = await _board(client)
    r = await client.post("/api/v1/assistant/message",
                          json={"text": "anything", "board_id": bid})
    assert r.status_code == 200
    body = r.json()
    assert "ANTHROPIC_API_KEY" in body["reply"]
    assert body["chips"]
    assert body["card"] is None


@pytest.mark.asyncio
async def test_no_card_is_created_when_a_tool_refuses(client, use_provider):
    bid = await _board(client)
    use_provider([
        tool_turn(("t1", "bind_card", {"board_id": bid, "type": "bar", "title": "X",
                                       "metric_id": "nope", "window": "24h",
                                       "bucket": "1h", "group_by": "warehouse"})),
        text_turn("I could not find that metric."),
    ])
    r = await client.post("/api/v1/assistant/message",
                          json={"text": "bar chart of nope", "board_id": bid})
    assert r.json()["card"] is None
    assert (await client.get(f"/api/v1/boards/{bid}/cards")).json() == []


@pytest.mark.asyncio
async def test_an_empty_model_reply_still_says_something_useful(client, use_provider):
    use_provider([text_turn("")])
    bid = await _board(client)
    r = await client.post("/api/v1/assistant/message",
                          json={"text": "???", "board_id": bid})
    assert r.json()["reply"]
