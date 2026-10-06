# Metric Definitions in ClickHouse — Development Specification and Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Phase 0 is decisions; Phases 1–6 deliver the pilot; Phase 7 is gated on measured refresh time.

**Goal:** Define each measure once in the Config UI and turn it, on save, into a ClickHouse view `ct_reporting.kv_<id>` that Beacon (`GET /values`) and Power BI both read. Any measure a metric uses is pre-aggregated into `ct_metric.agg_<id>` by a refreshable materialized view, behind the same `kv_` view. Every consumer sees how fresh the number is, and the same thresholds. Metric formulas stay in `formula.py` for Beacon and are exported as DAX for Power BI. Replica data (`dv_` / `rv_` views) becomes a measure source alongside event tables.

**Architecture:** No new services. `ct-api` gains a DDL generator (`ddl.py`), a builder that runs it as a new restricted ClickHouse user (`ct_metric_builder`), generated catalogue, status and threshold views (`catalog.py`), a rewritten `sql.py` that reads `kv_` views instead of `_raw` tables, and a DAX exporter. The reporting build gains step 60 (rebuild every `kv_` view, run nightly as a check) and `dv_warehouse`. `ct_config` gets the measure form; `ct_ui` (Beacon) reads breakdowns, freshness and threshold status from the API.

**Tech Stack:** Python 3.12 / FastAPI / SQLAlchemy async (ct-api), React 19 + TypeScript (ct_config, ct_ui), ClickHouse 26.9.1 (`CREATE OR REPLACE VIEW … SQL SECURITY DEFINER`, refreshable materialized views, query cache), Docker Compose, pytest.

**Spec:** `docs/superpowers/specs/2026-09-30-metric-definitions-design.md`
**Review applied:** `2026-10-03-metric-definitions-review.md` (repo root), see *Review of 3 Oct 2026*.

**Revision history**

| Date | Change |
|---|---|
| 2026-10-02 | First version. |
| 2026-10-03 | Review applied: pre-aggregation by default for measures a metric uses (D4); freshness signal; period-to-date comparison; Power BI-safe types and DirectQuery; metric metadata and catalogue; thresholds in ClickHouse; refresh operations; query cache; DST zones refused; weekly and monthly buckets; tenant predicate from day one; hashed builder password. Old Phase 7 folded into Phase 1; new Phase 7 is the hot/cold split. Tasks renumbered. |
| 2026-10-03 | Owner decisions: D10 stale threshold of two refresh intervals; pilot fill-rate thresholds confirmed. |
| 2026-10-03 | Owner decisions: D1 view prefix `kv_` (support views `kv__`); D2–D9 defaults accepted. All Phase 0 decisions settled. |

**Checked against the running stack on 2026-10-02 and 2026-10-03:** ClickHouse 26.9.1.1207, server time zone UTC; `ct_reporting` holds the 14 `dv_` views and `dv_calendar`; roles `ct_powerbi_reader` and `ct_app_reader` exist; users `ct`, `ct_ai`, `test_analyst`. Four measures exist (`pick_qty`, `pick_qty_section`, `whse_demand`, `smoke_pick_count`, all event-sourced) and three metrics (`smoke_picks`, `s4_picks_validated`, `total_demand`), none with thresholds. Local row counts: `dv_shipment_line` 400,000; `dv_task` 221,851; `dv_labour_session` 11,948; `ct_events.perform_a_pick_raw` **0**. Verified on the server on 3 Oct: `REFRESH EVERY 2 MINUTE RANDOMIZE FOR 30 SECOND SETTINGS refresh_retries = 3 TO <table> (<columns>)` parses and refreshes; `count()` and `uniqExact()` return `UInt64`; `sum()` of a `Decimal(7,1)` returns `Decimal(38, 1)`; `toStartOfWeek` / `toStartOfMonth` return `Date`; the query cache settings exist; `system.view_refreshes` has `status`, `last_success_time`, `last_success_duration_ms`, `next_refresh_time`, `exception`, `retry`.

---

## Design review — amendments this plan assumes

The design is sound and the plan follows it. These are the places where the code or the data disagree with the document, or where the document leaves a gap that would surface during implementation. None changes the architecture.

| # | Finding | Resolution carried into the plan |
|---|---|---|
| **A1** | **The `bucket` column would mix two time semantics.** 6.3 derives `bucket` as `toDateTime(header_ship_date)` for `dv_` Date columns (midnight *UTC*, epoch 1790726400 for 2026-09-30) and 6.8 as `toStartOfHour(toTimeZone(timestamp, 'Africa/Johannesburg'))` for events (a zone-labelled `DateTime` whose epoch is the true instant). Verified on the server: the two display the same wall-clock but differ by two hours in epoch, so `/values` filtering both with one UTC `{start}` misaligns day measures against hour measures. | **Rule: `bucket` is tenant-local wall-clock stored as a time-zone-naive `DateTime`, in every view.** `dv_` Date and DateTime columns are already local wall-clock. Event timestamps (UTC) are shifted with `toDateTime(timestamp + toIntervalSecond(timeZoneOffset(toTimeZone(timestamp, '<tz>'))))`, verified to yield a plain `DateTime` with the local wall-clock. `/values` converts its UTC window to local wall-clock before binding. Valid only for zones without daylight saving; see R9. |
| **A2** | **Step 60 cannot import `ddl.py`**, and step 90 is pure SQL and cannot know which measures are `live`. | `ct-api` exposes `POST /accumulators/build`, `GET /accumulators/{id}/ddl` and `GET /accumulators/{id}/reconcile`. Step 60 is a thin script over those endpoints. Step 90 keeps shape checks only. |
| **A3** | **Beacon computes breakdowns client-side** (`ct_ui/src/lib/groupable.ts`) and sends display names (`group_by=Warehouse`). | `MetricResponse` gains computed `breakdowns` and `detail_level`. `/values` resolves `group_by` against both the conformed name and the source field, slug-compared, so existing bindings keep working. |
| **A4** | **AVG parts with a Nullable column.** `n = count()` makes `sum(total)/sum(n)` differ from `avg(col)` when the column has NULLs. | `n = count(<col>)` for SUM and AVG, `count()` for COUNT and DISTINCT. The review confirms this. |
| **A5** | **Nullable time columns** (`dv_task.completed_ts`, `dv_labour_session.started_ts`). | Always `<time_column> IS NOT NULL`, and `assumeNotNull()` in the bucket expression, so `bucket` is non-null. |
| **A6** | **Beacon's assistant previews metrics as `ct_ai`**, which has no grant on `ct_reporting`. | `GRANT ct_app_reader TO ct_ai`. |
| **A7** | **The AI `create_measure` tool bypasses the build.** | The tool calls the same builder and returns `build_status`; it learns the view-source parameters. |
| **A8** | **`whse_demand` will not build.** Its breakdown `Ship Date` is not a column of `ct_events.shipment_line_raw`. It feeds the `total_demand` card. | Test-then-replace records the error; Task 10 fixes the breakdown. |
| **A9** | **The `pick_qty` pilot has no data locally.** | The event-path pilot runs where pick events exist, or after a simulator run. |
| **A10** | **Display names become DAX measure names.** | Unique among measures and among metrics, no `[` or `]`; 422 / 409 on save. A metric may share a measure's name, because a metric that is one measure naturally takes its name; the DAX export then suffixes the base measure ` (base)`. *Relaxed while building, 3 Oct 2026: requiring names to differ across both kinds refused that common case.* |
| **A11** | **Pre-aggregation does not need `AggregatingMergeTree`.** A refreshable view without `APPEND` recomputes and swaps the whole target, and the stored parts are already re-aggregable. | Plain `MergeTree` targets with `allow_nullable_key = 1`. Refreshable only, never insert-triggered; sources via `FINAL`. |
| **A12** | **`preaggregate` already exists** on `accumulators`. | Reused as an override; the default now comes from R1. |
| **A13** | **Nothing stores the tenant time zone.** | `app_settings` key `tenant_timezone`, default `CT_TENANT_TZ` (`Africa/Johannesburg`). A change rebuilds every view. |
| **A14** | **Delete and id rules unspecified.** | `DELETE` returns 409 listing the metrics; id grammar `^[a-z][a-z0-9_]{0,59}$`. |
| **A15** | **Whole-bucket windows change what "now" means.** | D8: include the in-progress bucket, mark it partial, and compare period-to-date (R3). |
| **A16** | **`dv_warehouse` has a natural source:** `ct_master.v_scwt_whse_parms`, one row per `cpy_cd, facl, whse`. | Step 40 builds it. Event measures without `facility_code` get no `warehouse_key`. |
| **A17** | **Beacon does not colour by thresholds today.** `MetricValue` in `ct_ui/src/types/card.ts` carries no status, and no Beacon code reads `metrics.thresholds`. | `/values` evaluates the parsed thresholds and returns `rag`. Beacon colours from it; Power BI reads the same rules from `kv__thresholds` (R6). |

---

## Review of 3 Oct 2026 — what changed

The review (`2026-10-03-metric-definitions-review.md`) keeps the approach and adds twelve recommendations. All twelve are adopted. Where its example SQL had a defect, the plan uses the corrected form listed under *Corrections*.

### Adopted

| # | Recommendation | Where in the plan |
|---|---|---|
| **R1** | Pre-aggregate by default for any measure a card or Power BI uses. `refresh_minutes` 2 for sub-daily measures, 60 for daily measures. Split hot and cold when a refresh takes over half its interval. | D4; `preaggregate` becomes auto / on / off (Task 1); pre-aggregation DDL moves into Task 2 and the builder (Task 4); hot/cold split is Phase 7 (Task 20) |
| **R2** | Freshness signal: `kv__status` view, `as_of` and `age_seconds` from `/values`, "as of" on each tile and grey when stale, step 60 `check` fails on a refresh exception and runs nightly. | Task 5, Task 8, Task 13, Task 15 |
| **R3** | Include the in-progress bucket, flag it partial, and compare to the same elapsed point of the previous window. | D8, Task 6, Task 8, Task 13 |
| **R4** | Power BI-safe types in the views (`Int64`, `Float64`); DirectQuery. | Task 2 (`pbi_safe`), Task 17 |
| **R5** | Owner, definition, standard reference and definition version on measures and metrics; `kv__catalog` view; version in the DAX header. | Task 1, Task 4, Task 5, Task 16 |
| **R6** | Thresholds in ClickHouse keyed `(metric_id, warehouse_key, effective_from)`; `kv__thresholds`. | Task 1, Task 5, Task 8, Task 17 |
| **R7** | `RANDOMIZE FOR`, `refresh_retries = 3`, explicit column lists; document the restart storm on the Docker stack. | Task 2, Task 19 |
| **R8** | Query cache for Beacon reads. | Task 8 |
| **R9** | Refuse zones with daylight saving until decided. | D7, Task 6 |
| **R10** | Weekly and monthly buckets. | Task 6, Task 7, Task 13 |
| **R11** | Tenant predicate on every pre-aggregated `kv_` view now. | D5, Task 2 |
| **R12** | `sha256_password` for the builder. | Task 3 (used everywhere, local included: no reason to differ) |

### Corrections to the review's examples

