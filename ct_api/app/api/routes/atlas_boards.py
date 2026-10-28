import copy
from datetime import date

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func
from sqlalchemy.orm import selectinload

from app.db import get_db
from app.atlas.deps import current_user
from app.atlas import seed
from app.atlas.board_vars import board_query_params
from app.models.atlas import Board, Card, BoardGroup
from app.schemas.atlas import (
    BoardResponse, BoardCreate, BoardUpdate, BoardVariables, MoveBoard,
    CardResponse, CardCreate, CardUpdate, ReorderItem, LibraryGroup,
)

router = APIRouter(tags=["atlas"])


async def _load_board(db: AsyncSession, board_id: str, owner: str) -> Board:
    result = await db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.id == board_id, Board.owner == owner)
    )
    board = result.scalar_one_or_none()
    if not board:
        raise HTTPException(404, "Board not found")
    return board


def _card_from_spec(board_id: str, spec: dict, position: int) -> Card:
    return Card(
        board_id=board_id, key=spec["key"], type=spec["type"], title=spec["title"],
        subtitle=spec.get("subtitle"), icon=spec.get("icon"),
        span=spec.get("span", 1), position=position, data=spec["data"],
    )


def _next_position(board: Board) -> int:
    """Append position that is gap-safe: max existing + 1 (0 when empty).
    Using len(cards) would collide after a delete leaves a gap in positions."""
    return max((c.position for c in board.cards), default=-1) + 1


@router.get("/library", response_model=list[LibraryGroup])
async def get_library():
    return seed.LIBRARY


