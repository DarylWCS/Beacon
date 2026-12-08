import asyncio
import logging
import os
from contextlib import asynccontextmanager
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from app.db import engine, close_connector
from app.models import Base
from app.api.routes import (
    event_types, accumulators, metrics, tags,
    cdc_mappings, batch_feeds,
    atlas_boards, atlas_alerts, atlas_prefs, atlas_assistant, atlas_assistant_stream,
    atlas_groups, insight,
    values, connections, settings, api_clients, api_datasets, reports, tenants, budgets,
    parameters, odata, schema,
)


# A startup step that talks to the designated ClickHouse (often ClickHouse Cloud, which
# can take minutes to wake from idle) gets this long before ct-api starts without it.
# Both such steps are non-fatal and done again later, so waiting longer only delays the
# API; on 2026-10-16 an idle Cloud service held startup for about five minutes.
STARTUP_CH_TIMEOUT_S = float(os.getenv("CT_STARTUP_CH_TIMEOUT_S", "30"))


async def _bounded_startup_step(what: str, step, timeout_s: float | None = None) -> bool:
    """Run one non-fatal startup step with a time limit. False if it failed or ran out of
    time; either is logged, and startup carries on. A step run in a thread keeps running
    after the limit (a thread cannot be cancelled), which is harmless for idempotent DDL."""
    timeout_s = STARTUP_CH_TIMEOUT_S if timeout_s is None else timeout_s
    log = logging.getLogger("ct_api")
    try:
        await asyncio.wait_for(step, timeout_s)
        return True
    except TimeoutError:
        log.warning("%s did not finish within %.0fs; starting without it", what, timeout_s)
    except Exception:
        log.exception("%s failed (non-fatal)", what)
    return False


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
            "ALTER TABLE atlas_cards ADD COLUMN IF NOT EXISTS report_binding JSON",
            "ALTER TABLE atlas_cards ADD COLUMN IF NOT EXISTS insight_binding JSON",
            "ALTER TABLE tenants ADD COLUMN IF NOT EXISTS insight_daily_tokens INTEGER",
            "ALTER TABLE atlas_boards ADD COLUMN IF NOT EXISTS variables JSON",
            # ct-odata client settings (alembic 019).
            "ALTER TABLE api_clients ADD COLUMN IF NOT EXISTS odata_page_size INTEGER NOT NULL DEFAULT 10000",
            "ALTER TABLE api_clients ADD COLUMN IF NOT EXISTS max_window_days INTEGER NOT NULL DEFAULT 92",
            "ALTER TABLE api_clients ADD COLUMN IF NOT EXISTS tenant_db VARCHAR(100) NOT NULL DEFAULT 'ct_reporting'",
            # Schema manager Phase 2 (alembic 020): the Houseplant ledger as last read.
            "ALTER TABLE schema_targets ADD COLUMN IF NOT EXISTS ledger JSON",
            # Schema manager Phase 4 (alembic 021): glossary aliases, edited in ct-config.
            "ALTER TABLE ai_glossary ADD COLUMN IF NOT EXISTS aliases JSON DEFAULT '[]'",
            "ALTER TABLE ai_glossary ADD COLUMN IF NOT EXISTS updated_by VARCHAR(100)",
            # The chart types of 2026-10-16 (alembic 017) and the AI question card
            # (018); create_all does not change the check on an existing table.
            "ALTER TABLE atlas_cards DROP CONSTRAINT IF EXISTS atlas_cards_type_check",
            "ALTER TABLE atlas_cards ADD CONSTRAINT atlas_cards_type_check "
            "CHECK (type in ('kpi','line','bar','donut','table','form','bullet','heatmap','stacked_bar','waterfall','insight'))",
            # Cards may span 1-4 columns of the board (was 1-2); create_all does not
            # change the check on an existing table.
            "ALTER TABLE atlas_cards DROP CONSTRAINT IF EXISTS atlas_cards_span_check",
            "ALTER TABLE atlas_cards ADD CONSTRAINT atlas_cards_span_check "
            "CHECK (span BETWEEN 1 AND 4)",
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
            # metric definitions (alembic/versions/012_metric_definitions.py): each measure
            # becomes ct_reporting.kv_<id>. Existing rows default to today's behaviour:
            # event source, timestamp, hourly, draft until first built.
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS source_kind VARCHAR(10) NOT NULL DEFAULT 'event'",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS source_view VARCHAR(100)",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS value_column VARCHAR(100)",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS time_column VARCHAR(100) NOT NULL DEFAULT 'timestamp'",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS detail_level VARCHAR(4) NOT NULL DEFAULT '1h'",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS is_snapshot BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS build_status VARCHAR(10) NOT NULL DEFAULT 'draft'",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS build_error TEXT",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS built_at TIMESTAMPTZ",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS built_mode VARCHAR(10)",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS refresh_minutes INTEGER",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS owner VARCHAR(100)",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS definition TEXT",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS standard_ref VARCHAR(20)",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS definition_version INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS changed_at TIMESTAMPTZ",
            "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS compare_last_year BOOLEAN NOT NULL DEFAULT FALSE",
            "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS owner VARCHAR(100)",
            "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS standard_ref VARCHAR(20)",
            "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS definition_version INTEGER NOT NULL DEFAULT 1",
            "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS changed_at TIMESTAMPTZ",
            # per-company thresholds (alembic/versions/014_company_thresholds.py)
            "ALTER TABLE metrics ADD COLUMN IF NOT EXISTS company_thresholds JSON NOT NULL DEFAULT '[]'",
            # preaggregate becomes three-way: NULL = automatic. One-shot: only while the
            # column is still NOT NULL, so a measure later forced off stays off.
            "DO $$ BEGIN "
            "IF (SELECT is_nullable FROM information_schema.columns "
            "    WHERE table_name = 'accumulators' AND column_name = 'preaggregate') = 'NO' THEN "
            "  ALTER TABLE accumulators ALTER COLUMN preaggregate DROP NOT NULL; "
            "  ALTER TABLE accumulators ALTER COLUMN preaggregate DROP DEFAULT; "
            "  UPDATE accumulators SET preaggregate = NULL WHERE preaggregate = FALSE; "
            "END IF; END $$",
            "ALTER TABLE accumulators DROP CONSTRAINT IF EXISTS accumulators_source_kind_check",
            "ALTER TABLE accumulators ADD CONSTRAINT accumulators_source_kind_check "
            "CHECK (source_kind IN ('event','view'))",
            "ALTER TABLE accumulators DROP CONSTRAINT IF EXISTS accumulators_detail_level_check",
            "ALTER TABLE accumulators ADD CONSTRAINT accumulators_detail_level_check "
            "CHECK (detail_level IN ('1m','15m','1h','1d'))",
            "ALTER TABLE accumulators DROP CONSTRAINT IF EXISTS accumulators_build_status_check",
            "ALTER TABLE accumulators ADD CONSTRAINT accumulators_build_status_check "
            "CHECK (build_status IN ('draft','live','error'))",
            # budgets (alembic/versions/016_budgets.py): create_all makes the tables; the
            # first-day-of-period rule needs EXTRACT(isodow), so it is Postgres-only here.
            "ALTER TABLE budgets DROP CONSTRAINT IF EXISTS budgets_period_start_check",
            "ALTER TABLE budgets ADD CONSTRAINT budgets_period_start_check CHECK ("
            "(period_type <> 'month' OR EXTRACT(day FROM period_start) = 1) "
            "AND (period_type <> 'week' OR EXTRACT(isodow FROM period_start) = 1))",
            "ALTER TABLE accumulators DROP CONSTRAINT IF EXISTS accumulators_refresh_minutes_check",
            "ALTER TABLE accumulators ADD CONSTRAINT accumulators_refresh_minutes_check "
            "CHECK (refresh_minutes IS NULL OR refresh_minutes BETWEEN 1 AND 1440)",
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

    # Tenant registry (alembic/versions/013_tenants.py): the deployment's tenant, with
    # the zone the old tenant_timezone setting held, and the default user in it.
    try:
        from app.tenancy import seed_tenants
        async with async_session() as session:
            await seed_tenants(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("tenant seed failed (non-fatal)")

    try:
        from app.reports.seed import seed_reports
        async with async_session() as session:
            await seed_reports(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("report seed failed (non-fatal)")

    try:
        from app.odata.seed import seed_dimension_views
        async with async_session() as session:
            await seed_dimension_views(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("OData view seed failed (non-fatal)")

    try:
        from app.schema.catalogue import seed_domains
        async with async_session() as session:
            await seed_domains(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("catalogue domain seed failed (non-fatal)")

    try:
        from app.budgets.seed import seed_budget_activities
        async with async_session() as session:
            await seed_budget_activities(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("budget activity seed failed (non-fatal)")

    try:
        from app.ai.insight.seed_cards import seed_examples
        async with async_session() as session:
            await seed_examples(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("AI question example seed failed (non-fatal)")

    try:
        from app.parameters.sync import seed_parameters
        async with async_session() as session:
            await seed_parameters(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("parameter seed failed (non-fatal)")

    try:
        from app.event_connection import refresh_event_clickhouse
        async with async_session() as session:
            await refresh_event_clickhouse(session)
    except Exception:
        import logging
        logging.getLogger("ct_api").exception("event clickhouse resolve failed (non-fatal)")

    # The budget copy's table and tenant policy (app/budgets/ddl.py), on the server the
    # measures are built on, so a fresh server needs no manual step (plan B13). After the
    # event connection is resolved, which is what points the builder there.
    # Retried on the first budget push if it does not finish here.
    from app.budgets import sync as budget_sync
    from app.metrics.ch_builder import Builder
    await _bounded_startup_step("budget table ensure",
                                asyncio.to_thread(budget_sync.ensure, Builder()))
    # The parameters' copy (app/parameters/ddl.py), the same way, then any rows still
    # pending -- the seed's included -- so dv_parameter has them without a manual resync.
    from app.parameters import sync as parameter_sync

    async def _parameters():
        await asyncio.to_thread(parameter_sync.ensure, Builder())
        async with async_session() as session:
            await parameter_sync.resync(session, Builder())
    await _bounded_startup_step("parameter table ensure", _parameters())

    # The tables behind kv__thresholds and kv__metrics (app/metrics/support_ddl.py), then
    # the same work a metric save does: push one set and write the four kv__ support views.
    # So a new or restored server has the rows, a change made straight in Postgres while
    # ct-api was down is caught, and a server whose views still hold their rows as VALUES
    # (the shape before 7 Dec 2026) is brought over by a restart. The push is skipped when
    # nothing changed; the view statements are idempotent.
    from app.metrics import support_sync

    async def _metric_support():
        await asyncio.to_thread(support_sync.ensure, Builder())
        async with async_session() as session:
            from app.metrics.catalog import regenerate
            await regenerate(session, Builder())
    await _bounded_startup_step("metric support table ensure", _metric_support())

    # Rewrite ct_admin.tenant_users from the reader registry, so a new or restored
    # ClickHouse server gets the mapping without waiting for the next change. After the
    # event connection is resolved: that is the server the policies live on.
    # Done again on every reader change; the nightly check reports a missing mapping.
    from app.clickhouse import ch_admin
    from app.tenant_sync import sync_tenant_readers

    async def _sync_readers():
        async with async_session() as session:
            await sync_tenant_readers(session, ch_admin)
    await _bounded_startup_step("tenant reader sync", _sync_readers())

    # rv_ rows for ct-odata need ClickHouse, so they are seeded once it is resolved;
    # insert-only, so this only adds views that are new since the last start.
    from app.odata.seed import seed_detail_views

    async def _odata_detail():
        from app.clickhouse import ch_query as _ch_query
        async with async_session() as session:
            await seed_detail_views(session, _ch_query)
    await _bounded_startup_step("OData detail view seed", _odata_detail())

    # Nightly tenant isolation check (app/tenant_check.py); CT_TENANT_CHECK_AT="" turns it off.
    from app.tenant_check import RUN_AT, nightly_loop
    from app.clickhouse import ch_query
    nightly = asyncio.create_task(nightly_loop(async_session, ch_query)) if RUN_AT else None

    # The schema manager's registry (app/schema/registry.py), from clickhouse/schema/ and
    # the configuration, then its nightly check of every target at CT_SCHEMA_CHECK_AT
    # ("" turns it off). Postgres only here; the check itself talks to ClickHouse.
    from app.schema import check as schema_check, registry as schema_registry
    from app.schema.targets import client_for as schema_client_for

    async def _schema_registry():
        async with async_session() as session:
            await schema_registry.sync(session)
    await _bounded_startup_step("schema registry sync", _schema_registry())
    schema_nightly = (asyncio.create_task(schema_check.nightly_loop(async_session, schema_client_for))
                      if schema_check.RUN_AT else None)
    # Is ClickHouse still the set ct_config would write (app/metrics/support_sync.py)?
    # Same clock as the schema check, and the same switch turns it off.
    metric_sync_nightly = (asyncio.create_task(support_sync.nightly_loop(async_session, Builder))
                           if schema_check.RUN_AT else None)
    yield
    if nightly:
        nightly.cancel()
    if schema_nightly:
        schema_nightly.cancel()
    if metric_sync_nightly:
        metric_sync_nightly.cancel()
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
app.include_router(insight.router, prefix="/api/v1")
app.include_router(connections.router, prefix="/api/v1")
app.include_router(settings.router, prefix="/api/v1")
app.include_router(api_clients.router, prefix="/api/v1")
app.include_router(api_datasets.router, prefix="/api/v1")
app.include_router(reports.router, prefix="/api/v1")
app.include_router(tenants.router, prefix="/api/v1")
app.include_router(budgets.router, prefix="/api/v1")
app.include_router(budgets.activities_router, prefix="/api/v1")
app.include_router(parameters.router, prefix="/api/v1")
app.include_router(odata.router, prefix="/api/v1")
app.include_router(schema.router, prefix="/api/v1")


@app.get("/health")
async def health():
    return {"status": "ok"}