| # | Review text | Problem | Plan uses |
|---|---|---|---|
| **C1** | `kv__status`: `replaceOne(view, 'agg_', '') AS measure_id` over `system.view_refreshes`. | `view` is the MV name `agg_<id>_mv` (or `_hot_mv` / `_cold_mv`), so the id comes out as `<id>_mv`. Measures with a plain view have no row at all, so they vanish from the status. | `replaceRegexpOne(view, '^agg_(.+?)(_hot\|_cold)?_mv$', '\\1')`, grouped per measure, with `kv__catalog` `LEFT JOIN`ed to it so every measure has a row (Task 5). |
| **C2** | Hot/cold split filters `bucket >= toStartOfDay(now('<tz>') - INTERVAL 7 DAY)` in the hot view and `<` the same expression in the cold one. | Two defects. `toStartOfDay(now('<tz>'))` is a zone-labelled `DateTime` compared against the naive local `bucket`, so the boundary is two hours out (A1). And the cold view refreshes once a day while the boundary moves at local midnight, so between midnight and the cold refresh one day is in neither table. | The cold table stores the boundary it used (`_boundary`); the hot view covers one extra day; the `kv_` view takes hot rows from the cold boundary onwards. Local midnight is computed with the A1 expression (Task 20). |
| **C3** | `ALTER SETTINGS PROFILE ct_app_reader_profile …` | No such profile exists, and `/values` runs as `ct`, not as a `ct_app_reader` user, so a profile on that role would never apply. The previous-window bound in R3 moves with every second, so it would never hit the cache. | Query cache settings passed per query by `service.py`; the elapsed time in the period-to-date bound is floored to the minute (Task 8). |
| **C4** | Thresholds exported "with the same shape". | `metrics.thresholds` is free text (`"> 15"`). Power BI cannot evaluate a string rule. | Thresholds validated on save as `<op> <number>` and exported parsed: `red_op, red_value, amber_op, amber_value, green_op, green_value` (Task 1, Task 5). |
| **C5** | `toFloat64(sum(<col>)) AS total`. | Reconciliation compared exact decimals; with `Float64` an exact `=` can fail on large sums. | Reconcile compares with a relative tolerance of 1e-9 (Task 4). |
| **C6** | Status view reads `system.view_refreshes`. | The plan revoked `system.*` from the builder, which is the definer of `kv__status`. | `GRANT SELECT ON system.view_refreshes TO ct_metric_builder` after the revoke (Task 3). |
| **C7** | New `kv__catalog`, `kv__status`, `kv__thresholds` views. | Step 60's orphan check ("every `kv_` view has a measure") and step 90's shape check ("every `kv_` view has `bucket`") would flag them. | Both checks exclude names starting `kv__` (Task 14, Task 15). |

---

## File Map

### New

| File | Responsibility |
|---|---|
| `ct_api/app/metrics/ddl.py` | Pure SQL generation: measure spec → `SELECT`, view DDL, pre-aggregation table / refreshable MV DDL, hot/cold DDL (Phase 7), `pbi_safe` casts |
| `ct_api/app/metrics/builder.py` | Validate → probe → create (plain or pre-aggregated) → persist `build_status`; drop; reconcile; source catalogue; auto pre-aggregation rule |
| `ct_api/app/metrics/catalog.py` | Generate `kv__catalog`, `kv__status`, `kv__thresholds` after every build |
| `ct_api/app/metrics/ch_builder.py` | ClickHouse client for `ct_metric_builder` |
| `ct_api/app/metrics/dax.py` | DAX export |
| `ct_api/app/metrics/tz.py` | Tenant time zone; DST refusal; UTC → local wall-clock |
| `ct_api/app/metrics/thresholds.py` | Parse and validate `<op> <number>`; evaluate to `red` / `amber` / `green` |
| `ct_api/alembic/versions/012_metric_definitions.py` | Record of the new columns |
| `ct_api/tests/test_metric_ddl.py`, `test_metric_builder.py`, `test_metric_catalog.py`, `test_metric_dax.py`, `test_metric_tz.py`, `test_metric_thresholds.py`, `test_accumulators_api.py` | See Tests |
| `clickhouse/access/ct_metric_builder.sql` | The builder user, the `ct_metric` database and grants |
| `scripts/clickhouse/reporting/reporting_60_metrics.py` | Step 60: generate / apply / check / reconcile |
| `ct_config/src/components/accumulators/MeasurePreview.tsx`, `BuildStatusChip.tsx` | Preview panel and status chip |
| `ct_config/src/api/measureSources.ts`, `hooks/useMeasureSources.ts` | `GET /accumulators/sources` client |
| `ct_ui/src/components/cards/FreshnessStamp.tsx` | "as of 10:42" and the stale state |

### Modified

| File | Change |
|---|---|
| `ct_api/app/models/accumulator.py`, `schemas/accumulator.py` | New columns; `group_by` as `{field, as}`; `RATE` removed; `preaggregate` nullable (auto); metadata; validators |
| `ct_api/app/models/metric.py`, `schemas/metric.py` | `compare_last_year`; metadata; validated thresholds; computed `breakdowns`, `detail_level` |
| `ct_api/app/api/routes/accumulators.py` | Save path builds; `sources`, `preview`, `build`, `ddl`, `reconcile`; 409 delete; version bump |
| `ct_api/app/api/routes/metrics.py` | Enriched responses; DAX endpoints; uniqueness; rebuild measures whose pre-aggregation mode changes; version bump |
| `ct_api/app/api/routes/values.py`, `metrics/service.py`, `metrics/sql.py`, `metrics/window.py` | Read `kv_`; local-time windows; partial bucket; period-to-date; `1w` / `1M`; `as_of`; `rag`; query cache; `compare=last_year` |
| `ct_api/app/api/routes/settings.py`, `schemas/app_setting.py`, `models/app_setting.py` | `tenant_timezone` |
| `ct_api/app/ai/tools/metrics.py` | `create_measure` builds and accepts view sources; `list_measures` reports status |
| `ct_api/app/main.py` | Lifespan `ALTER TABLE … ADD COLUMN IF NOT EXISTS` for every new column |
| `ct_api/app/event_connection.py` | Also repoints the builder client |
| `ct_api/requirements.txt` | `tzdata` |
| `clickhouse/access/ct_ai_user.sql` | `GRANT ct_app_reader TO ct_ai` |
| `docker-compose.yml` | Builder credentials, `CT_REPORTING_DB`, `CT_METRIC_DB`, `CT_TENANT_TZ`, `TENANT_ID` on `ct-api` |
| `scripts/clickhouse/reporting/reporting_40_curated_views.sql` | `dv_warehouse` |
| `scripts/clickhouse/reporting/reporting_50_roles_grants.sql` | Comment pointing at the builder access file |
| `scripts/clickhouse/reporting/reporting_90_smoke_tests.sql` | `kv_` shape checks (excluding `kv__`); `dv_warehouse` uniqueness |
| `scripts/clickhouse/reporting/README.md` | Step 60; nightly check; restart storm |
| `ct_config/src/components/accumulators/*`, `lib/schemas/accumulator.ts`, `types/accumulator.ts`, `lib/constants.ts`, `pages/accumulators/*` | Measure form, metadata, pre-aggregation mode, refresh, status, preview |
| `ct_config/src/components/metrics/MetricForm.tsx`, `lib/schemas/metric.ts`, `types/metric.ts` | Breakdowns, last year, DAX box, metadata, threshold validation |
| `ct_ui/src/api/metrics.ts`, `types/card.ts`, `lib/groupable.ts`, `lib/windowPresets.ts`, `components/board/BindMetricDialog.tsx`, `components/cards/CardBody.tsx` | Breakdowns, detail level, weekly / monthly presets, freshness, partial bucket, `rag` colour |
| `docs/architecture.md`, `docs/docker-services.md`, `CLAUDE.md` | Measure views, pre-aggregation, freshness, builder user, step 60 |
| `postgres/seed/ct_config.sql`, `manifest.txt` | Regenerated after Phase 2 |

---

## Phase 0 — Decisions (owner)

Defaults are the design's unless noted. Tick when confirmed.

- [x] **D1 — View prefix.** *Decided 3 Oct 2026: `kv_` (KPI view), changed from the design's `rm_`, which read too close to `rv_` and `rh_`. `mv_` was considered and rejected: `_mv` already marks materialized views here (`ct_events.perform_a_pick_current_mv`, and this plan's `agg_<id>_mv`). Checked on 3 Oct: no ClickHouse object or repo file uses `kv_`.* Measure views are `ct_reporting.kv_<id>`; generated support views use `kv__` (double underscore). Each `kv_` view holds one measure; the KPI a user sees is the metric formula over one or more of them. Build checks match prefixes with `startsWith`, never a substring, because `kv_` ends in `v_`.
- [x] **D2 — Default detail level.** *Decided 3 Oct 2026: default accepted.* Hour. `1m` for event sources only. A Date time column forces `1d`.
- [x] **D3 — When views are built.** *Decided 3 Oct 2026: default accepted.* On save, plus step 60 for rebuilds. Build failures never lose the definition: the row is saved with `build_status = error`.
- [x] **D4 — When to pre-aggregate.** *Decided 3 Oct 2026: default accepted.* *Changed by R1.* On automatically for every measure that at least one metric references (cards and the DAX export only ever read measures through metrics). Plain view for measures no metric uses. A per-measure override forces on or off. `refresh_minutes` defaults to 2, or 60 for a daily measure (detail level `1d`, which a Date time column always forces).
- [x] **D5 — Tenant id in pre-aggregated tables.** *Decided 3 Oct 2026: default accepted.* *Now needed in Phase 1, because pre-aggregation is the default.* Stamp the constant `TENANT_ID` (1, the value the writers use) and filter on it in every pre-aggregated `kv_` view (R11). A second tenant then needs a new constant, not a view rewrite.
- [x] **D6 — Power BI delivery.** *Decided 3 Oct 2026: default accepted.* DAX file first; project template later. Connection mode DirectQuery (R4).
- [x] **D7 — Time zone.** *Decided 3 Oct 2026: default accepted.* Tenant-local wall-clock buckets (A1), zone from `tenant_timezone`, default `Africa/Johannesburg`. Zones with daylight saving are refused until the rule is settled, which must happen before a second tenant (R9).
- [x] **D8 — In-progress bucket.** *Decided 3 Oct 2026: default accepted.* *Settled by R3.* The window ends at the end of the bucket containing "now". The last bucket is flagged partial. The previous window runs to the same elapsed point, so "vs previous" is like-for-like.
- [x] **D9 — Where the build runs when the event connection points elsewhere.** *Decided 3 Oct 2026: default accepted.* The builder follows the designated event ClickHouse connection (location only, its own credentials), so views are built where `/values` reads. The builder user must exist there too.
- [x] **D10 — Stale threshold (new, R2).** *Decided 3 Oct 2026: two refresh intervals.* A tile is stale when `age_seconds > 2 × refresh_minutes × 60`. For plain-view measures, which have no refresh, it is never marked stale.

---

## Phase 1 — Definition layer: columns, generator, builder, catalogue

### Task 1: data model

**Files:** `ct_api/app/models/accumulator.py`, `models/metric.py`, `models/app_setting.py`, `schemas/accumulator.py`, `schemas/metric.py`, `app/metrics/thresholds.py`, `app/main.py`, `alembic/versions/012_metric_definitions.py`

