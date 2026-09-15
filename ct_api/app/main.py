from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.db import engine, close_connector
from app.models import Base
from app.api.routes import (
    event_types, accumulators, metrics, tags,
    cdc_mappings, entity_trackers, entities, batch_feeds,
    atlas_boards, atlas_alerts, atlas_prefs, atlas_assistant, atlas_groups,
    values, connections, settings, api_clients, api_datasets,
)
from app.api.routes.entities import close_ct_data_connector


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Create tables on startup (use Alembic in production)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        # create_all makes new tables but won't add new columns to an existing
        # table; add atlas_boards.group_id idempotently (Postgres) for groups.
        try:
            await conn.exec_driver_sql(
                "ALTER TABLE atlas_boards ADD COLUMN IF NOT EXISTS group_id VARCHAR(50)")
        except Exception:
            pass
        try:
            await conn.exec_driver_sql(
                "ALTER TABLE atlas_cards ADD COLUMN IF NOT EXISTS metric_binding JSON")
        except Exception:
            pass
        try:
            await conn.exec_driver_sql(
                "ALTER TABLE batch_feeds ADD COLUMN IF NOT EXISTS source_connection_id VARCHAR(50)")
            await conn.exec_driver_sql(
                "ALTER TABLE batch_feeds ADD COLUMN IF NOT EXISTS target_connection_id VARCHAR(50)")
        except Exception:
            pass

    from app.seed_connections import seed_connections
    from app.db import async_session
    try:
        async with async_session() as session:
            await seed_connections(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("connection seed failed (non-fatal)")

    try:
        from app.event_connection import refresh_event_clickhouse
        async with async_session() as session:
            await refresh_event_clickhouse(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("event clickhouse resolve failed (non-fatal)")

    yield
    await engine.dispose()
    await close_connector()
    await close_ct_data_connector()


app = FastAPI(
    title="Control Tower Config API",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(event_types.router, prefix="/api/v1")
app.include_router(accumulators.router, prefix="/api/v1")
app.include_router(metrics.router, prefix="/api/v1")
app.include_router(values.router, prefix="/api/v1")
app.include_router(tags.router, prefix="/api/v1")
app.include_router(cdc_mappings.router, prefix="/api/v1")
app.include_router(entity_trackers.router, prefix="/api/v1")
app.include_router(entities.router, prefix="/api/v1")
app.include_router(batch_feeds.router, prefix="/api/v1")
app.include_router(atlas_boards.router, prefix="/api/v1")
app.include_router(atlas_groups.router, prefix="/api/v1")
app.include_router(atlas_alerts.router, prefix="/api/v1")
app.include_router(atlas_prefs.router, prefix="/api/v1")
app.include_router(atlas_assistant.router, prefix="/api/v1")
app.include_router(connections.router, prefix="/api/v1")
app.include_router(settings.router, prefix="/api/v1")
app.include_router(api_clients.router, prefix="/api/v1")
app.include_router(api_datasets.router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {"status": "ok"}
