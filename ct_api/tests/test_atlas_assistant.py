from app.atlas.intent import resolve_intent


def test_resolve_intent_card():
    out = resolve_intent("show me on-time delivery")
    assert out["kind"] == "card" and out["key"] == "otd"
    assert out["steps"][0] == "Parsed metric: on-time delivery"
    assert "On-time delivery" in out["reply"]


def test_resolve_intent_form():
    out = resolve_intent("log a maintenance request")
    assert out["kind"] == "form" and out["key"] == "form-maintenance"


def test_resolve_intent_fallback():
    out = resolve_intent("hello there")
    assert out["kind"] == "talk" and out["chips"]


async def test_assistant_lands_card_on_board(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    r = await client.post("/api/v1/assistant/message",
                          json={"text": "revenue trend please", "board_id": bid})
    assert r.status_code == 200
    body = r.json()
    assert body["card"] is not None and body["card"]["key"] == "revtrend"
    assert body["trace"] and "Revenue trend" in body["reply"]
    # persisted on the board
    cards = (await client.get(f"/api/v1/boards/{bid}/cards")).json()
    assert cards[0]["key"] == "revtrend"


async def test_assistant_fallback_no_card(client):
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    r = await client.post("/api/v1/assistant/message", json={"text": "hello", "board_id": bid})
    body = r.json()
    assert body["card"] is None and body["chips"]
    assert (await client.get(f"/api/v1/boards/{bid}/cards")).json() == []


async def test_assistant_unknown_key_from_resolver_returns_404(client, monkeypatch):
    # A future LLM resolver could emit a key outside the catalog; the endpoint
    # must 404 (like add_card) rather than 500 on seed.instantiate's KeyError.
    import app.api.routes.atlas_assistant as mod
    monkeypatch.setattr(
        mod, "resolve_intent",
        lambda text: {"kind": "card", "key": "bogus-key", "title": "X",
                      "steps": ["s"], "reply": "r"},
    )
    bid = (await client.post("/api/v1/boards", json={"name": "B"})).json()["id"]
    r = await client.post("/api/v1/assistant/message", json={"text": "anything", "board_id": bid})
    assert r.status_code == 404
    assert (await client.get(f"/api/v1/boards/{bid}/cards")).json() == []