- [ ] **Step 1: columns.** Add to the models and to the lifespan list in `main.py` (each statement idempotent):
  ```sql
  -- definition
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS source_kind  VARCHAR(10) NOT NULL DEFAULT 'event';
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS source_view  VARCHAR(100);
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS value_column VARCHAR(100);
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS time_column  VARCHAR(100) NOT NULL DEFAULT 'timestamp';
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS detail_level VARCHAR(4)   NOT NULL DEFAULT '1h';
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS is_snapshot  BOOLEAN      NOT NULL DEFAULT FALSE;
  -- build state
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS build_status VARCHAR(10)  NOT NULL DEFAULT 'draft';
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS build_error  TEXT;
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS built_at     TIMESTAMPTZ;
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS built_mode   VARCHAR(10);              -- 'view' | 'preagg', what is actually deployed
  -- pre-aggregation (R1): NULL = auto (D4), TRUE / FALSE = forced
  ALTER TABLE accumulators ALTER COLUMN preaggregate DROP NOT NULL;
  ALTER TABLE accumulators ALTER COLUMN preaggregate DROP DEFAULT;
  UPDATE accumulators SET preaggregate = NULL WHERE preaggregate = FALSE AND built_at IS NULL;  -- nobody ever set it: make it auto
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS refresh_minutes INTEGER;               -- NULL = default (2, or 60 for a daily measure)
  -- metadata (R5)
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS owner              VARCHAR(100);
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS definition         TEXT;
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS standard_ref       VARCHAR(20);
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS definition_version INTEGER NOT NULL DEFAULT 1;
  ALTER TABLE accumulators ADD COLUMN IF NOT EXISTS changed_at         TIMESTAMPTZ;
  ALTER TABLE metrics      ADD COLUMN IF NOT EXISTS owner              VARCHAR(100);
  ALTER TABLE metrics      ADD COLUMN IF NOT EXISTS standard_ref       VARCHAR(20);
  ALTER TABLE metrics      ADD COLUMN IF NOT EXISTS definition_version INTEGER NOT NULL DEFAULT 1;
  ALTER TABLE metrics      ADD COLUMN IF NOT EXISTS changed_at         TIMESTAMPTZ;
  ALTER TABLE metrics      ADD COLUMN IF NOT EXISTS compare_last_year  BOOLEAN NOT NULL DEFAULT FALSE;
  -- checks
  ALTER TABLE accumulators DROP CONSTRAINT IF EXISTS accumulators_source_kind_check;
  ALTER TABLE accumulators ADD CONSTRAINT accumulators_source_kind_check CHECK (source_kind IN ('event','view'));
  ALTER TABLE accumulators DROP CONSTRAINT IF EXISTS accumulators_detail_level_check;
  ALTER TABLE accumulators ADD CONSTRAINT accumulators_detail_level_check CHECK (detail_level IN ('1m','15m','1h','1d'));
  ALTER TABLE accumulators DROP CONSTRAINT IF EXISTS accumulators_build_status_check;
  ALTER TABLE accumulators ADD CONSTRAINT accumulators_build_status_check CHECK (build_status IN ('draft','live','error'));
  ALTER TABLE accumulators DROP CONSTRAINT IF EXISTS accumulators_refresh_minutes_check;
  ALTER TABLE accumulators ADD CONSTRAINT accumulators_refresh_minutes_check CHECK (refresh_minutes IS NULL OR refresh_minutes BETWEEN 1 AND 1440);
  ```
  The model declares `preaggregate: Mapped[bool | None]` with no default. Existing rows get `event / timestamp / 1h / draft / auto`. `group_by` keeps its JSON column; plain-string entries are read as `{"field": s}`.
- [ ] **Step 2: Pydantic schemas.**
  ```python
  class Breakdown(BaseModel):
      field: str
      as_: str | None = Field(default=None, alias="as")
      model_config = {"populate_by_name": True}

  MeasureType = Literal["COUNT", "SUM", "AVG", "MIN", "MAX", "LAST", "DISTINCT"]   # RATE gone
  SourceKind  = Literal["event", "view"]
  DetailLevel = Literal["1m", "15m", "1h", "1d"]

  class AccumulatorBase(BaseModel):
      id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,59}$")
      display_name: str = Field(min_length=1, max_length=100, pattern=r"^[^\[\]]+$")
      type: MeasureType
      source_kind: SourceKind = "event"
      event_sources: list[EventSource] = []
      source_view: str | None = None
      value_column: str | None = None
      time_column: str = "timestamp"
      detail_level: DetailLevel = "1h"
      is_snapshot: bool = False
      filter: str = ""
      group_by: list[Breakdown | str] = []
      preaggregate: bool | None = None          # None = auto (D4)
      refresh_minutes: int | None = Field(default=None, ge=1, le=1440)
      owner: str | None = None
      definition: str | None = None
      standard_ref: str | None = Field(default=None, pattern=r"^[A-Z]{1,4}-\d{3,4}$")   # e.g. M-073
      @model_validator(mode="after")
      def _shape(self): ...   # source-kind rules, 1m events only, value column per type, breakdown names
  ```
  `RESERVED_COLUMNS = {"bucket", "bucket_date", "warehouse_key", "total", "n", "lo", "hi", "distinct_key", "last_value", "last_at", "tenant_id", "_boundary"}`. Response adds `build_status`, `build_error`, `built_at`, `built_mode`, `definition_version`, `changed_at`, computed `view_name`, `effective_preaggregate`, `effective_refresh_minutes`.
  `MetricBase` adds `compare_last_year`, `owner`, `standard_ref`; response adds `definition_version`, `changed_at`, `breakdowns`, `detail_level`.
- [ ] **Step 3: thresholds (C4).** `thresholds.py`: `parse_rule(text) -> (op, value)` for `^\s*(<=|>=|<|>|=)\s*-?\d+(\.\d+)?\s*$`; `evaluate(value, thresholds) -> "red" | "amber" | "green" | None` (first matching band in red, amber, green order; `None` when no rule matches or there are no thresholds). `ThresholdSchema` validates each non-empty field with `parse_rule` (422 with the field name). The three existing metrics have no thresholds, so nothing needs migrating.
- [ ] **Step 4: helpers.** `Accumulator.breakdowns()` normalises `group_by`. `NUMBER_FIELDS = {"type", "source_kind", "event_sources", "source_view", "value_column", "time_column", "filter", "is_snapshot"}` for measures and `{"formula"}` for metrics: a save that changes any of them increments `definition_version` and sets `changed_at` (R5).
- [ ] **Step 5: Alembic 012** (`down_revision = "011"`) recording the statements; `downgrade` drops columns and constraints and restores `preaggregate NOT NULL DEFAULT FALSE`.
- [ ] **Verify:** `docker compose up -d --build ct-api`; `GET /api/v1/accumulators` shows the four measures with `source_kind: "event"`, `build_status: "draft"`, `preaggregate: null`, `definition_version: 1`. `PUT /api/v1/metrics/total_demand` with `thresholds.red = "banana"` → 422.

### Task 2: `ddl.py` — the generator

**Files:** `ct_api/app/metrics/ddl.py`, `ct_api/tests/test_metric_ddl.py`

Pure string building. Interpolated text is limited to slugged identifiers, validated literals from `predicate.compile_filter`, the zone name (validated by `tz.py`), and integers.

- [ ] **Step 1: spec.**
  ```python
  @dataclass(frozen=True)
  class MeasureSpec:
      id: str; type: str; source_kind: str
      event_sources: tuple[tuple[str, str], ...]
      source_view: str | None; value_column: str | None
      time_column: str; detail_level: str; is_snapshot: bool
      filter_sql: str
      breakdowns: tuple[Breakdown, ...]
      tz: str; tenant_id: int
      preaggregate: bool; refresh_minutes: int        # effective values, resolved by the builder
      reporting_db: str = "ct_reporting"; events_db: str = "ct_events"; metric_db: str = "ct_metric"
  ```
- [ ] **Step 2: bucket expression and time guard.**
  ```python
  _TRUNC = {"1m": "toStartOfMinute", "15m": "toStartOfFifteenMinutes", "1h": "toStartOfHour", "1d": "toStartOfDay"}

  def local_wallclock(expr: str, tz: str) -> str:      # A1, shared with Phase 7
      return f"toDateTime({expr} + toIntervalSecond(timeZoneOffset(toTimeZone({expr}, '{tz}'))))"

  def bucket_expr(spec, time_type: str) -> str:
      col = spec.time_column
      if spec.source_kind == "event":
          return f"{_TRUNC[spec.detail_level]}({local_wallclock(col, spec.tz)})"
      base = f"assumeNotNull({col})" if time_type.startswith("Nullable(") else col
      if _is_date(time_type):
          return f"toDateTime({base})"
      return f"{_TRUNC[spec.detail_level]}({base})"
  ```
  `effective_detail_level` returns `1d` for Date columns. `time_where` adds `<time> IS NOT NULL`, a placeholder guard for replica-view time columns, and the filter. The guard excludes both ends of the ClickHouse range: the epoch (CSnx empty dates) and the clamp ceiling that DB2 sentinel dates such as 9999-12-31 land on (`2149-06-06` for Date, `2106-02-07 06:28:15` for DateTime). *Found while building, 3 Oct 2026:* `dv_task.completed_ts` has 5 epoch-day rows and 4 clamped rows that would otherwise put tasks in 1970 and 2106. Genuine dirty values, such as a task completing in August 2027, are left in.
- [ ] **Step 3: Power BI-safe types (R4).** `pbi_safe(expr, type) -> str` wraps every projected column: `UInt64` → `toInt64(...)`; `Decimal(p, 0)` → `toInt64(...)`; `Decimal(p, s>0)` → `toFloat64(...)`; other unsigned ints and everything else unchanged; `Nullable(...)` keeps its nullability. Value columns, with the casts fixed by type rather than inferred:
  | type | projected | notes |
  |---|---|---|
  | COUNT | `toInt64(count()) AS n` | |
  | SUM | `toFloat64(sum(<col>)) AS total, toInt64(count(<col>)) AS n` | `n` counts rows with a value (A4) |
  | AVG | same as SUM | |
  | MIN | `toFloat64(min(<col>)) AS lo` | |
  | MAX | `toFloat64(max(<col>)) AS hi` | |
  | DISTINCT | `pbi_safe(<col>) AS distinct_key` in the `GROUP BY`, `toInt64(count()) AS n` | |
  | LAST | `toFloat64(argMax(<col>, <time>)) AS last_value, max(<time>) AS last_at` | numeric columns only |
  Breakdown columns pass through `pbi_safe` too.
- [ ] **Step 4: `build_select(spec, columns) -> str`.** View source:
  ```sql
  SELECT
      <bucket_expr>                                   AS bucket,
      toDate(bucket)                                  AS bucket_date,
      <pbi_safe(field)> AS <as>, ...
      concat(company_code, '|', facility_code, '|', warehouse_code) AS warehouse_key,   -- only if all three are projected
      <value columns>
  FROM ct_reporting.<source_view>
  WHERE <time guard> [AND (<filter>)]
  GROUP BY bucket, bucket_date, <as...>, [warehouse_key,] [distinct_key]
  ```
  Event source: one inner branch per event type, then the outer grouping. Every branch projects the same list:
  ```sql
  SELECT bucket, toDate(bucket) AS bucket_date, <as...>, <value columns over val / ts>
  FROM (
      SELECT <bucket_expr> AS bucket, <field_i> AS <as>, ..., <field> AS val, timestamp AS ts
      FROM ct_events.<type>_raw FINAL
      WHERE timestamp IS NOT NULL [AND (<filter>)]
      UNION ALL ...
  )
  GROUP BY bucket, bucket_date, <as...>[, distinct_key]
  ```
  `warehouse_key` is added for an event source only when the conformed names include all three codes (A16).
  `output_columns(spec, columns) -> list[tuple[name, type]]` returns the ordered column list with ClickHouse types. It comes from a `DESCRIBE (<select>)` probe at build time, so the generator never guesses a type.