@router.get("/boards", response_model=list[BoardResponse])
async def list_boards(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    result = await db.execute(
        select(Board).options(selectinload(Board.cards))
        .where(Board.owner == owner).order_by(Board.position)
    )
    return result.scalars().all()


@router.post("/boards", response_model=BoardResponse, status_code=201)
async def create_board(data: BoardCreate, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    max_pos = await db.scalar(select(func.max(Board.position)).where(Board.owner == owner))
    board = Board(name=data.name, icon=data.icon, owner=owner, group_id=data.group_id,
                  position=(max_pos + 1) if max_pos is not None else 0)
    db.add(board)
    await db.commit()
    await db.refresh(board, ["cards"])
    return board


@router.patch("/boards/{board_id}", response_model=BoardResponse)
async def rename_board(board_id: str, data: BoardUpdate,
                       db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    board.name = data.name
    await db.commit()
    await db.refresh(board, ["cards"])
    return board


@router.patch("/boards/{board_id}/group", response_model=BoardResponse)
async def move_board(board_id: str, data: MoveBoard,
                     db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    if data.group_id is not None:
        group = await db.scalar(
            select(BoardGroup.id).where(BoardGroup.id == data.group_id, BoardGroup.owner == owner))
        if group is None:
            raise HTTPException(404, "Group not found")
    board.group_id = data.group_id
    await db.commit()
    await db.refresh(board, ["cards"])
    return board


@router.put("/boards/{board_id}/variables", response_model=BoardResponse)
async def set_board_variables(board_id: str, data: BoardVariables,
                              db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    """Replace the board's variables (which exist, and their saved values)."""
    board = await _load_board(db, board_id, owner)
    board.variables = [v.model_dump() for v in data.variables]
    await db.commit()
    await db.refresh(board, ["cards"])
    return board


EXAMPLES_BOARD = "Chart examples"

# The chart types bound to live metrics (chart-types plan 3.3, with the C1 names). A card
# whose metric does not exist is left out; a target metric that does not exist is dropped.
EXAMPLE_CARDS = [
    ("kpi", "Picks vs budget", 1, {"metric_id": "pick_shippers_m", "window": "7d", "bucket": "1d",
                                   "target": {"kind": "metric", "metric_id": "budget_picks_m"}}),
    ("line", "Picks, budget and last year", 2, {"metric_id": "pick_shippers_m", "window": "30d", "bucket": "1d",
                                                "target": {"kind": "metric", "metric_id": "budget_picks_m"},
                                                "compare_last_year": True}),
    ("bullet", "Picks by section vs budget", 2, {"metric_id": "pick_shippers_m", "window": "7d", "bucket": "1d",
                                                  "group_by": "section",
                                                  "target": {"kind": "metric", "metric_id": "budget_picks_m"}}),
    ("bar", "Receipts by supplier", 2, {"metric_id": "received_shippers_m", "window": "30d", "bucket": "1d",
                                        "group_by": "header_from_trader", "horizontal": True, "sort": "desc"}),
    ("heatmap", "Pick rate by hour", 2, {"metric_id": "pick_rate", "window": "7d", "bucket": "1h"}),
    ("stacked_bar", "Picks by section", 2, {"metric_id": "pick_shippers_m", "window": "14d", "bucket": "1d",
                                            "group_by": "section"}),
    ("kpi", "Fill rate vs target", 1, {"metric_id": "fill_rate_qty", "window": "7d", "bucket": "1d",
                                       "target": {"kind": "threshold"}}),
    ("kpi", "Picks released vs plan", 1, {"metric_id": "picks_released", "window": "1d", "bucket": "1d",
                                          "target": {"kind": "metric", "metric_id": "plan_pick_shippers_m"},
                                          "variant": "value", "show": "percent"}),
]
# Types with no live source yet: their sample cards.
EXAMPLE_SAMPLES = ["ex_waterfall", "ex_exceptions"]


@router.post("/boards/examples", response_model=BoardResponse)
async def create_examples_board(db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    """The "Chart examples" board: one card of each chart type, bound to live metrics where
    they exist. Made once; asking again returns the board that is there."""
    from app.models.metric import Metric

    existing = (await db.execute(select(Board).options(selectinload(Board.cards))
                                 .where(Board.owner == owner, Board.name == EXAMPLES_BOARD))).scalar_one_or_none()
    if existing:
        return existing
    metrics = set((await db.execute(select(Metric.id))).scalars().all())
    max_pos = await db.scalar(select(func.max(Board.position)).where(Board.owner == owner))
    board = Board(name=EXAMPLES_BOARD, icon="grid", owner=owner,
                  position=(max_pos + 1) if max_pos is not None else 0)
    db.add(board)
    await db.flush()
    pos = 0
    for card_type, title, span, binding in EXAMPLE_CARDS:
        if binding["metric_id"] not in metrics:
            continue
        b = copy.deepcopy(binding)
        if b.get("target", {}).get("kind") == "metric" and b["target"]["metric_id"] not in metrics:
            b.pop("target")
        db.add(Card(board_id=board.id, key="example", type=card_type, title=title, span=span, position=pos,
                    icon={"kpi": "kpi", "line": "line", "bar": "bar", "bullet": "feed", "heatmap": "grid",
                          "stacked_bar": "layers"}[card_type],
                    data=copy.deepcopy(seed.BLANK_DATA[card_type]), metric_binding=b))
        pos += 1
    for key in EXAMPLE_SAMPLES:
        db.add(_card_from_spec(board.id, seed.instantiate(key), pos))
        pos += 1
    await db.commit()
    await db.refresh(board, ["cards"])
    return board


QUESTIONS_BOARD = "Operations questions"


@router.post("/boards/questions", response_model=BoardResponse)
async def create_questions_board(refresh: bool = False, db: AsyncSession = Depends(get_db),
                                 owner: str = Depends(current_user)):
    """The "Operations questions" board: the AI question card's three example questions,
    with hand-written plans (app/ai/insight/seed_cards.py), so it needs no model call to
    plan. A metric step whose metric does not exist is left out, and a card left with no
    step is skipped. Made once; asking again returns the board that is there --
    `refresh=true` gives its seeded example cards (key ai_question, matched by question)
    the current hand-written plans as a new plan version."""
    from app.ai.insight.seed_cards import QUESTION_CARDS
    from app.models.metric import Metric

    metrics = set((await db.execute(select(Metric.id))).scalars().all())

    def plan_of(spec: dict) -> dict:
        plan = copy.deepcopy(spec["plan"])
        plan["steps"] = [s for s in plan["steps"] if s["kind"] == "sql" or s["metric_id"] in metrics]
        return plan

    existing = (await db.execute(select(Board).options(selectinload(Board.cards))
                                 .where(Board.owner == owner, Board.name == QUESTIONS_BOARD))).scalar_one_or_none()
    if existing:
        if refresh:
            by_question = {s["question"]: s for s in QUESTION_CARDS}
            for card in existing.cards:
                if card.key != "ai_question":      # only the seeded examples, never a user's card
                    continue
                spec = by_question.get((card.insight_binding or {}).get("question"))
                if spec is None:
                    continue
                plan = plan_of(spec)
                old = int(((card.insight_binding.get("plan") or {}).get("version")) or 0)
                plan["version"] = max(old + 1, int(plan.get("version") or 1))
                card.insight_binding = {**card.insight_binding, "plan": plan, "plan_status": "ok",
                                        "plan_error": None}
            await db.commit()
            await db.refresh(existing, ["cards"])
        return existing
    max_pos = await db.scalar(select(func.max(Board.position)).where(Board.owner == owner))
    board = Board(name=QUESTIONS_BOARD, icon="sparkles", owner=owner,
                  position=(max_pos + 1) if max_pos is not None else 0)
    db.add(board)
    await db.flush()
    pos = 0
    for spec in QUESTION_CARDS:
        plan = plan_of(spec)
        if not plan["steps"]:
            continue
        db.add(Card(board_id=board.id, key="ai_question", type="insight", title=spec["title"],
                    span=2, position=pos, icon="sparkles", data={},
                    insight_binding={"question": spec["question"], "max_age_s": 900,
                                     "plan": plan, "plan_status": "ok", "plan_error": None}))
        pos += 1
    await db.commit()
    await db.refresh(board, ["cards"])
    return board


@router.delete("/boards/{board_id}", status_code=204)
async def delete_board(board_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    await db.delete(board)   # cards cascade via the relationship + FK ondelete
    await db.commit()


@router.get("/boards/{board_id}/cards", response_model=list[CardResponse])
async def list_cards(board_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    return sorted(board.cards, key=lambda c: c.position)


@router.post("/boards/{board_id}/cards", response_model=CardResponse, status_code=201)
async def add_card(board_id: str, data: CardCreate, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    try:
        spec = seed.instantiate(data.key)
    except KeyError:
        raise HTTPException(404, f"Unknown card key: {data.key}")
    card = _card_from_spec(board.id, spec, _next_position(board))
    db.add(card)
    await db.commit()
    await db.refresh(card)
    return card


@router.patch("/boards/{board_id}/cards", response_model=list[CardResponse])
async def reorder_cards(board_id: str, items: list[ReorderItem],
                        db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    board = await _load_board(db, board_id, owner)
    by_id = {c.id: c for c in board.cards}
    unknown = [item.id for item in items if item.id not in by_id]
    if unknown:
        raise HTTPException(422, f"Cards not on this board: {', '.join(unknown)}")
    # Apply the client's intended positions, then normalize to a dense 0..n-1
    # sequence so a partial or duplicate-valued payload can't leave two cards
    # sharing a position. A full reorder (the frontend's normal case) is a no-op
    # through normalization.
    overrides = {item.id: item.position for item in items}
    # At a tied target position, a card the client explicitly moved wins the slot
    # over one that merely kept its old position; remaining ties fall back to the
    # prior order. Guarantees a deterministic, dense 0..n-1 result.
    ordered = sorted(
        board.cards,
        key=lambda c: (overrides.get(c.id, c.position), 0 if c.id in overrides else 1, c.position),
    )
    for i, c in enumerate(ordered):
        c.position = i
    await db.commit()
    await db.refresh(board, ["cards"])
    return sorted(board.cards, key=lambda c: c.position)


async def _load_card(db: AsyncSession, card_id: str, owner: str) -> Card:
    result = await db.execute(
        select(Card).join(Board, Card.board_id == Board.id)
        .where(Card.id == card_id, Board.owner == owner)
    )
    card = result.scalar_one_or_none()
    if not card:
        raise HTTPException(404, "Card not found")
    return card


@router.patch("/cards/{card_id}", response_model=CardResponse)
async def update_card(card_id: str, data: CardUpdate,
                      db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    card = await _load_card(db, card_id, owner)
    if data.refresh:
        try:
            card.data = seed.instantiate(card.key)["data"]
        except KeyError:
            raise HTTPException(404, f"Unknown card key: {card.key}")
    if data.type is not None and data.type != card.type:
        card.type = data.type
        card.data = copy.deepcopy(seed.BLANK_DATA[data.type])
    if data.title is not None:
        card.title = data.title
    if data.subtitle is not None:
        card.subtitle = data.subtitle
    if data.span is not None:
        card.span = data.span
    if "metric_binding" in data.model_fields_set:
        card.metric_binding = data.metric_binding.model_dump() if data.metric_binding else None
    if "query_binding" in data.model_fields_set:
        card.query_binding = data.query_binding.model_dump() if data.query_binding else None
    if "report_binding" in data.model_fields_set:
        card.report_binding = data.report_binding.model_dump() if data.report_binding else None
    if "insight_binding" in data.model_fields_set:
        card.insight_binding = _merge_insight(card.insight_binding, data.insight_binding)
    _check_binding_fits_type(card.type, card.metric_binding)
    if card.insight_binding and card.type != "insight":
        raise HTTPException(422, "An AI question binding needs an insight card.")
    await db.commit()
    await db.refresh(card)
    return card


def _merge_insight(current: dict | None, update) -> dict | None:
    """A client sets the question and the refresh; the plan stays the server's. A
    changed question drops the plan: it answered a different question."""
    if update is None:
        return None
    out = dict(current or {})
    if out.get("question") != update.question:
        out.update(plan=None, plan_status="none", plan_error=None)
    out.update(question=update.question, max_age_s=update.max_age_s)
    out.setdefault("plan_status", "none")
    return out


def _check_binding_fits_type(card_type: str, binding: dict | None) -> None:
    """A metric binding the card type cannot draw is refused rather than saved: a heatmap's
    two axes are time, so it takes no group_by; a stacked bar's segments are its groups."""
    if not binding:
        return
    if card_type == "heatmap" and binding.get("group_by"):
        raise HTTPException(422, "A heatmap's axes are hour of day and day, so it cannot be grouped; "
                                 "filter it instead.")
    if card_type == "heatmap" and binding.get("bucket") != "1h":
        raise HTTPException(422, "A heatmap needs hourly buckets (bucket 1h).")
    if card_type == "stacked_bar" and not binding.get("group_by"):
        raise HTTPException(422, "A stacked bar needs group_by: its segments are the groups.")
    if card_type == "waterfall":
        raise HTTPException(422, "A waterfall is drawn from a stored query (its steps), not a metric.")


@router.get("/cards/{card_id}/query")
async def run_card_query(card_id: str, as_of: date | None = None,
                         var: list[str] = Query(default=[]),
                         only: str | None = Query(default=None, pattern="^(breached|all)$"),
                         db: AsyncSession = Depends(get_db),
                         owner: str = Depends(current_user)):
    """Execute a card's stored query and return it shaped for the card's type.

    `as_of` and `var=facility:1` (repeatable) are the board's variables, bound to the
    query's placeholders (board_query_params).

    A table card gets TableData; kpi/line/bar/donut get the same data dicts their static
    counterparts render (app/atlas/query_shapes.py). The SQL is re-validated here rather than trusted because it passed once: the
    catalogue changes, and a table that has since been hidden must stop being readable
    through a card created before that.
    """
    import asyncio

    from app.ai.ch_ai import ch_ai_query
    from app.ai.sql_guard import SqlNotAllowed, validate_sql
    from app.models.ai_catalog import AiCatalogTable

    card = await _load_card(db, card_id, owner)
    binding = card.query_binding or {}
    sql = binding.get("sql")
    if not sql:
        raise HTTPException(404, "This card has no stored query.")

    rows = (await db.execute(
        select(AiCatalogTable.database, AiCatalogTable.table_name)
        .where(AiCatalogTable.hidden.is_(False)))).all()
    known = {f"{d}.{t}".lower() for d, t in rows}

    try:
        safe = validate_sql(sql, known)
    except SqlNotAllowed as e:
        raise HTTPException(422, f"The stored query is no longer allowed: {e}")

    # Hand the Postgres connection back before waiting on ClickHouse (card_type and
    # binding are already read): a stalled ClickHouse must not drain the pool.
    from app.api.routes.values import parse_filters
    from app.metrics.tz import ZoneError, tenant_tz
    from app.metrics.window import local_now

    try:
        now = local_now(await tenant_tz(db))
    except ZoneError as e:
        raise HTTPException(500, f"Tenant time zone: {e}")
    today = now.date()
    from app.tenancy import scope_for
    try:
        tenant = (await scope_for(db, owner)).tenant_id
    except HTTPException:
        tenant = None
    params = board_query_params(safe.sql, as_of, parse_filters(var) or {}, today, tenant=tenant,
                                now=now)

    card_type = card.type
    await db.close()
    try:
        result = await asyncio.to_thread(ch_ai_query, safe.sql, params)
    except Exception as e:
        raise HTTPException(503, f"ClickHouse query failed: {e}")

    from app.atlas.query_shapes import ShapeError, shape_result
    rows = [dict(zip(result.columns, row)) for row in result.rows]
    try:
        return shape_result(card_type, list(result.columns), rows,
                            binding.get("shape"), binding.get("columns"),
                            only=only or binding.get("only"))
    except ShapeError as e:
        raise HTTPException(422, f"The stored query no longer fits a {card_type} card: {e}")


@router.post("/cards/{card_id}/duplicate", response_model=CardResponse, status_code=201)
async def duplicate_card(card_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    card = await _load_card(db, card_id, owner)
    board = await _load_board(db, card.board_id, owner)
    # shift everything after the source down one slot, insert the copy right after.
    for c in board.cards:
        if c.position > card.position:
            c.position += 1
    copy_card = Card(
        board_id=card.board_id, key=card.key, type=card.type, title=card.title,
        subtitle=card.subtitle, icon=card.icon, span=card.span,
        position=card.position + 1, data=card.data,
        metric_binding=card.metric_binding, query_binding=card.query_binding,
        report_binding=card.report_binding,
    )
    db.add(copy_card)
    await db.commit()
    await db.refresh(copy_card)
    return copy_card


@router.delete("/cards/{card_id}", status_code=204)
async def delete_card(card_id: str, db: AsyncSession = Depends(get_db), owner: str = Depends(current_user)):
    card = await _load_card(db, card_id, owner)
    await db.delete(card)
    await db.commit()
