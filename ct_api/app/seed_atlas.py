"""Idempotent seed for Atlas Ops: creates the 3 initial boards (with cards) and
the 5 alerts for the default user, if none exist. Run: python -m app.seed_atlas"""
import asyncio
from sqlalchemy import select

from app.db import async_session, engine, close_connector
from app.models import Base
from app.models.atlas import Board, Card, Alert, AlertRead
from app.atlas import seed
from app.atlas.deps import DEFAULT_USER


async def run() -> None:
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async with async_session() as db:
        has_board = await db.scalar(select(Board.id).where(Board.owner == DEFAULT_USER).limit(1))
        if has_board is None:
            for bpos, bspec in enumerate(seed.INITIAL_BOARD_SPECS):
                board = Board(name=bspec["name"], icon=bspec["icon"], owner=DEFAULT_USER, position=bpos)
                db.add(board)
                await db.flush()
                for cpos, key in enumerate(bspec["keys"]):
                    spec = seed.instantiate(key)
                    db.add(Card(board_id=board.id, key=spec["key"], type=spec["type"],
                                title=spec["title"], subtitle=spec.get("subtitle"),
                                icon=spec.get("icon"), span=spec.get("span", 1),
                                position=cpos, data=spec["data"]))
            print(f"Seeded {len(seed.INITIAL_BOARD_SPECS)} boards")
        else:
            print("Boards already present — skipping board seed")

        has_alert = await db.scalar(select(Alert.id).limit(1))
        if has_alert is None:
            for pos, a in enumerate(seed.ALERTS):
                db.add(Alert(id=a["id"], sev=a["sev"], icon=a["icon"], title=a["title"],
                             meta=a["meta"], time_label=a["time"], position=pos, detail=a["detail"]))
                if not a["unread"]:
                    db.add(AlertRead(alert_id=a["id"], owner=DEFAULT_USER))
            print(f"Seeded {len(seed.ALERTS)} alerts")
        else:
            print("Alerts already present — skipping alert seed")

        await db.commit()

    await engine.dispose()
    await close_connector()


if __name__ == "__main__":
    asyncio.run(run())