- [ ] **Step 5: plain-view DDL.**
  ```python
  def view_name(spec) -> str                       # ct_reporting.kv_<id>
  def build_view_ddl(spec, columns) -> str         # CREATE OR REPLACE VIEW … DEFINER = CURRENT_USER SQL SECURITY DEFINER AS <select>
  def build_drop_ddl(spec) -> list[str]            # DROP VIEW IF EXISTS kv_; DROP VIEW IF EXISTS agg_<id>_mv; DROP TABLE IF EXISTS agg_<id>
  def build_probe_sql(spec, columns) -> str        # DESCRIBE (SELECT … ) — types and a syntax check in one call
  def build_preview_sql(spec, columns, limit=20) -> str
  ```
- [ ] **Step 6: pre-aggregation DDL (R1, R7, R11).** `build_preagg_ddl(spec, out_cols) -> list[str]`, with `out_cols` from the probe and `cols = ", ".join(names)` written out explicitly everywhere:
  ```sql
  CREATE TABLE IF NOT EXISTS ct_metric.agg_<id>
  ( tenant_id UInt16, <name type, ...> )
  ENGINE = MergeTree ORDER BY (tenant_id, bucket, <breakdowns>) SETTINGS allow_nullable_key = 1;

  CREATE MATERIALIZED VIEW IF NOT EXISTS ct_metric.agg_<id>_mv
  REFRESH EVERY <refresh_minutes> MINUTE RANDOMIZE FOR <jitter> SETTINGS refresh_retries = 3
  TO ct_metric.agg_<id> (tenant_id UInt16, <name type, ...>)
  AS SELECT toUInt16(<tenant_id>) AS tenant_id, <cols> FROM ( <measure select> );

  CREATE OR REPLACE VIEW ct_reporting.kv_<id> DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
  SELECT <cols> FROM ct_metric.agg_<id> WHERE tenant_id = toUInt16(<tenant_id>);
  ```
  `<jitter>` is `30 SECOND` when `refresh_minutes <= 15`, else `5 MINUTE`. A change to the measure's columns or refresh interval drops and recreates the MV and table (`CREATE … IF NOT EXISTS` would keep the old shape); the builder does this (Task 4).
- [ ] **Step 7: tests.** Expected SQL per aggregate with the casts; `UInt64` and `Decimal` breakdowns cast; Date column forces `1d`; Nullable time; event source single and multi-type; breakdown alias; `warehouse_key` only with all three codes; DISTINCT key in `GROUP BY`; filter once per branch; pre-aggregation DDL has explicit column lists, `RANDOMIZE FOR`, `refresh_retries = 3`, the tenant predicate; jitter rule; reserved names and bad zones raise `MeasureDdlError`.
- [ ] **Verify:** `python -m pytest ct_api/tests/test_metric_ddl.py -q` green.

### Task 3: the builder user, the `ct_metric` database and the client

**Files:** `clickhouse/access/ct_metric_builder.sql`, `clickhouse/access/ct_ai_user.sql`, `ct_api/app/metrics/ch_builder.py`, `ct_api/app/event_connection.py`, `docker-compose.yml`, `ct_api/requirements.txt`

- [ ] **Step 1: `ct_metric_builder.sql`** (applied by `scripts/ch_apply_access.sh`, idempotent, run as `ct`):
  ```sql
  CREATE DATABASE IF NOT EXISTS ct_metric
  COMMENT 'Pre-aggregated measures. Read only through ct_reporting.kv_* views; never granted to a consumer.';

  CREATE USER IF NOT EXISTS ct_metric_builder
      IDENTIFIED WITH sha256_password BY 'ct_metric_builder_local_pw';      -- R12

  REVOKE ALL ON *.* FROM ct_metric_builder;
  GRANT CREATE VIEW, DROP VIEW, SELECT ON ct_reporting.* TO ct_metric_builder;
  GRANT SELECT ON ct_events.* TO ct_metric_builder;
  GRANT CREATE TABLE, DROP TABLE, CREATE VIEW, DROP VIEW, SELECT, INSERT, ALTER, SYSTEM VIEWS
      ON ct_metric.* TO ct_metric_builder;
  GRANT SELECT ON system.view_refreshes TO ct_metric_builder;           -- C6: kv__status reads it as definer
  ```
  Nothing on `ct_master`. The `kv_` views read `dv_` / `rv_`, whose definer reaches it. Refreshable MVs run as their definer, the builder, so the builder needs `INSERT` on its own targets and `SELECT` on their sources. The refresh swaps tables inside `ct_metric`, which needs the table rights above.
- [ ] **Step 2: A6.** Append `GRANT ct_app_reader TO ct_ai;` to `ct_ai_user.sql`.
- [ ] **Step 3: `ch_builder.py`.** Same shape as `app/ai/ch_ai.py`: `set_builder_location(params)`; memoised client with `CLICKHOUSE_BUILDER_USER` / `CLICKHOUSE_BUILDER_PASSWORD`; `command(sql)`, `query(sql, params)`; `get_builder()` dependency, overridable in tests. `refresh_event_clickhouse` also calls `set_builder_location` (D9).
- [ ] **Step 4: compose and requirements.** On `ct-api`: `CLICKHOUSE_BUILDER_USER: ct_metric_builder`, `CLICKHOUSE_BUILDER_PASSWORD: ct_metric_builder_local_pw`, `CT_REPORTING_DB: ct_reporting`, `CT_METRIC_DB: ct_metric`, `CT_TENANT_TZ: Africa/Johannesburg`, `TENANT_ID: "1"` (must match the writers and `ct-batch`). `tzdata>=2025.1` in `requirements.txt`.
- [ ] **Verify:** run `scripts/ch_apply_access.sh`. As the builder, create a probe table, a refreshable MV over `ct_reporting.dv_task` into it, `SYSTEM REFRESH VIEW` and `SYSTEM WAIT VIEW`, then `SELECT … FROM system.view_refreshes` shows `Scheduled` with an empty `exception`. Drop all three. `SELECT count() FROM ct_master.v_scwt_task` as the builder is refused. As `ct_ai`, `SELECT count() FROM ct_reporting.dv_task` succeeds.

### Task 4: `builder.py` and the save path

**Files:** `ct_api/app/metrics/builder.py`, `ct_api/app/api/routes/accumulators.py`, `ct_api/app/api/routes/metrics.py`, `ct_api/tests/test_metric_builder.py`, `test_accumulators_api.py`

- [ ] **Step 1: source catalogue.**
  ```python
  async def source_columns(ch_query, db, spec) -> dict[str, dict[str, str]]
      # view : {source_view: {name: type}} from system.columns WHERE database = reporting_db
      # event: {<type>_raw: {name: type}} per event source, database = events_db
  async def list_sources(ch_query, db) -> list[SourceInfo]
      # views: dv_* and rv_* in ct_reporting (never kv_); events: EventType + fields, names slugged
      # SourceInfo = {kind, name, label, columns: [{name, type, numeric: bool, temporal: bool}]}
  ```
  Both run on the `ct` client (`app.clickhouse.ch_query`), not the builder. `list_sources` is cached for 60 s.
- [ ] **Step 2: validation before SQL** (`validate_definition(acc, columns, event_types)`). View source: `source_view` exists; `value_column` exists and is numeric for SUM/AVG/MIN/MAX/LAST (any type for DISTINCT); `time_column` exists and is Date or DateTime(64), Nullable allowed; every breakdown `field` exists. Event source: every event type exists and has every breakdown field and the value field. The filter passes `predicate.validate` against the view's column names (view) or the slugged fields shared by the event types (event, as today). 422 with the message on failure; nothing is saved.
- [ ] **Step 3: effective pre-aggregation (D4).**
  ```python
  async def referenced_measure_ids(db) -> set[str]          # union of referenced_accumulator_ids over every metric
  def effective_preaggregate(acc, referenced: set[str]) -> bool:
      return acc.preaggregate if acc.preaggregate is not None else acc.id in referenced
  def effective_refresh_minutes(acc, time_type) -> int:
      return acc.refresh_minutes or (60 if acc.detail_level == "1d" or _is_date(time_type) else 2)
  ```
- [ ] **Step 4: `build_measure(db, acc, builder, ch_query)`.**
  1. Resolve zone (`tz.py`), tenant, effective mode and refresh; build the spec; read source columns.
  2. Probe with `DESCRIBE (<select>)`. On any exception: `build_status = "error"`, `build_error = str(e)[:2000]`, commit, return. **What is deployed is untouched.** A connection failure takes the same path with `ClickHouse unreachable: …`.
  3. **Plain view:** `CREATE OR REPLACE VIEW kv_<id>`; then, if `built_mode` was `preagg`, drop the old MV and table.
  4. **Pre-aggregated.** *As built, 3 Oct 2026.* Each refreshable view carries `COMMENT 'ddl:<hash>'`, a hash of its table and view DDL. If the deployed hash matches, the build only re-points `kv_<id>` at the table, so an unchanged measure keeps its data. Otherwise: point `kv_<id>` at the plain SELECT first (always correct, only slower), drop the old MV and table, create them again, then `SYSTEM REFRESH VIEW` and `SYSTEM WAIT VIEW` (which raises if the refresh fails). On success `kv_<id>` is switched to the table. On failure the new MV and table are dropped, `kv_<id>` stays on the plain SELECT, and the row is `error` with "Pre-aggregation failed, so the measure is served from the plain view: …". Consumers never see an error or an empty measure during a rebuild.
  5. `build_status = "live"`, `built_mode`, `built_at`, commit.
  6. Regenerate the catalogue views (Task 5).
  `drop_measure` runs `build_drop_ddl`. `reconcile_measure` compares `sum(total)` / `sum(n)` from `kv_` with the same aggregate on the source over the last `days` whole local days, with a relative tolerance of 1e-9 (C5). For a pre-aggregated measure it reconciles as of the last refresh, so it first runs `SYSTEM REFRESH VIEW` and waits.
- [ ] **Step 5: routes.**
  | Route | Behaviour |
  |---|---|
  | `POST /accumulators` | validate → insert → build → 201 with status. Display names unique among measures (409). |
  | `PUT /accumulators/{id}` | same; `id` immutable; version bump per Task 1 Step 4 |
  | `DELETE /accumulators/{id}` | 409 listing metrics that use it; else drop everything, delete the row, regenerate the catalogue, 204 |
  | `GET /accumulators/sources` | the source catalogue (declared before `/{acc_id}`) |
  | `POST /accumulators/preview` | unsaved body; `{sql, columns, rows (≤20), total_7d, detail_level, would_preaggregate, warnings}`; never writes |
  | `POST /accumulators/build?ids=a,b` | rebuild all or listed → `{"built": [...], "errors": {id: msg}}` |
  | `POST /accumulators/{id}/build` | one measure |
  | `GET /accumulators/{id}/ddl` | `text/plain`; every statement the builder would run |
  | `GET /accumulators/{id}/reconcile?days=30` | SUM/COUNT only |
