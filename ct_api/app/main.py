from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.db import engine, close_connector
from app.models import Base
from app.api.routes import (
    event_types, accumulators, metrics, tags,
    cdc_mappings, batch_feeds,
    atlas_boards, atlas_alerts, atlas_prefs, atlas_assistant, atlas_assistant_stream,
    atlas_groups,
    values, connections, settings, api_clients, api_datasets,
)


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
        # Beacon assistant (see alembic/versions/004_ai_catalog_and_chat.py). create_all
        # above makes the new ai_*/atlas_chat_* tables; these add the column it cannot add
        # to an existing table, plus Postgres-only search accelerators. The catalogue is
        # ranked in Python (app/ai/search.py), so the GIN indexes are an optimisation and
        # their absence on SQLite changes nothing.
        for sql in (
            "ALTER TABLE atlas_cards ADD COLUMN IF NOT EXISTS query_binding JSON",
            "CREATE INDEX IF NOT EXISTS ai_catalog_tables_search_idx "
            "ON ai_catalog_tables USING gin (to_tsvector('english', search_text))",
            "CREATE INDEX IF NOT EXISTS ai_catalog_columns_search_idx "
            "ON ai_catalog_columns USING gin (to_tsvector('english', search_text))",
            "CREATE INDEX IF NOT EXISTS ai_query_examples_search_idx "
            "ON ai_query_examples USING gin (to_tsvector('english', search_text))",
            # One default provider, enforced by the database rather than by app code.
            "CREATE UNIQUE INDEX IF NOT EXISTS ai_providers_one_default_idx "
            "ON ai_providers (is_default) WHERE is_default",
        ):
            try:
                await conn.exec_driver_sql(sql)
            except Exception:
                pass
        # batch_feeds: cdc load mode (see alembic/versions/002_cdc_replica_feeds.py).
        # Each statement is idempotent or tolerates re-run; ADD CONSTRAINT after a
        # DROP IF EXISTS raises on a concurrent second boot, which the except swallows.
        for sql in (
            # connections: allow the csv type (CSV snapshot feeds, 2026-09-29). create_all
            # does not change the check on an existing table.
            "ALTER TABLE connections DROP CONSTRAINT IF EXISTS connections_conn_type_check",
            "ALTER TABLE connections ADD CONSTRAINT connections_conn_type_check "
            "CHECK (conn_type IN ('db2','postgres','snowflake','clickhouse','csv'))",
            "ALTER TABLE batch_feeds ADD COLUMN IF NOT EXISTS keep_history BOOLEAN NOT NULL DEFAULT TRUE",
            "ALTER TABLE batch_feeds ADD COLUMN IF NOT EXISTS retention_months INTEGER",
            "ALTER TABLE batch_feeds ALTER COLUMN schedule_cron DROP NOT NULL",
            "ALTER TABLE batch_feeds DROP CONSTRAINT IF EXISTS batch_feeds_load_mode_check",
            "ALTER TABLE batch_feeds ADD CONSTRAINT batch_feeds_load_mode_check "
            "CHECK (load_mode IN ('full_refresh','incremental','snapshot_append','cdc'))",
            "ALTER TABLE batch_feeds DROP CONSTRAINT IF EXISTS batch_feeds_cdc_schedule_check",
            "ALTER TABLE batch_feeds ADD CONSTRAINT batch_feeds_cdc_schedule_check "
            "CHECK (load_mode = 'cdc' OR schedule_cron IS NOT NULL)",
            "ALTER TABLE batch_feeds DROP CONSTRAINT IF EXISTS batch_feeds_cdc_target_check",
            "ALTER TABLE batch_feeds ADD CONSTRAINT batch_feeds_cdc_target_check "
            "CHECK (load_mode <> 'cdc' OR (target_type = 'clickhouse' AND cardinality(primary_key_columns) > 0))",
            # measures (alembic/versions/003_retire_entity_tracking.py): pre-aggregation flag,
            # clear filters that referenced a column the _raw tables never had, and drop the
            # retired entity-tracking tables. ct_data.entities is dropped by hand (see 003).
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS preaggregate BOOLEAN NOT NULL DEFAULT FALSE",
            "UPDATE accumulators SET filter = '' WHERE filter LIKE '%event_type%'",
            "DROP TABLE IF EXISTS entity_states",
            "DROP TABLE IF EXISTS entities",
            "DROP TABLE IF EXISTS entity_trackers",
        ):
            try:
                await conn.exec_driver_sql(sql)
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
app.include_router(batch_feeds.router, prefix="/api/v1")
app.include_router(atlas_boards.router, prefix="/api/v1")
app.include_router(atlas_groups.router, prefix="/api/v1")
app.include_router(atlas_alerts.router, prefix="/api/v1")
app.include_router(atlas_prefs.router, prefix="/api/v1")
app.include_router(atlas_assistant.router, prefix="/api/v1")
app.include_router(atlas_assistant_stream.router, prefix="/api/v1")
app.include_router(connections.router, prefix="/api/v1")
app.include_router(settings.router, prefix="/api/v1")
app.include_router(api_clients.router, prefix="/api/v1")
app.include_router(api_datasets.router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {"status": "ok"}