- [ ] **Step 6: metric saves change measure modes.** Creating, updating or deleting a metric recomputes `referenced_measure_ids`. Any measure in auto mode whose effective mode changed is rebuilt after the metric commits. The response lists them under `rebuilt_measures`.
- [ ] **Step 7: tests.** Fake builder: probe failure leaves the deployed state; refresh failure drops the new table and keeps `kv_`; plain → pre-aggregated → plain round trip issues the right statements; auto mode follows metric references; daily measure gives refresh 60; reconcile tolerance. API: create, 422 bad column, 409 delete, `sources`, `preview`, `RATE` refused, metric create flips a measure to pre-aggregated.
- [ ] **Verify:** `POST /api/v1/accumulators/build` on the stack. `smoke_pick_count` is pre-aggregated (metrics use it); `pick_qty` and `pick_qty_section` are plain views (no metric uses them yet); `whse_demand` is in error naming `ship_date` (A8). `SELECT * FROM system.view_refreshes WHERE database = 'ct_metric'` shows one MV, `Scheduled`.

### Task 5: catalogue, status and thresholds views

**Files:** `ct_api/app/metrics/catalog.py`, `ct_api/tests/test_metric_catalog.py`

Regenerated by the builder after every build, delete and metric save, and by `POST /accumulators/build`. All three are created by the builder, readable through `ct_reporting` by `ct_app_reader` and `ct_powerbi_reader`.

- [ ] **Step 1: `kv__catalog` (R5).** A `VALUES`-backed view, replaced atomically:
  ```sql
  CREATE OR REPLACE VIEW ct_reporting.kv__catalog DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
  SELECT * FROM VALUES(
    'measure_id String, display_name String, aggregate String, source String, time_column String,
     detail_level String, filter String, definition String, owner String, standard_ref String,
     definition_version Int64, mode String, refresh_minutes Nullable(Int64), build_status String,
     built_at Nullable(DateTime)',
    ('shipped_qty', 'Shipped Qty', 'SUM', 'dv_shipment_line', 'header_ship_date', '1d', '', '…', 'Daryl', 'M-073', 1, 'preagg', 60, 'live', '2026-10-03 07:00:00'),
    …);
  ```
  Strings go through one `ch_string_literal()` helper (backslash and quote escaped). With no measures the view is `SELECT … WHERE 0` over typed `NULL`s, because `VALUES` needs a row.
- [ ] **Step 2: `kv__status` (R2, C1).**
  ```sql
  CREATE OR REPLACE VIEW ct_reporting.kv__status DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
  SELECT
      c.measure_id,
      c.mode,
      c.refresh_minutes,
      r.status,
      r.last_success_time,
      r.next_refresh_time,
      r.last_exception,
      if(r.last_success_time IS NULL, NULL,
         toInt64(dateDiff('second', r.last_success_time, now())))       AS age_seconds,
      if(c.refresh_minutes IS NULL OR age_seconds IS NULL, 0,
         toUInt8(age_seconds > 2 * c.refresh_minutes * 60))             AS is_stale       -- D10
  FROM ct_reporting.kv__catalog AS c
  LEFT JOIN
  (
      SELECT
          replaceRegexpOne(view, '^agg_(.+?)(_hot|_cold)?_mv$', '\\1')              AS measure_id,
          anyIf(status, NOT endsWith(view, '_cold_mv'))                             AS status,
          minIf(last_success_time, NOT endsWith(view, '_cold_mv'))                  AS last_success_time,
          minIf(next_refresh_time, NOT endsWith(view, '_cold_mv'))                  AS next_refresh_time,
          arrayStringConcat(arrayFilter(x -> x != '', groupArray(exception)), '; ') AS last_exception
      FROM system.view_refreshes
      WHERE database = 'ct_metric'
      GROUP BY measure_id
  ) AS r USING (measure_id);
  ```
  The hot table decides freshness once Phase 7 splits a measure; an exception from either table shows.
- [ ] **Step 3: `kv__thresholds` (R6, C4).** One row per metric with thresholds, keyed for the targets spec:
  ```sql
  CREATE OR REPLACE VIEW ct_reporting.kv__thresholds DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
  SELECT * FROM VALUES(
    'metric_id String, warehouse_key String, effective_from Date,
     red_op String, red_value Nullable(Float64), amber_op String, amber_value Nullable(Float64),
     green_op String, green_value Nullable(Float64), definition_version Int64',
    ('fill_rate_qty', '', '1970-01-01', '<', 95, '<', 98, '>=', 98, 1), …);
  ```
  `warehouse_key = ''` means every warehouse and `effective_from = 1970-01-01` means always, until the targets spec adds per-warehouse, dated rows with the same key.
- [ ] **Step 4: tests.** Escaping; empty catalogue; status regex on `agg_x_mv`, `agg_x_hot_mv`, `agg_x_cold_mv`; plain-view measures present with `NULL` age and `is_stale = 0`; thresholds parsed from strings.
- [ ] **Verify:** after Task 4's build, `SELECT * FROM ct_reporting.kv__status` as `test_analyst` (a `ct_powerbi_reader`) returns a row per measure, `smoke_pick_count` with an age under 180 s.

---

## Phase 2 — Beacon reads the views

### Task 6: `tz.py` and `window.py`

**Files:** `ct_api/app/metrics/tz.py`, `ct_api/app/metrics/window.py`, settings route and schemas, `ct_api/tests/test_metric_tz.py`, `test_metric_window.py`

- [ ] **Step 1: `tz.py` (A13, R9).** `tenant_tz(db)` resolves setting, then `CT_TENANT_TZ`, then `Africa/Johannesburg`. `validate_zone(name)`: must exist in `zoneinfo`, and its UTC offset on 1 January and 1 July must be equal, else `ValueError("DST zones are not supported yet (D7)")`. `GET/PUT /settings/tenant-timezone`; PUT returns 422 for an unknown or DST zone and its response says every measure must be rebuilt. Verified on the server: Johannesburg is +7200 s in both months, London 0 and 3600.
- [ ] **Step 2: durations (R10).** `parse_duration` accepts `m h d w` as before and `M` (calendar month). A bucket is `Fixed(seconds)` or `Calendar("week" | "month")`. `1w` is a calendar week starting Monday, matching `toStartOfWeek(x, 1)` and `dv_calendar.week_start_date`. A `1M` bucket needs a window in months (`3M`, `12M`); a `1w` bucket needs a window in weeks or days divisible by 7.
- [ ] **Step 3: bounds (D8, R3).**
  ```python
  def local_now(tz) -> datetime                                  # naive wall-clock
  def bucket_floor(dt, bucket) -> datetime                       # fixed: seconds since local midnight; week: Monday; month: 1st
  def bucket_add(dt, bucket, n=1) -> datetime                    # calendar-aware for w / M
  def window_bounds(now_local, window, bucket) -> Bounds:
      cur_end    = bucket_add(bucket_floor(now_local, bucket), bucket)       # end of the in-progress bucket
      cur_start  = cur_end - window                                          # calendar-aware for M
      prev_start = cur_start - window
      elapsed    = floor_to_minute(now_local - cur_start)                    # C3: stable for a minute, so cacheable
      prev_end   = prev_start + elapsed                                      # period-to-date, like-for-like
      partial    = now_local < cur_end
      return Bounds(prev_start, prev_end, cur_start, cur_end, partial)
  def last_year_bounds(cur_start, now_local) -> (ly_start, ly_end)          # same wall-clock dates a year earlier, to the same elapsed point
  def check_grain(bucket, detail_level)                                       # fixed buckets: multiple of the detail level; w / M: always allowed
  ```
- [ ] **Step 4: tests.** Bounds at a fixed `now` mid-hour: `partial` true, `prev_end - prev_start == elapsed`; on an exact boundary; weekly and monthly windows across a month end and 29 February; grain check; DST refusal; elapsed floored to the minute.
- [ ] **Verify:** both test files green.

### Task 7: `sql.py` over `kv_` views

**Files:** `ct_api/app/metrics/sql.py`, `ct_api/tests/test_metric_sql.py`

- [ ] **Step 1: value expressions:** `sum(n)`, `sum(total)`, `if(sum(n) = 0, NULL, sum(total) / sum(n))`, `min(lo)`, `max(hi)`, `uniqExact(distinct_key)`, `argMax(last_value, last_at)`.
- [ ] **Step 2: builders.** All bind `{start:DateTime}` / `{end:DateTime}` as naive local wall-clock.
  ```sql
  -- total
  SELECT <value> AS v FROM ct_reporting.kv_<id> WHERE bucket >= {start:DateTime} AND bucket < {end:DateTime}
  -- grouped
  SELECT <col> AS g, <value> AS v FROM ct_reporting.kv_<id> WHERE … GROUP BY g ORDER BY v DESC
  ```
  Series by bucket kind:
  ```sql
  -- fixed
  SELECT toStartOfInterval(bucket, INTERVAL {n} SECOND) AS b, <value> AS v … GROUP BY b
  ORDER BY b WITH FILL FROM toStartOfInterval({start:DateTime}, INTERVAL {n} SECOND)
                       TO   {end:DateTime} STEP {n}
  -- week (R10)
  SELECT toDateTime(toStartOfWeek(bucket, 1)) AS b, <value> AS v … GROUP BY b
  ORDER BY b WITH FILL FROM {start:DateTime} TO {end:DateTime} STEP INTERVAL 1 WEEK
  -- month
  SELECT toDateTime(toStartOfMonth(bucket)) AS b, <value> AS v … GROUP BY b
  ORDER BY b WITH FILL FROM {start:DateTime} TO {end:DateTime} STEP INTERVAL 1 MONTH
  ```
  **Snapshot** measures: total and grouped add `AND bucket_date = (SELECT max(bucket_date) FROM ct_reporting.kv_<id> WHERE bucket >= {start:DateTime} AND bucket < {end:DateTime})`; series aggregate per `(b, bucket_date)` and take `argMax(v, bucket_date)` per `b`. Add `build_latest_bucket_sql` → `SELECT max(bucket) FROM kv_<id> WHERE bucket < {end:DateTime}` for `as_of` on plain views. Drop every `_raw` reference.
- [ ] **Step 3: tests.** Text per type and bucket kind; `WITH FILL` steps; snapshot; naive parameters.
- [ ] **Verify:** green.

### Task 8: `service.py` and `/values`

**Files:** `ct_api/app/metrics/service.py`, `ct_api/app/api/routes/values.py`, `ct_api/tests/test_values.py`

- [ ] **Step 1: pre-checks.** Every measure `live` (else 500 naming the measure and its error); grain check (422); `group_by` resolved to one conformed name shared by every measure (422 otherwise).
- [ ] **Step 2: windows.** `Bounds` from Task 6. The current total and series use `cur_start`–`cur_end`; the previous total uses `prev_start`–`prev_end`.
- [ ] **Step 3: freshness (R2).** One query to `ct_reporting.kv__status` for the metric's measures. `as_of` is the oldest `last_success_time` among pre-aggregated measures, converted to local wall-clock, or the response time when all are plain views. `age_seconds` likewise; `stale` is true when any measure's `is_stale` is 1. `latest_bucket` is the newest bucket that has data.
- [ ] **Step 4: thresholds (A17, R6).** `rag = thresholds.evaluate(value, metric.thresholds)` for series responses; grouped responses return `rag` per group. Beacon and `kv__thresholds` read the same parsed rules.
- [ ] **Step 5: query cache (R8, C3).** Every `kv_` query is sent with `settings={"use_query_cache": 1, "query_cache_ttl": 30, "query_cache_share_between_users": 1}`, so the assistant's preview (as `ct_ai`) and the cards (as `ct`) share entries. Bounds are bound parameters and change at most once a minute, so repeated board loads hit the cache. The `kv__status` query is not cached.
- [ ] **Step 6: response.**
  ```json
  {
    "metric": "fill_rate_qty", "display_name": "Fill Rate by Qty", "unit": "%",
    "value": 97.4, "delta": -0.6, "delta_label": "vs same point, prev 24h",
    "spark": [ … ], "bucket_labels": [ … ],
    "partial_last_bucket": true,
    "window": {"start": "2026-10-02T11:00:00", "end": "2026-10-03T11:00:00", "timezone": "Africa/Johannesburg"},
    "as_of": "2026-10-03T10:42:00", "age_seconds": 74, "stale": false, "latest_bucket": "2026-10-03T10:00:00",
    "rag": "amber",
    "definition_version": 2
  }
  ```
  `compare=last_year` (or `metric.compare_last_year`) adds `value_ly` and `delta_yoy`, both to the same elapsed point.
- [ ] **Step 7: error mapping unchanged** (config 500, transport 503, request 422).
- [ ] **Step 8: tests.** Reads `kv_`; 422 finer bucket; 422 unshared breakdown; `Warehouse` resolves to `warehouse_code`; 500 on draft; previous total uses `prev_end`; `partial_last_bucket`; `as_of` / `stale` from a fake status row; `rag`; settings passed with `use_query_cache`; weekly bucket accepted.
- [ ] **Verify:** `GET /api/v1/values?metric=smoke_picks&window=24h&bucket=1h` → 200 with `as_of`, `partial_last_bucket: true`.

### Task 9: metric responses and the metrics route

**Files:** `ct_api/app/api/routes/metrics.py`, `schemas/metric.py`, `ct_api/tests/test_metrics.py`

- [ ] **Step 1:** `breakdowns` (intersection of conformed names) and `detail_level` (coarsest) on list and get.
- [ ] **Step 2:** Display names unique among metrics; `compare_last_year`, `owner`, `standard_ref`; threshold validation (Task 1); version bump on formula change.
- [ ] **Step 3:** After commit, rebuild measures whose auto mode changed (Task 4 Step 6) and regenerate `kv__thresholds`.
- [ ] **Step 4:** `GET /metrics/{id}/dax` stub (501) until Task 16.
- [ ] **Verify:** tests green; creating a metric over `pick_qty` returns `rebuilt_measures: ["pick_qty"]` and `pick_qty` becomes pre-aggregated.

### Task 10: migrate and fix the existing measures

- [ ] **Step 1:** `POST /api/v1/accumulators/build`. Expected: `whse_demand` in error (A8), the rest live.
- [ ] **Step 2:** Fix `whse_demand.group_by` to `[{"field": "Warehouse", "as": "warehouse_code"}]`; give `pick_qty` the breakdowns `Warehouse → warehouse_code`, `Company → company_code`; rebuild. Delete `smoke_picks` / `s4_picks_validated` only with the owner's agreement and after checking `atlas_cards.metric_binding`.
- [ ] **Step 3:** Fill `owner` and `definition` on the remaining measures and metrics.
- [ ] **Step 4:** Regenerate the seeds (`scripts/pg_dump_local.sh`; `scripts/pg_verify.py` PASS).
- [ ] **Verify:** `GET /values?metric=total_demand&window=7d&bucket=1d&group_by=Warehouse` → 200 with groups and `as_of`.

---

## Phase 3 — Config UI and Beacon

### Task 11: measure form

**Files:** `ct_config/src/components/accumulators/*`, `lib/schemas/accumulator.ts`, `types/accumulator.ts`, `lib/constants.ts`, `api/accumulators.ts`, `api/measureSources.ts`, `hooks/*`, `pages/accumulators/*`

- [ ] **Step 1:** Types and zod schema match Task 1 (no `RATE`; `preaggregate: boolean | null`; metadata; `refresh_minutes`).
- [ ] **Step 2:** Form sections:
  1. **Measure** — Id (fixed after save; "becomes the view name `kv_<id>`"), Name, Aggregate.
  2. **Source** — Source drop-down grouped *Replica views* (`dv_*`, then `rv_*`) and *Event types*; choosing one sets `source_kind`. Event measures may add several event types, with a field drop-down per type. Column (numeric only for Sum, Average, Minimum, Maximum, Last; hidden for Count). Date column (temporal columns only; a Date column shows "Detail level fixed to Day"). Detail level (1 minute for events only).
  3. **Filter** — 422 message under the field.
  4. **Breakdowns** — Column and *Show as*.
  5. **Options** — Snapshot; **Pre-aggregate** as a three-way control *Automatic (recommended)* / *Always* / *Never*, with the effective state shown ("On: used by Fill Rate by Qty"); **Refresh every** minutes, placeholder showing the default (2 or 60).
  6. **About** (R5) — Owner, Definition (plain language), Standard reference (`M-073`), read-only *Version 3, changed 2 Oct 2026*.
  7. **Preview** — last 7 days total, first 20 rows, generated SQL, and "will be pre-aggregated".
  8. Save. Status chip (Live / Error / Draft), **Rebuild**, and for pre-aggregated measures the last refresh time and any refresh error from `kv__status` (exposed by the API on the measure response as `refresh`).
- [ ] **Step 3:** List page: status chip, mode (*View* / *Pre-aggregated*), last refresh, owner. Delete warns that Power BI may read `kv_<id>`; a 409 lists the metrics.
- [ ] **Verify:** `cd ct_config && npm run build`; create `shipped_qty` from the UI with no SQL typed → Live.

### Task 12: metric form

**Files:** `ct_config/src/components/metrics/MetricForm.tsx`, `lib/schemas/metric.ts`, `types/metric.ts`, `api/metrics.ts`

- [ ] **Step 1:** Breakdowns list; **Show last year**; read-only **Power BI (DAX)** box; Owner and Standard reference; version line.
- [ ] **Step 2:** Threshold fields validate `<op> <number>` client-side with the same pattern as the API, with the hint "e.g. `< 95`".
- [ ] **Step 3:** After save, a toast names any measures switched to pre-aggregated (`rebuilt_measures`).
- [ ] **Verify:** build clean.

### Task 13: Beacon bind dialog and cards

**Files:** `ct_ui/src/api/metrics.ts`, `types/card.ts`, `lib/groupable.ts`, `lib/windowPresets.ts`, `components/board/BindMetricDialog.tsx`, `components/cards/CardBody.tsx`, `components/cards/FreshnessStamp.tsx`, tests

- [ ] **Step 1: breakdowns and grain (A3).** `MetricSummary` gains `breakdowns`, `detail_level`; the dialog uses them; presets finer than the detail level are hidden with an explanation.
- [ ] **Step 2: weekly and monthly (R10).** Presets `Last 12 weeks · weekly` (`12w` / `1w`) and `Last 12 months · monthly` (`12M` / `1M`); `isValidCustomWindow` accepts `w` and `M` with the Task 6 rules.
- [ ] **Step 3: freshness (R2).** `MetricValue` gains `as_of`, `age_seconds`, `stale`, `partial_last_bucket`, `rag`, `window`. `FreshnessStamp` shows "as of 10:42" (local, from `as_of`) in the card footer; when `stale`, the card body is greyed and the stamp reads "Stale: last updated 10:12".
- [ ] **Step 4: partial bucket (R3).** Line and bar series draw the last point or bar lighter (hatched for bars) when `partial_last_bucket`; the KPI delta label reads "vs same point, prev 24h".
- [ ] **Step 5: threshold colour (A17).** KPI value and bar colours follow `rag` when present.
- [ ] **Verify:** `cd ct_ui && npm test && npm run build`; a KPI card on `smoke_picks` shows the stamp; stop the refresh (`SYSTEM STOP VIEW ct_metric.agg_smoke_pick_count_mv`) and after 4 minutes the card greys; `SYSTEM START VIEW` restores it.

---

## Phase 4 — Reporting build

### Task 14: `dv_warehouse` and step 90

**Files:** `reporting_40_curated_views.sql`, `reporting_90_smoke_tests.sql`, `reporting_50_roles_grants.sql`

- [ ] **Step 1:** In step 40, under *Conformed dimensions*:
  ```sql
  -- dv_warehouse — one row per company / facility / warehouse. warehouse_key is the
  -- single-column key Power BI relationships need (kv_* views carry the same concat).
  CREATE OR REPLACE VIEW ct_reporting.dv_warehouse
  DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
  SELECT
      p.cpy_cd AS company_code,
      p.facl   AS facility_code,
      p.whse   AS warehouse_code,
      concat(p.cpy_cd, '|', p.facl, '|', p.whse) AS warehouse_key
  FROM ct_master.v_scwt_whse_parms AS p;
  ```
- [ ] **Step 2:** Step 90: COUNT of `kv_` views; ASSERT every `kv_` view **not starting `kv__`** (C7) has `bucket DateTime` and `bucket_date Date`; ASSERT no `kv_` column is `UInt64` or `Decimal(38, …)` (R4); ASSERT `kv__catalog`, `kv__status`, `kv__thresholds` exist; ASSERT `dv_warehouse` has no duplicate `warehouse_key`; ASSERT `ct_metric` grants no consumer role.
- [ ] **Step 3:** Step 50 comment on the builder user.
- [ ] **Verify:** zero ASSERT rows.

### Task 15: step 60, nightly

**Files:** `scripts/clickhouse/reporting/reporting_60_metrics.py`, `README.md`

- [ ] **Step 1: subcommands** (requests only; `CT_API_URL` as in step 10).
  - `generate`: every measure's `GET /accumulators/{id}/ddl` into `generated/ct_reporting_measures.sql`, with a header listing id, status, mode and source. Changes nothing.
  - `apply`: `POST /accumulators/build`; prints id, status, mode, error; exit 1 on any error.
  - `reconcile [--days 30]`: `GET /accumulators/{id}/reconcile` for every live SUM or COUNT measure; exit 1 on a mismatch.
  - `check` fails (exit 1) when: a live measure has no `kv_` view; an `kv_` view not starting `kv__` has no measure (C7); a pre-aggregated measure has no MV; any row of `kv__status` has a non-empty `last_exception` (R2); any `is_stale` is 1; a split measure's cold table last refreshed more than 26 hours ago (Phase 7).
- [ ] **Step 2: nightly (R2).** README: run `python reporting_60_metrics.py check` and `reporting_95_source_check.sql` nightly from the same host cron (or a scheduled agent), alerting on a non-zero exit.
- [ ] **Step 3: restart storm (R7).** README and `docs/docker-services.md`: on the Docker stack refreshable views are not coordinated through Keeper, so after a ClickHouse restart every MV refreshes at once; `RANDOMIZE FOR` spreads only the later cycles. Expect a few minutes of high load and stale tiles after a restart. On ClickHouse Cloud keep Keeper coordination on.
- [ ] **Verify:** drop and rebuild `ct_reporting` (00 → 10 → 20 → 30 → 40 → 50 → 60 → 90): every live view and the three `kv__` views are back; `check` and `reconcile` exit 0. Note that dropping `ct_reporting` does not touch `ct_metric`, so pre-aggregated data survives and the `kv_` views come straight back.

---

## Phase 5 — Power BI

### Task 16: `dax.py` and the export

**Files:** `ct_api/app/metrics/dax.py`, `ct_api/app/api/routes/metrics.py`, `ct_api/tests/test_metric_dax.py`

- [ ] **Step 1: names.** `dax_name(display_name)` strips `[` and `]` and collapses whitespace. A base measure whose name a metric also uses becomes `<name> (base)`; any other collision appends ` (<id>)`. Table name is `kv_<id>`.
- [ ] **Step 2: base measures.**
  | type | DAX |
  |---|---|
  | COUNT | `SUM ( kv_x[n] )` |
  | SUM | `SUM ( kv_x[total] )` |
  | AVG | `DIVIDE ( SUM ( kv_x[total] ), SUM ( kv_x[n] ) )` |
  | MIN / MAX | `MIN ( kv_x[lo] )` / `MAX ( kv_x[hi] )` |
  | DISTINCT | `DISTINCTCOUNT ( kv_x[distinct_key] )` |
  | LAST | `VAR t = MAX ( kv_x[last_at] ) RETURN CALCULATE ( MAX ( kv_x[last_value] ), kv_x[last_at] = t )` |
  | snapshot | wrap: `VAR d = MAX ( kv_x[bucket_date] ) RETURN CALCULATE ( <expr>, kv_x[bucket_date] = d )` |
- [ ] **Step 3: metric measures.** Translate the `formula.py` syntax tree (reuse `_parse`): measure id → `[<measure name>]`; `a / b` → `DIVIDE ( a, b )`; `+ - *` infix; unary minus → `- ( x )`; `IF ( c, a, b )`; `MIN` / `MAX` nested pairwise beyond two arguments; `ABS`; `CLAMP(x, lo, hi)` → `MIN ( MAX ( x, lo ), hi )`; `==` → `=`, `!=` → `<>`; `and` / `or` → `&&` / `||`; `not` → `NOT ( … )`.
- [ ] **Step 4: last year and routes.** When `compare_last_year`: `<M> LY = CALCULATE ( [<M>], SAMEPERIODLASTYEAR ( dv_calendar[calendar_date] ) )` and `<M> YoY % = DIVIDE ( [<M>] - [<M> LY], [<M> LY] )`. Routes: `GET /metrics/export/powerbi.dax` (`text/plain`, attachment) and `GET /metrics/{id}/dax`. Measures that are not live are listed in a trailing comment, not exported.
- [ ] **Step 5: header with versions (R5).**
  ```
  // Control Tower metric definitions — generated 2026-10-03T09:00Z from ct-api
  // Buckets are warehouse-local wall-clock (Africa/Johannesburg). Relate kv_*[bucket_date] to dv_calendar[calendar_date]
  // and kv_*[warehouse_key] to dv_warehouse[warehouse_key]. Freshness: kv__status. Thresholds: kv__thresholds.

  // ---- kv_shipped_qty · Shipped Qty · v1 · owner Daryl · M-073 · pre-aggregated, every 60 min
  Shipped Qty = SUM ( kv_shipped_qty[total] )
  // ---- Metric fill_rate_qty · v2 · owner Daryl · M-073
  Fill Rate by Qty = IF ( [Order Qty] > 0, DIVIDE ( [Shipped Qty], [Order Qty] ) * 100, 0 )
  ```
- [ ] **Step 6: status measures.** Per metric, `<M> Status` returning `"red"`, `"amber"`, `"green"` or blank from `kv__thresholds` (latest `effective_from` on or before the filter's last date, warehouse row before the `''` row), for conditional formatting. One shared `Data As Of = MIN ( kv__status[last_success_time] )`.
- [ ] **Step 7: tests.** Every formula node; `DIVIDE` for every division; snapshot wrapper; LY / YoY; name collisions; comparison translation; non-live measures skipped; version comments; status measure shape; `Data As Of`.
- [ ] **Verify:** `curl localhost:8001/api/v1/metrics/export/powerbi.dax` pastes into a model with no syntax error.

### Task 17: Power BI pilot report (manual)

- [ ] Connect with the ClickHouse connector in **DirectQuery** mode (R4), as a named `ct_powerbi_reader` user. Load the pilot `kv_` views, `kv__status`, `kv__thresholds`, `kv__catalog`, `dv_calendar`, `dv_warehouse`. Check that no column needs a manual type change.
- [ ] Relationships: `kv_*[bucket_date]` → `dv_calendar[calendar_date]`, with `dv_calendar` marked as the date table; `kv_*[warehouse_key]` → `dv_warehouse[warehouse_key]`. `kv_pick_qty` has no facility, so relate its `warehouse_code` to `dv_warehouse[warehouse_code]` only if that is unique; otherwise leave it unrelated and say so on the page.
- [ ] Paste the DAX. Each page carries a `Data As Of` card. Value colours use the `<M> Status` measures.

---

## Phase 6 — Pilot and reconciliation

### Task 18: define the pilot in the Config UI

| Measure | Source | Aggregate / column | Date column | Breakdowns | Filter | Refresh |
|---|---|---|---|---|---|---|
| `shipped_qty` | `dv_shipment_line` | SUM `shipped_qty` | `header_ship_date` (Date → `1d`) | `company_code, facility_code, warehouse_code, customer_code` | — | 60 min |
| `order_qty` | `dv_shipment_line` | SUM `order_qty` | `header_ship_date` | same | — | 60 min |
| `orders_shipped` | `dv_shipment_line` | DISTINCT `order_number` | `header_ship_date` | `company_code, facility_code, warehouse_code` | `shipped_qty > 0` | 60 min |
| `tasks_completed` | `dv_task` | SUM `is_complete` | `completed_ts` (`1h`) | `company_code, facility_code, warehouse_code, department_code, task_type_code` | — | 2 min |
| `labour_minutes` | `dv_labour_session` | SUM `paid_minutes` | `started_ts` (`1h`) | `company_code, facility_code, warehouse_code, department_code` | — | 2 min |
| `pick_qty` | event *Perform a Pick* | SUM `Pick Qty` | `timestamp` (`1h`) | `Warehouse → warehouse_code, Company → company_code, Section, Assignment` | — | 2 min |

| Metric | Formula | Unit | Standard | Thresholds |
|---|---|---|---|---|
| `fill_rate_qty` | `IF(order_qty > 0, shipped_qty / order_qty * 100, 0)` | `%` | M-073 | red `< 95`, amber `< 98`, green `>= 98` (confirmed 3 Oct 2026) |
| `tasks_per_labour_hour` | `IF(labour_minutes > 0, tasks_completed / (labour_minutes / 60), 0)` | `tasks/h` | stand-in for M-074 | — |
| `orders_shipped_count` | `orders_shipped` | `orders` | — | — |
| `pick_units` | `pick_qty` | `units` | — | — |

Owner and plain-language definition are filled on every row.

- [ ] **Step 1:** Create from the UI only. Every measure Live and pre-aggregated (all are used by a metric). `shipped_qty`, `order_qty` and `orders_shipped` refresh every 60 minutes; the rest every 2.
- [ ] **Step 2 — Beacon vs direct:** 30-day daily cards by warehouse against hand queries on the `dv_` views; `reconcile --days 30` exits 0.
- [ ] **Step 3 — Power BI vs Beacon:** the same figures by warehouse and ISO week, and the same RAG colour on the same tile.
- [ ] **Step 4 — Freshness:** every Beacon tile and Power BI page shows an as-of time within two refresh intervals; stopping one MV greys only the tiles that use it.
- [ ] **Step 5 — Rebuild:** Task 15's verify.
- [ ] **Step 6 — Event path:** where pick events exist, `pick_units` matches `sum(pick_qty)` over `perform_a_pick_raw FINAL` for the same local window, as of the last refresh.
- [ ] **Step 7 — Load:** open one board in ten browser sessions; `system.query_log` shows query-cache hits for the repeated card queries, and p95 card latency under 500 ms.

### Task 19: docs and record

- [ ] `docs/architecture.md`, `CLAUDE.md`, `docs/docker-services.md`: `kv_` / `kv__` conventions, pre-aggregation by default, `ct_metric`, the builder user, freshness, step 60 nightly, the local wall-clock rule and the DST refusal, the restart storm, `RATE` removed.
- [ ] Append an *Implementation record* to this file.

---

## Phase 7 — Hot/cold split (gated on refresh time)

Gate: a pre-aggregated measure whose `last_success_duration_ms` in `system.view_refreshes` exceeds half its interval for a day. Step 60 `check` reports such measures as warnings.

### Task 20: split a slow measure

**Files:** `ct_api/app/metrics/ddl.py`, `builder.py`, `models/accumulator.py`, form

- [ ] **Step 1:** `accumulators.split_days INTEGER` (NULL = not split; 7 when split). The form shows *Split recent and history* with the measured refresh time.
- [ ] **Step 2: DDL (R1, corrected by C2).** With `L = toStartOfDay(<local_wallclock('now()', tz)>)` (naive local midnight, A1):
  ```sql
  CREATE TABLE ct_metric.agg_<id>_cold ( tenant_id UInt16, <cols>, _boundary DateTime ) ENGINE = MergeTree ORDER BY (…);
  CREATE TABLE ct_metric.agg_<id>_hot  ( tenant_id UInt16, <cols> )                     ENGINE = MergeTree ORDER BY (…);

  -- history: refreshed nightly; records the boundary it used
  CREATE MATERIALIZED VIEW ct_metric.agg_<id>_cold_mv
  REFRESH EVERY 1 DAY OFFSET 2 HOUR RANDOMIZE FOR 30 MINUTE SETTINGS refresh_retries = 3
  TO ct_metric.agg_<id>_cold (tenant_id UInt16, <cols>, _boundary DateTime) AS
  SELECT toUInt16(<tenant>) AS tenant_id, <cols>, L - INTERVAL <split_days> DAY AS _boundary
  FROM ( <measure select> ) WHERE bucket < L - INTERVAL <split_days> DAY;

  -- recent: one extra day, so it always reaches back to the boundary the cold table used
  CREATE MATERIALIZED VIEW ct_metric.agg_<id>_hot_mv
  REFRESH EVERY <refresh_minutes> MINUTE RANDOMIZE FOR 30 SECOND SETTINGS refresh_retries = 3
  TO ct_metric.agg_<id>_hot (tenant_id UInt16, <cols>) AS
  SELECT toUInt16(<tenant>) AS tenant_id, <cols>
  FROM ( <measure select> ) WHERE bucket >= L - INTERVAL <split_days + 1> DAY;

  CREATE OR REPLACE VIEW ct_reporting.kv_<id> DEFINER = CURRENT_USER SQL SECURITY DEFINER AS
  SELECT <cols> FROM ct_metric.agg_<id>_cold WHERE tenant_id = toUInt16(<tenant>)
  UNION ALL
  SELECT <cols> FROM ct_metric.agg_<id>_hot
  WHERE tenant_id = toUInt16(<tenant>)
    AND bucket >= (SELECT max(_boundary) FROM ct_metric.agg_<id>_cold);
  ```
  No bucket is counted twice, because the hot rows start exactly where the cold rows end. No bucket is missing as long as the cold table refreshed within the last day, which step 60 `check` asserts (26 hours). An empty cold table gives `max(_boundary) = 1970-01-01`, so all hot rows show.
- [ ] **Step 3:** Builder sequence: create both tables, refresh cold then hot, wait for both, then switch `kv_`. Unsplitting drops both and returns to the single table.
- [ ] **Verify:** split the slowest pilot measure; `/values` and `reconcile` identical before and after; hot refresh time under a quarter of its interval.

---

## Tests

| File | Covers |
|---|---|
| `test_metric_ddl.py` | SQL per aggregate; Power BI casts; Date / Nullable time; aliases; `warehouse_key`; filter; time zone; pre-aggregation DDL with explicit columns, jitter, retries, tenant predicate; hot/cold boundary SQL |
| `test_metric_builder.py` | Probe and refresh failures keep the deployed state; mode switches; auto mode; refresh defaults; reconcile tolerance |
| `test_metric_catalog.py` | Catalogue escaping and empty case; status regex for single, hot and cold MVs; plain views in status; thresholds export |
| `test_metric_thresholds.py` | Rule parsing; evaluation order; rejection of free text |
| `test_accumulators_api.py` | Save → build; 422; 409; `sources`; `preview`; `RATE` refused; uniqueness; version bump only on number-changing fields |
| `test_metric_tz.py` | Resolution order; unknown zone; DST zone refused |
| `test_metric_window.py` | Partial bucket; period-to-date previous window; minute flooring; weeks and months; last year; grain |
| `test_metric_sql.py` | `kv_` queries per type and bucket kind; snapshot; `WITH FILL` steps; latest bucket |
| `test_values.py` | Reads `kv_`; 422s; breakdown resolution; 500 on draft; freshness fields; `rag`; query cache settings; `compare=last_year` |
| `test_metrics.py` | Enrichment; uniqueness; thresholds validation; `rebuilt_measures` |
| `test_metric_dax.py` | Formula nodes; `DIVIDE`; snapshot; LY / YoY; version comments; status measures; `Data As Of` |
| `ct_ui` tests | Breakdowns from the API; preset filtering; weekly / monthly validation; freshness stamp and stale state; partial bucket styling; `rag` colour |

Run: `docker compose run --rm ct-api sh -c "pip install -q pytest pytest-asyncio httpx aiosqlite && python -m pytest tests -q"`; `cd ct_config && npm run build`; `cd ct_ui && npm test && npm run build`.

---

## Rollout order and rollback

1. Phase 1 ships first. New columns default to today's behaviour and `/values` still reads `_raw`. Run `scripts/ch_apply_access.sh` (creates `ct_metric` and the builder), then `POST /accumulators/build`, and fix `whse_demand`.
2. Phase 2 switches `/values` to the views. Rollback is a redeploy of the previous `ct-api` image; views and MVs are harmless when unread. To stop all refresh load as well: `SYSTEM STOP VIEWS` (or drop `ct_metric`).
3. Phases 3 and 4 in any order after 2. Phase 5 needs 1. Phase 6 needs 1–5. Phase 7 waits for its gate.
4. A `ct_reporting` rebuild (step 00) deletes every `kv_` and `kv__` view until step 60 runs; `ct_metric` and its data are unaffected.

## Risks

- **Refresh load.** Pre-aggregation by default turns every metric-backed measure into a job that reads its whole source every 2 minutes. With the pilot's six that is trivial; with 75 measures over `dv_task` it may not be. `last_success_duration_ms` is watched by step 60 and is the Phase 7 gate. Daily measures refresh hourly.
- **Restart storm** on the Docker stack (R7), documented in Task 15.
- **Definer views and the builder's grants.** If the builder loses `SELECT` on `ct_events` or `ct_reporting`, every refresh fails. `kv__status` shows the exception and step 60 fails the same night.
- **Freshness is refresh time, not source time.** `as_of` says when the measure last recomputed, not how current the replica was. A stalled CDC feed with healthy refreshes still looks fresh. Joining feed lag (`_captured_at` − `_commit_ts`) into `kv__status` is a follow-up.
- **Dirty source dates** pass through (tasks completing in 2027); fix in the data or a `dv_` filter.
- **Display-name churn** breaks pasted DAX; versions in the header make a stale paste visible.
- **Float64 totals** lose exactness beyond 2^53. Quantities and minutes are far below it; currency, if it ever arrives, needs a decision.

## Out of scope

- Per-warehouse, dated targets (the targets spec fills `kv__thresholds` with real keys).
- `ct-query` exposing `kv_` views as Tier 1 datasets.
- A Power BI project template (D6, later).
- Multi-tenant filtering inside plain `kv_` views (they inherit from `dv_`/`rv_`); pre-aggregated views already filter on the tenant constant.
- Daylight-saving zones (refused until D7 is extended).

---

## Implementation record (2026-10-03)

Built on branch `feat/metric-definitions`, cut from `feat/csv-snapshot-feeds` because the running stack is built from it; its pull request goes in after that one.

| Task | State | Notes |
|---|---|---|
| 1 Data model | Done | Lifespan ALTERs and Alembic 012. `preaggregate` became three-way in a one-shot `DO` block, so a measure later forced off stays off. |
| 2 Generator | Done | Two-level SELECT: the inner level renames source columns to `_b`, `_k0…`, `_v`, `_t`, so a breakdown alias never shadows a column the filter uses. Placeholder dates at both ends of the ClickHouse range excluded (see findings). |
| 3 Builder user | Done | Applied locally and, on 3 Oct, on ClickHouse Cloud (owner's decision). The builder password is a strong value in `.env`, the same on both servers. |
| 4 Builder and save path | Done | As built: a hash of the DDL in the refreshable view's COMMENT; a rebuild serves the plain SELECT until the new table has refreshed. Names unique within measures and within metrics (A10 relaxed). |
| 5 Support views | Done | Read by a Power BI analyst account, including refresh state from `system.view_refreshes` through the definer. |
| 6 Windows and time zone | Done | Plus `GET/PUT /settings/tenant-timezone`. |
| 7 `sql.py` | Done | |
| 8 `/values` | Done | |
| 9 Metrics route | Done | Breakdowns, detail level, rebuilt measures, DAX routes. |
| 10 Migrate existing measures | Partly | Built on Cloud; the four existing measures are event-sourced and stay in error because Cloud has no `ct_events`. |
| 11, 12 Config UI | Done | `npm run build` clean; two lint warnings are in an untouched page. |
| 13 Beacon | Done | 240 tests pass; the one lint error is in an untouched chart component. |
| 14 `dv_warehouse`, step 90 | Done | Applied locally: `CLICK|1|01`, `CLICK|1|02`. |
| 15 Step 60 | Done | `generate`, `apply`, `check`, `reconcile`. |
| 16 DAX | Done | |
| 17 Power BI report | Not started | Manual. The views are now on Cloud, where Power BI reads, and `ct_powerbi_reader` covers them. |
| 18 Pilot | Done on Cloud | Five measures and three metrics created through the API (the Config UI's path) and verified on Cloud; see *Pilot on ClickHouse Cloud*. Pick units left out: its event data is not on Cloud. |
| 19 Docs | Done | `CLAUDE.md`, `docs/architecture.md`, `docs/docker-services.md`, reporting README. |
| 20 Hot/cold split | Not started | Gated. |

**Tests.** `ct_api`: 680 pass; the one failure, `test_connections_spec.py::test_known_types`, predates this branch (it was not updated when `csv` became a connection type). `ct_ui`: 240 pass. `ct_config`: type-check and build clean.

**End to end on the local ClickHouse (17 of 17 checks).** The five pilot replica measures and three metrics, defined in a throwaway database and built by the real builder: all pre-aggregated automatically; no column Power BI cannot load; `kv__status` fresh and error-free as an analyst reads it; fill rate over 12 months 85.902318 % from `/values` and from a direct query on `dv_shipment_line`, and the same per warehouse; 7,950 distinct orders both ways; a two-source metric (tasks per labour hour, 1.52) split by a shared breakdown; an hourly card on a daily metric refused with 422; reconcile exact for shipped qty (2,250,377), order qty (2,619,693), completed tasks (220,324) and paid minutes (8,688,375); every metric exported to DAX; everything removed afterwards.

**Findings while building.**

- **The running API reads ClickHouse Cloud, not the local container.** The designated event connection is "Clickhouse-Cloud" (`ct_master` as its default database). Cloud has `ct_master` and `ct_reporting` (`dv_`, `rv_`, `rh_`; 2.5 M shipment lines) but no `ct_events`. So the four existing event-sourced measures cannot build there, and before this branch `/values` was already failing on Cloud for them, including the Total Demand card.
- **The assistant's metric preview never worked in the running app.** `preview_metric` passed a `ChResult` where rows were expected. Fixed with an adapter; the tests had used a fake that returned rows.
- **Placeholder dates in `dv_task.completed_ts`.** 5 rows on the epoch day (empty CSnx dates) and 4 at `2106-02-07 06:28:15`, the top of the ClickHouse range, from source dates clamped at `2149-06-06` (DB2 sentinels). Excluded by the time guard. One genuine 2027 completion is left in.
- **Read-only users cannot take per-query settings.** The query cache for `ct_ai` lives in its profile; `/values` adds it per query.
- **Refresh default.** 60 minutes for any daily measure, not only a Date source, so the API can state it without asking ClickHouse.

**Pilot on ClickHouse Cloud (3 Oct 2026).** The owner chose to build on Cloud. `ct_metric` and `ct_metric_builder` were created there with a strong password kept in `.env`; the builder can create views in `ct_reporting`, reads `dv_task` (418,499 rows) through them, and is refused on `ct_master`. The pilot measures `shipped_qty`, `order_qty`, `orders_shipped`, `tasks_completed`, `labour_minutes` and metrics `fill_rate_qty`, `tasks_per_labour_hour`, `orders_shipped_count` were created through the API, with owner, definition and standard reference. Creating the metrics switched all five measures to pre-aggregated, as designed.

| Check on Cloud | Result |
|---|---|
| Objects | 5 tables and 5 refreshable views in `ct_metric`; 5 `kv_` and 3 `kv__` views in `ct_reporting`; no UInt64 or Decimal column |
| `kv__status` | all five pre-aggregated, `Scheduled`, under a minute old, no errors; the four event measures listed without a refresh |
| Fill rate, 12 months | 95.224728 % from `/values` and from a direct query on `dv_shipment_line`; amber |
| Fill rate by warehouse | 01: 96.637 %, 02: 92.234 %, both equal to the direct query |
| Orders shipped, 12 months | 29,456 both ways |
| Tasks per labour hour | 7.31 over the last 7 days; by warehouse 02: 3.76, 01: 0.57 |
| Reconcile, 366 days | exact: shipped 17,416,578; ordered 18,289,974; tasks 414,802; paid minutes 11,668,038 |
| Power BI role | `ct_powerbi_reader` has `SELECT, dictGet ON ct_reporting.*`: it reaches the `kv_`/`kv__` views and not `ct_metric` |

Found on Cloud:

- **ClickHouse 26.6 reads `COMMENT` after a subquery as its alias.** The first pre-aggregation build failed with a syntax error there (26.9 locally accepted it). The measures kept serving their plain views, as designed. Fixed by aliasing the subquery (`) AS measure`); rebuilt cleanly.
- **Department is not a shared dimension.** `dv_task.department_code` is `**` or blank on nearly every row (325,476 `**`, 79,086 blanks), while labour sessions carry PC, MC, IN, DP. Splitting tasks per labour hour by department gave one meaningless row, so `tasks_completed` no longer offers department; the metric offers company, facility and warehouse.
- **`test_analyst` has a different password on Cloud** than the one in step 50, so the analyst sign-in was checked through the role's grants instead.

**Open items for the owner.**

1. **The four existing measures** are event-sourced and stay in error on Cloud until `ct_events` exists there; `whse_demand` also needs its `Ship Date` breakdown fixed (A8). Delete them, or wait for event data on Cloud.
2. **Beacon's assistant on Cloud.** `ct_ai` does not exist on Cloud, so the assistant's SQL and metric previews fail there. This predates this branch. Apply `clickhouse/access/ct_ai_user.sql` on Cloud (with a strong password) if the assistant should work against it.
3. **Power BI pilot report** (Task 17): connect in DirectQuery as a `ct_powerbi_reader` user and paste `/api/v1/metrics/export/powerbi.dax`.
