# CDC Replica Feeds Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Steps give signatures, SQL and the code for the parts that are easy to get subtly wrong (commit trimming, per-table flush, dedup tokens, PEL drain); routine wiring is described rather than spelled out.

**Goal:** Add a `cdc` load mode to batch feeds. `cdc-service` polls the ASN change-data tables for every enabled `cdc` feed with persisted, commit-aligned offsets, publishes one message per changed row to a single Redis stream `ct.replica`, and two subscribers land those rows in ClickHouse with per-table batching — `ct-replica-raw` into an append-only MergeTree `<t>_raw`, `ct-replica-current` into a ReplacingMergeTree `<t>_current`. The existing runner seeds a new feed's starting rows on demand.

**Architecture:** One DB2 read fans out to business events (unchanged) and replica rows (new). Offsets live in a Redis hash and are written after publish, only at commit boundaries. Subscribers share one codebase (`ct_replica_writer/`, `SINK_MODE=raw|current`), buffer per table, flush on size / age / memory cap, insert with a deterministic `insert_deduplication_token`, then `XACK`. Delivery is at-least-once end to end; every sink is idempotent.

**Tech Stack:** Python 3.12, ibm_db, redis, clickhouse-connect, FastAPI/SQLAlchemy (ct-api), React 19 + zod (ct_config), Docker Compose, pytest.

**Spec:** `docs/superpowers/specs/2026-09-12-cdc-replica-feeds-design.md`

**Prerequisite (outside this plan):** ASN capture is set up on `CLICKS` per `docs/db2-cdc-setup.md` — control tables in `ASN`, registrations for the pilot table(s) with `COLS ALL IMAGE BOTH`, CD tables in `CSNX_CDC`. As of 2026-09-12 both schemas are empty on `CLICKS`. The `db2scripts/*.asn` files still name `CSNXCQA` and must be pointed at `CLICKS` before use.

---

## File Map

### New directories

| Directory | Purpose |
|---|---|
| `ct_replica_writer/` | Redis -> ClickHouse subscriber. One image, two deployments (`raw`, `current`). |
| `ct_replica_writer/tests/` | pytest, pure functions only |
| `ct_csnx/tests/` | First tests for the CDC service (pure functions only) |

### New files

| File | Responsibility |
|---|---|
| `ct_api/alembic/versions/002_cdc_replica_feeds.py` | Record of the `batch_feeds` schema change (applied at runtime by the lifespan, as `001` was) |
| `ct_csnx/offsets.py` | `OffsetStore` protocol + `RedisOffsetStore` (hash `ct.cdc.offsets`) |
| `ct_csnx/cd_registry.py` | `CDTable` dataclass, per-table discovery from `IBMSNAP_REGISTER`, reconcile against the configured table set |
| `ct_csnx/replica_feed_loader.py` | Fetch `GET /batch-feeds?enabled=true&load_mode=cdc`; index by `(schema, table)` |
| `ct_csnx/poll.py` | Pure helpers: `trim_partial_commit`, `build_replica_message`, `deterministic_event_id` |
| `ct_csnx/tests/test_poll.py` | Trimming incl. single-large-commit; message codec; event_id stability |
| `ct_csnx/tests/test_offsets.py` | Encode/decode round trip |
| `ct_replica_writer/config.py` | Env-backed dataclass (`SINK_MODE`, stream, group, batching knobs, ClickHouse) |
| `ct_replica_writer/loader.py` | Fetch `cdc` feeds from ct-api; snapshot by `feed_id` |
| `ct_replica_writer/message.py` | Decode stream entry -> `ReplicaRow` (hex -> int, op, row dict); mapping/transform to target columns |
| `ct_replica_writer/schema.py` | DDL builders for `_raw`, `_current`, `vh_`, `v_`; `_to_clickhouse_type`, `_q` (copied from `ct_batch/sinks/clickhouse.py`) |
| `ct_replica_writer/buffer.py` | `TableBuffer` — per-table accumulation with size / age / global-cap flush rules |
| `ct_replica_writer/sinks.py` | `RawSink`, `CurrentSink`: `ensure(feed)`, `insert(feed, items)` with dedup token; per-PK collapse in `CurrentSink` |
| `ct_replica_writer/service.py` | Consumer loop: PEL drain, read, buffer, flush, ack, DLQ, status hash; reconcile feeds on interval |
| `ct_replica_writer/requirements.txt` | `redis`, `requests`, `clickhouse-connect`, `python-dotenv`, `pytest` |
| `ct_replica_writer/Dockerfile` | `python:3.12-slim`, same shape as `ct_writer/Dockerfile` |
| `ct_replica_writer/tests/test_buffer.py` | Flush rules |
| `ct_replica_writer/tests/test_schema.py` | DDL text: pk non-nullable, TTL present/absent, dedup window, view SQL |
| `ct_replica_writer/tests/test_sinks.py` | Collapse-per-PK; token derivation |
| `ct_replica_writer/tests/test_message.py` | Decode + mapping |
| `scripts/replica_lag.py` | `XINFO GROUPS ct.replica` + `HGETALL ct.cdc.offsets` pretty-printer |

### Modified files

| File | Change |
|---|---|
| `ct_api/app/models/batch_feed.py` | `load_mode` check gains `cdc`; `schedule_cron` nullable; `keep_history`, `retention_months`; two new check constraints |
| `ct_api/app/main.py` | Lifespan: idempotent `ALTER TABLE batch_feeds ...` statements |
| `ct_api/app/schemas/batch_feed.py` | `LoadMode` gains `cdc`; `schedule_cron: str | None`; new fields; validator rules |
| `ct_api/app/api/routes/batch_feeds.py` | `load_mode` filter on list; mirror validator rules in `update_batch_feed` |
| `ct_config/src/types/batchFeed.ts` | `LoadMode` union, new fields |
| `ct_config/src/lib/schemas/batchFeed.ts` | zod: `cdc` rules; `schedule_cron` optional when `cdc` |
| `ct_config/src/components/batchFeeds/BatchFeedForm.tsx` | Mode entry; conditional fields; payload mapping |
| `ct_config/src/pages/batchFeeds/BatchFeedEditPage.tsx` | "Run now" -> "Seed now" when `cdc` |
| `ct_csnx/config.py` | `replica_stream`, `replica_batch_rows`, `replica_stream_maxlen`, `offsets_key`, `status_key` |
| `ct_csnx/service.py` | Use registry + offset store; bounded commit-aligned polls; replica publish; status |
| `ct_csnx/transformer.py` | `event_id` from `uuid5` of CD identity (line 199) |
| `ct_csnx/requirements.txt` | add `pytest` (dev) |
| `ct_batch/feed_loader.py` | `keep_history`, `retention_months`, `schedule_cron: str | None` |
| `ct_batch/runner.py` | Accept `load_mode='cdc'`; no watermark for cdc |
| `ct_batch/scheduler.py` | Skip feeds with `load_mode='cdc'` / null cron |
| `ct_batch/sinks/clickhouse.py` | `cdc` seed body |
| `ct_batch/tests/test_clickhouse_sink.py` | Seed tests |
| `docker-compose.yml` | cdc-service env; `ct-replica-raw`, `ct-replica-current` |
| `docs/docker-services.md` | Two new services, new env vars, new Redis keys |
| `CLAUDE.md` | Directory table + service list |

---

## Phase 1 — Config surface (ct-api + Config UI)

### Task 1: `batch_feeds` schema change

**Files:** `ct_api/app/models/batch_feed.py`, `ct_api/app/main.py`, `ct_api/alembic/versions/002_cdc_replica_feeds.py`

- [x] **Step 1: Model.** In `BatchFeed.__table_args__` change the load-mode check to `"load_mode in ('full_refresh','incremental','snapshot_append','cdc')"`. Add:
  ```python
  CheckConstraint("load_mode = 'cdc' or schedule_cron is not null", name="batch_feeds_cdc_schedule_check"),
  CheckConstraint(
      "load_mode <> 'cdc' or (target_type = 'clickhouse' and cardinality(primary_key_columns) > 0)",
      name="batch_feeds_cdc_target_check",
  ),
  ```
  Make `schedule_cron: Mapped[str | None] = mapped_column(String(100), nullable=True)`. Add
  `keep_history: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default=text("true"))` and
  `retention_months: Mapped[int | None] = mapped_column(Integer, nullable=True)`.
- [x] **Step 2: Lifespan DDL.** In `ct_api/app/main.py` after the existing `atlas_cards` ALTER, add one `try/except` per statement (same style):
  ```sql
  ALTER TABLE batch_feeds ADD COLUMN IF NOT EXISTS keep_history BOOLEAN NOT NULL DEFAULT TRUE
  ALTER TABLE batch_feeds ADD COLUMN IF NOT EXISTS retention_months INTEGER
  ALTER TABLE batch_feeds ALTER COLUMN schedule_cron DROP NOT NULL
  ALTER TABLE batch_feeds DROP CONSTRAINT IF EXISTS batch_feeds_load_mode_check
  ALTER TABLE batch_feeds ADD CONSTRAINT batch_feeds_load_mode_check CHECK (load_mode IN ('full_refresh','incremental','snapshot_append','cdc'))
  ALTER TABLE batch_feeds DROP CONSTRAINT IF EXISTS batch_feeds_cdc_schedule_check
  ALTER TABLE batch_feeds ADD CONSTRAINT batch_feeds_cdc_schedule_check CHECK (load_mode = 'cdc' OR schedule_cron IS NOT NULL)
  ALTER TABLE batch_feeds DROP CONSTRAINT IF EXISTS batch_feeds_cdc_target_check
  ALTER TABLE batch_feeds ADD CONSTRAINT batch_feeds_cdc_target_check CHECK (load_mode <> 'cdc' OR (target_type = 'clickhouse' AND cardinality(primary_key_columns) > 0))
  ```
  Drop-then-add is not atomic; the `ADD CONSTRAINT` is inside its own try so a duplicate on a second boot is swallowed like the others.
- [x] **Step 3: Migration file** `002_cdc_replica_feeds.py` with the same statements in `upgrade()` and reverse in `downgrade()`, `down_revision = "001"`. Not run — recorded, matching `001`.
- [x] **Verify:** `docker compose up -d --build ct-api`; `docker compose logs ct-api | grep -i error` is clean; `psql` via proxy: `\d batch_feeds` shows the two columns, nullable `schedule_cron`, three constraints.

### Task 2: API schemas and routes

**Files:** `ct_api/app/schemas/batch_feed.py`, `ct_api/app/api/routes/batch_feeds.py`

- [x] **Step 1:** `LoadMode = Literal["full_refresh", "incremental", "snapshot_append", "cdc"]`. On `BatchFeedBase`: `schedule_cron: str | None = None`, `keep_history: bool = True`, `retention_months: int | None = None`. Extend `_check_load_mode_requirements`:
  ```python
  if self.load_mode == "cdc":
      if self.target_type != "clickhouse":
          raise ValueError("load_mode='cdc' requires target_type='clickhouse'")
      if not self.primary_key_columns:
          raise ValueError("load_mode='cdc' requires at least one primary_key_columns entry")
  elif not self.schedule_cron:
      raise ValueError("schedule_cron is required unless load_mode='cdc'")
  ```
  Same three fields on `BatchFeedUpdate` as optionals.
- [x] **Step 2:** `list_batch_feeds` gains `load_mode: LoadMode | None = Query(None)` and `stmt.where(BatchFeed.load_mode == load_mode)` when given. In `update_batch_feed` mirror the new rules alongside the existing incremental/snapshot checks (compute the effective `target_type`, `primary_key_columns`, `schedule_cron`).
- [x] **Step 3:** In `create_batch_feed` pass `keep_history=data.keep_history, retention_months=data.retention_months`.
- [x] **Verify:** `curl -s -X POST localhost:8001/api/v1/batch-feeds -d '{...load_mode:"cdc", target_type:"postgres"...}'` -> 422 naming target_type; a valid `cdc` body -> 201 with `schedule_cron: null`; `GET /batch-feeds?enabled=true&load_mode=cdc` returns only it.

### Task 3: Config UI

**Files:** `ct_config/src/types/batchFeed.ts`, `ct_config/src/lib/schemas/batchFeed.ts`, `ct_config/src/components/batchFeeds/BatchFeedForm.tsx`, `ct_config/src/pages/batchFeeds/BatchFeedEditPage.tsx`

- [x] **Step 1: Types.** `LoadMode` gains `'cdc'`; `BatchFeed`/`BatchFeedCreate` gain `keep_history: boolean`, `retention_months: number | null`, and `schedule_cron: string | null`.
- [x] **Step 2: zod.** `load_mode: z.enum([... , 'cdc'])`, `schedule_cron: z.string().optional().default('')`, `keep_history: z.boolean().default(true)`, `retention_months: z.coerce.number().int().positive().nullable().optional().default(36)`. In `superRefine`: `cdc` requires `destination_type === 'clickhouse'`, at least one `is_primary_key` column; non-`cdc` requires `schedule_cron`.
- [x] **Step 3: Form.** Add to `LOAD_MODES`: `{ value: 'cdc', label: 'CDC replication (ASN)', hint: 'Stream every committed change from the DB2 log via SQL Replication. No schedule.', allowedTargets: ['clickhouse'] }`. When `loadMode === 'cdc'`: hide the schedule and watermark inputs; render a `keep_history` toggle ("Keep change history (`_raw` table)") and `retention_months` input ("History retention, months — blank keeps forever"). Payload: `schedule_cron: values.load_mode === 'cdc' ? null : values.schedule_cron`, plus the two new fields.
- [x] **Step 4: Edit page.** Where the Run-now button is rendered, label it `feed.load_mode === 'cdc' ? 'Seed now' : 'Run now'`; tooltip for cdc: "Loads the table's current rows into ClickHouse once. Start CDC (enable the feed) first."
- [x] **Verify:** `cd ct_config && npm run build` clean; create a `cdc` feed through the UI against the API from Task 2.

---

## Phase 2 — Poller (`ct_csnx`)

### Task 4: Config and offset store

**Files:** `ct_csnx/config.py`, `ct_csnx/offsets.py`, `ct_csnx/tests/test_offsets.py`

- [x] **Step 1: Config fields.**
  ```python
  replica_stream: str = field(default_factory=lambda: os.getenv("REPLICA_STREAM", "ct.replica"))
  replica_batch_rows: int = field(default_factory=lambda: int(os.getenv("REPLICA_BATCH_ROWS", "5000")))
  replica_stream_maxlen: int = field(default_factory=lambda: int(os.getenv("REPLICA_STREAM_MAXLEN", "5000000")))
  offsets_key: str = field(default_factory=lambda: os.getenv("OFFSETS_KEY", "ct.cdc.offsets"))
  status_key: str = field(default_factory=lambda: os.getenv("STATUS_KEY", "ct.cdc.status"))
  ```
- [x] **Step 2: `offsets.py`.**
  ```python
  class OffsetStore(Protocol):
      def get(self, cd_schema: str, cd_table: str) -> tuple[bytes, bytes] | None: ...
      def set(self, cd_schema: str, cd_table: str, commitseq: bytes, intentseq: bytes) -> None: ...

  def encode(commitseq: bytes, intentseq: bytes) -> str: return f"{commitseq.hex()}:{intentseq.hex()}"
  def decode(value: str) -> tuple[bytes, bytes]:
      c, i = value.split(":", 1); return bytes.fromhex(c), bytes.fromhex(i)

  class RedisOffsetStore:
      def __init__(self, r, key: str): ...
      def get(...):  v = self._r.hget(self._key, f"{cd_schema}.{cd_table}"); return decode(v) if v else None
      def set(...):  self._r.hset(self._key, f"{cd_schema}.{cd_table}", encode(commitseq, intentseq))
  ```
- [x] **Step 3: Tests.** Round trip for 10-byte values; `decode` rejects a value without `:`.
- [x] **Verify:** `cd ct_csnx && python -m pytest tests/test_offsets.py`.

### Task 5: CD-table registry and replica feed loader

**Files:** `ct_csnx/cd_registry.py`, `ct_csnx/replica_feed_loader.py`, `ct_csnx/service.py`

- [x] **Step 1: `replica_feed_loader.py`.** Same shape as `mapping_loader.MappingLoader`: `refresh()` fetches `{api}/batch-feeds?enabled=true&load_mode=cdc`, stores `dict[(SCHEMA, TABLE) -> ReplicaFeed(id, schema, table)]`, `refresh_if_stale()`, `lookup(schema, table) -> ReplicaFeed | None`, `tables() -> set[(schema, table)]`. `source_config["schema"]`/`["table"]` upper-cased.
- [x] **Step 2: `cd_registry.py`.** Move `CDTable` and the body of `_discover_cd_tables` into `CDTableRegistry` with:
  - `discover(schema, table) -> CDTable | None` — one `IBMSNAP_REGISTER` lookup + `SYSCAT.COLUMNS` introspection for one table (the existing code, per table). Returns `None` and logs at ERROR if not registered.
  - `reconcile(wanted: set[(schema, table)], offset_store, conn)` — for new tables: `discover`, then `cdt.last_commitseq, cdt.last_intentseq = offset_store.get(...) or _max_seq(conn, cdt)` (today's `_init_offsets` body for one table). For tables no longer wanted: drop from the active list (offset stays in Redis).
  - `active() -> list[CDTable]`.
- [x] **Step 3: Wire into `service.py`.** `wanted = {(m.source_schema.upper(), m.source_table.upper()) for m in loader.mappings} | replica_feeds.tables() | set(config.source_tables as tuples)`. Call `registry.reconcile(wanted, ...)` at startup and whenever either loader refreshes (piggyback on `MAPPING_REFRESH_INTERVAL_S`). Delete `_discover_cd_tables` and `_init_offsets` from the service.
- [x] **Verify:** With a `cdc` feed for `CSNX.SCWT_TASK` enabled and the table registered, logs show `Discovered CD table CSNX_CDC.CD_TASK -> CSNX.SCWT_TASK`; disable the feed and the table drops from the active list on the next reconcile (if no mapping wants it).

### Task 6: Bounded, commit-aligned polling; replica publish; offset persist

**Files:** `ct_csnx/poll.py`, `ct_csnx/service.py`, `ct_csnx/tests/test_poll.py`

- [x] **Step 1: `poll.py` — trimming.**
  ```python
  def trim_partial_commit(rows: list[dict], limit: int) -> tuple[list[dict], bytes | None]:
      """rows are ordered by (COMMITSEQ, INTENTSEQ). If exactly `limit` rows came back the
      last commit may be cut off: drop its rows and return its commitseq so the caller can
      decide. Fewer than `limit` rows means the result was complete."""
      if len(rows) < limit:
          return rows, None
      last = rows[-1]["IBMSNAP_COMMITSEQ"]
      kept = [r for r in rows if r["IBMSNAP_COMMITSEQ"] != last]
      return kept, last
  ```
  Caller rule: if `kept` is empty and `last` is not `None`, the single commit is larger than the limit — run `SELECT * ... WHERE IBMSNAP_COMMITSEQ = ? ORDER BY IBMSNAP_INTENTSEQ` with no limit and process all of it as the batch.
- [x] **Step 2: `poll.py` — message.**
  ```python
  def build_replica_message(feed_id, cdt, row, op, captured_at_iso) -> dict:
      image = ({xc[1:]: _serialize(row.get(xc)) for xc in cdt.before_columns} if op == "D" and cdt.before_columns
               else {c: _serialize(row.get(c)) for c in cdt.data_columns})
      return {"feed_id": feed_id, "schema": cdt.source_schema, "table": cdt.source_table, "op": op,
              "commitseq": row["IBMSNAP_COMMITSEQ"].hex(), "intentseq": row["IBMSNAP_INTENTSEQ"].hex(),
              "captured_at": captured_at_iso, "row": image}
  ```
  Move `_serialize` here from `service.py`.
- [x] **Step 3: Poll body.** Replace `_poll_cd_table`:
  1. Query as today but append `FETCH FIRST {config.replica_batch_rows} ROWS ONLY`; fetch all rows into a list.
  2. `rows, cut = trim_partial_commit(rows, limit)`; if `not rows and cut`: re-query that commitseq unbounded.
  3. For each row: `_process_cd_row` (events, unchanged) and, if `replica_feeds.lookup(schema, table)`: append `build_replica_message(...)` to `replica_batch`.
  4. Publish `replica_batch` with one pipeline: `p.xadd(config.replica_stream, {"data": json.dumps(m)}, maxlen=config.replica_stream_maxlen, approximate=True)` per message; `p.execute()`.
  5. Only after both publishes succeed: `offset_store.set(cdt.cd_schema, cdt.cd_table, last_row.COMMITSEQ, last_row.INTENTSEQ)` and update `cdt.last_*` in memory.
  6. `HSET status_key "<cd_schema>.<cd_table>" json({"last_commitseq": hex, "last_poll_at": iso, "rows": n, "replica_rows": len(replica_batch), "error": None})`; on exception write `"error": str(exc)` and do **not** advance the offset.
- [x] **Step 4: Tests.** `trim_partial_commit`: fewer than limit -> unchanged; exactly limit with two commits -> last commit dropped; exactly limit, one commit -> `([], last)`. `build_replica_message`: `D` with before columns uses X-columns; `D` without falls back to data columns; hex lengths are 20.
- [x] **Verify:** Update a row in `CSNX.SCWT_TASK` on `CLICKS`; `docker compose exec redis redis-cli XREVRANGE ct.replica + - COUNT 1` shows it; `HGETALL ct.cdc.offsets` shows the table; restart `cdc-service`, update again, confirm nothing is skipped and the first update is not re-published.

### Task 7: Deterministic `event_id`

**Files:** `ct_csnx/transformer.py`, `ct_csnx/service.py`, `ct_csnx/tests/test_poll.py`

- [x] **Step 1:** `transform_debezium_message(envelope, mappings, lookup_executor)` — the envelope gains `"cd": {"schema": cd_schema, "table": cd_table, "commitseq": hex, "intentseq": hex}` set by `_process_cd_row`. At line 199 replace `str(uuid.uuid4())` with
  ```python
  _NS = uuid.UUID("6f1c3a2e-4b9d-4c1e-9a7f-2d8e5b0c1a3f")  # fixed namespace for CT business events
  def deterministic_event_id(mapping_id: str, cd: dict) -> str:
      return str(uuid.uuid5(_NS, f"{mapping_id}:{cd['schema']}.{cd['table']}:{cd['commitseq']}:{cd['intentseq']}"))
  ```
  falling back to `uuid4()` only when `cd` is absent (the simulator path).
- [x] **Step 2: Test:** same inputs -> same id; different `intentseq` -> different id.
- [x] **Verify:** Kill `cdc-service` between publish and `HSET` (add a temporary `raise` behind an env flag if needed); on restart the re-published events carry the same `event_id`s and `ct_events.events` count does not grow.

---

## Phase 3 — Writers (`ct_replica_writer`)

### Task 8: Scaffold, config, feed loader, message codec

**Files:** `ct_replica_writer/{config.py,loader.py,message.py,requirements.txt,Dockerfile}`, `tests/test_message.py`

- [x] **Step 1: `config.py`.** Fields: `redis_url`, `input_stream="ct.replica"`, `dlq_stream="ct.replica._dlq"`, `sink_mode` (`raw|current`, required), `consumer_group` (default `f"replica-{sink_mode}"`), `consumer_name` (default hostname), `block_ms=500`, `read_count=2000`, `table_batch_rows=20000`, `flush_interval_s=5.0`, `max_buffered_rows=200000`, `autoclaim_idle_ms=300000`, `ct_api_url`, `refresh_interval_s=30`, `status_key=f"ct.replica.status.{sink_mode}"`, `clickhouse_*` (same names as `ct_writer/config.py`).
- [x] **Step 2: `loader.py`.** `FeedLoader.refresh()` -> `GET {api}/batch-feeds?enabled=true&load_mode=cdc`, parse into a `Feed` dataclass (`id, target_schema, target_table, primary_key_columns, keep_history, retention_months, columns: list[Column(source_column, target_column, target_type, transform, nullable)]`); `snapshot() -> dict[feed_id, Feed]`.
- [x] **Step 3: `message.py`.**
  ```python
  @dataclass
  class ReplicaRow:
      feed_id: str; op: str; commitseq: int; intentseq: int; captured_at: str; row: dict

  def decode(payload: dict) -> ReplicaRow | None   # None on bad JSON / missing keys; hex -> int via int(h, 16)
  def map_row(feed: Feed, r: ReplicaRow) -> dict    # {target_column: apply_transform(r.row.get(source_column), transform)}
  ```
  Copy `apply_transform` from `ct_batch/transform.py` (same expression language, same `_SAFE_BUILTINS`).
- [x] **Step 4:** `requirements.txt` and `Dockerfile` as `ct_writer`'s (`COPY *.py .`).
- [x] **Verify:** `python -m pytest tests/test_message.py`.

### Task 9: DDL builders

**Files:** `ct_replica_writer/schema.py`, `tests/test_schema.py`

- [x] **Step 1:** Copy `_TYPE_MAP`, `_DECIMAL_RE`, `_to_clickhouse_type`, `_q` from `ct_batch/sinks/clickhouse.py`. Add `raw_table(feed) = f"{feed.target_table}_raw"`, `current_table(feed) = f"{feed.target_table}_current"`, `history_view(feed) = f"vh_{feed.target_table}"`, `current_view(feed) = f"v_{feed.target_table}"`.
- [x] **Step 2:** `column_defs(feed)` — for each column `f"{_q(c.target_column)} {_to_clickhouse_type(c.target_type, c.nullable and c.target_column not in feed.primary_key_columns)}"` (PK columns never Nullable).
- [x] **Step 3:** `build_raw_ddl(feed) -> list[str]` returns `[CREATE TABLE ..., CREATE VIEW ...]` exactly as in the spec §6, TTL clause only when `retention_months` is not `None`. `build_current_ddl(feed) -> list[str]` likewise. `build_add_column(db, table, col) -> str` for drift.
- [x] **Step 4: Tests.** PK column is non-Nullable even when `nullable=True`; TTL present iff `retention_months`; both engines contain `non_replicated_deduplication_window = 1000`; `v_` view contains `FINAL` and `is_deleted = 0`.
- [x] **Verify:** `python -m pytest tests/test_schema.py`.

### Task 10: `TableBuffer`

**Files:** `ct_replica_writer/buffer.py`, `tests/test_buffer.py`

- [x] **Step 1:**
  ```python
  class TableBuffer:
      """Per-table accumulation. Pure Python; the service loop drives it."""
      def __init__(self, table_batch_rows: int, flush_interval_s: float, max_buffered_rows: int,
                   now: Callable[[], float] = time.monotonic): ...
      def add(self, feed_id: str, msg_id: str, item) -> None:
          # first item for a table records its arrival time
      def ready(self) -> list[str]:
          """feed_ids to flush now: every table over table_batch_rows or older than flush_interval_s;
          if total() >= max_buffered_rows, additionally the largest tables (desc) until the projected
          total after flushing them is under the cap. Order: largest first."""
      def take(self, feed_id) -> list[tuple[str, item]]   # copy; does not clear
      def clear(self, feed_id) -> None                    # drop rows and arrival time
      def total(self) -> int
      def sizes(self) -> dict[str, int]
  ```
- [x] **Step 2: Tests** with an injected clock: size trigger; age trigger; neither -> `[]`; global cap flushes the largest first and stops once under; `clear` resets age so a table doesn't re-trigger immediately.
- [x] **Verify:** `python -m pytest tests/test_buffer.py`.

### Task 11: Sinks

**Files:** `ct_replica_writer/sinks.py`, `tests/test_sinks.py`

- [x] **Step 1: Connection.** `connect(cfg)` uses `clickhouse_connect.get_client(host, port, username, password, secure)` **without** `database=`, then `CREATE DATABASE IF NOT EXISTS {_q(db)}` per feed in `ensure`.
- [x] **Step 2: Token.**
  ```python
  def dedup_token(group: str, table: str, items: list[tuple[str, object]]) -> str:
      ids = sorted(m for m, _ in items)
      return f"{group}:{table}:{ids[0]}:{ids[-1]}"
  ```
- [x] **Step 3: `RawSink`.** `ensure(feed)`: no-op unless `feed.keep_history`; run `build_raw_ddl`, then `ALTER ADD COLUMN IF NOT EXISTS` for any mapped column missing from `system.columns`. `insert(feed, items)`: `rows = [map_row(feed, r) | {"_op": r.op, "_commitseq": r.commitseq, "_intentseq": r.intentseq, "_captured_at": r.captured_at}]`, sort by `(_commitseq, _intentseq)`, `client.insert(f"{db}.{table}", tuples, column_names=cols, settings={"insert_deduplication_token": dedup_token(...)})`. Returns rows written. `wants(feed) -> feed.keep_history`.
- [x] **Step 4: `CurrentSink`.** `ensure(feed)`: `build_current_ddl` + drift. `insert(feed, items)`:
  ```python
  def collapse_latest(rows: list[ReplicaRow], pk: list[str], mapped: Callable) -> list[ReplicaRow]:
      best: dict[tuple, ReplicaRow] = {}
      for r in rows:
          m = mapped(r); k = tuple(m[c] for c in pk)
          if k not in best or (r.commitseq, r.intentseq) > (best[k].commitseq, best[k].intentseq):
              best[k] = r
      return list(best.values())
  ```
  then rows `map_row(...) | {"_commitseq": r.commitseq, "is_deleted": 1 if r.op == "D" else 0, "_captured_at": r.captured_at}`, same insert call with the token derived from the **uncollapsed** items (so a retry of the same Redis batch yields the same token). `wants(feed) -> True`.
- [x] **Step 5: Tests.** `collapse_latest` keeps the highest `(commitseq, intentseq)` per key and preserves a `D` when it is latest; `dedup_token` is order-independent and stable.
- [x] **Verify:** `python -m pytest tests/test_sinks.py`.

### Task 12: Service loop

**Files:** `ct_replica_writer/service.py`

- [x] **Step 1: Startup.** Build `sink = RawSink(cfg) if cfg.sink_mode == "raw" else CurrentSink(cfg)`; `ensure_group(r, stream, group)` (copy from `ct_writer/service.py`); `loader.refresh()`; `for feed in snapshot: if sink.wants(feed): sink.ensure(feed)`.
- [x] **Step 2: PEL drain.**
  ```python
  def drain_pending(r, cfg, buffer, flush_all):
      while True:
          res = r.xreadgroup(cfg.consumer_group, cfg.consumer_name, {cfg.input_stream: "0"}, count=cfg.read_count)
          entries = res[0][1] if res else []
          if not entries: return
          ingest(entries, buffer, ...)
          flush_all()          # insert + ack everything buffered before reading "0" again
  ```
- [x] **Step 3: `ingest(entries)`.** For each `(msg_id, payload)`: `rr = decode(payload)`; if `rr is None` or `rr.feed_id not in feeds` -> `xadd(dlq, {"data": raw, "reason": ...})` + `xack` and continue; if `not sink.wants(feed)` -> `xack` and continue (raw sink skipping a `keep_history=false` table); else `buffer.add(rr.feed_id, msg_id, rr)`.
- [x] **Step 4: `flush(feed_id)`.** `items = buffer.take(feed_id)`; `sink.insert(feed, [rr for _, rr in items])`; `r.xack(stream, group, *[m for m, _ in items])` (chunk to 1000 ids per call); `buffer.clear(feed_id)`; `HSET status_key feed.target_table json({...})`. On exception: log, leave buffer, `time.sleep(min(30, 2 ** attempt))` tracked per table.
- [x] **Step 5: Main loop.** `drain_pending(...)` once; then:
  ```python
  while running:
      res = r.xreadgroup(group, consumer, {stream: ">"}, count=cfg.read_count, block=cfg.block_ms)
      if res: ingest(res[0][1])
      for feed_id in buffer.ready(): flush(feed_id)
      if time_for_reconcile(): loader.refresh(); ensure new feeds; drop buffers for feeds gone
      if time_for_autoclaim(): r.xautoclaim(stream, group, consumer, min_idle_time=cfg.autoclaim_idle_ms, count=1000) -> ingest
  ```
  On `SIGTERM`: stop reading, `flush_all()`, exit.
- [x] **Verify (raw):** `SINK_MODE=raw` locally against compose Redis/ClickHouse; publish 50k test messages for one feed via a small script; observe a handful of large inserts (`system.query_log`), not thousands of small ones. Kill -9 mid-run, restart: `SELECT count() FROM <t>_raw` equals messages published (dedup token held). **Verify (current):** same for `current`; `SELECT count() FROM <t>_current FINAL` equals distinct PKs.

### Task 13: Compose and docs

**Files:** `docker-compose.yml`, `docs/docker-services.md`, `CLAUDE.md`, `scripts/replica_lag.py`

- [x] **Step 1:** `cdc-service.environment` add `REPLICA_STREAM: ct.replica`, `REPLICA_BATCH_ROWS: "5000"`, `REPLICA_STREAM_MAXLEN: "5000000"`, `OFFSETS_KEY: ct.cdc.offsets`, `STATUS_KEY: ct.cdc.status`.
- [x] **Step 2:** Two services, identical except the two marked lines:
  ```yaml
  ct-replica-raw:
    build: { context: ./ct_replica_writer, dockerfile: Dockerfile }
    depends_on:
      redis: { condition: service_healthy }
      ct-api: { condition: service_healthy }
      clickhouse: { condition: service_healthy }
    environment:
      SINK_MODE: raw                        # current
      CONSUMER_GROUP: replica-raw           # replica-current
      REDIS_URL: redis://redis:6379
      INPUT_STREAM: ct.replica
      CT_API_URL: http://ct-api:8001/api/v1
      REFRESH_INTERVAL_S: "30"
      TABLE_BATCH_ROWS: "20000"
      FLUSH_INTERVAL_S: "5"
      MAX_BUFFERED_ROWS: "200000"
      # local ClickHouse (the `clickhouse` service); hardcoded so the cloud values
      # in .env can't override it.
      CLICKHOUSE_HOST: clickhouse
      CLICKHOUSE_PORT: "8123"
      CLICKHOUSE_USER: ct
      CLICKHOUSE_PASSWORD: ct_local_pw
      CLICKHOUSE_SECURE: "false"
    restart: unless-stopped
  ```
- [x] **Step 3:** `docs/docker-services.md`: add both services, the new env vars, the Redis keys (`ct.replica`, `ct.replica._dlq`, `ct.cdc.offsets`, `ct.cdc.status`, `ct.replica.status.*`). `CLAUDE.md`: directory table row for `ct_replica_writer/`, service list, and a note under Important Notes: "a `cdc` feed's initial rows come from **Seed now**; enable the feed first."
- [x] **Step 4:** `scripts/replica_lag.py`: print `XINFO GROUPS ct.replica` (lag, pending per group), `HGETALL ct.cdc.offsets`, `HGETALL ct.cdc.status`, `HGETALL ct.replica.status.raw|current`.
- [x] **Verify:** `docker compose up -d --build`; all services healthy/up; `python scripts/replica_lag.py` shows both groups on `ct.replica`.

---

## Phase 4 — Seed path (`ct_batch`)

### Task 14: `cdc` seed in the runner and ClickHouse sink

**Files:** `ct_batch/feed_loader.py`, `ct_batch/runner.py`, `ct_batch/scheduler.py`, `ct_batch/sinks/clickhouse.py`, `ct_batch/tests/test_clickhouse_sink.py`

- [x] **Step 1: Loader.** `BatchFeed` gains `keep_history: bool = True`, `retention_months: int | None = None`; `schedule_cron: str | None`. Parse both.
- [x] **Step 2: Scheduler.** In `_reconcile`, `if feed.load_mode == "cdc" or not feed.schedule_cron: continue` before the signature check (cdc feeds are never cron-scheduled; `trigger_now` still works).
- [x] **Step 3: Runner.** Add `"cdc"` to the allowed set in `_run_inner`. In `_do_load`, `cdc` behaves like `full_refresh` for watermark purposes (none). `RunContext` unchanged.
- [x] **Step 4: Sink.** In `ClickHouseSink.begin_run/write_batch/commit_run/rollback_run` route `cdc` to:
  ```python
  def _begin_cdc(self, feed, ctx):
      db, base = feed.target_schema, feed.target_table
      missing = [t for t in ([f"{base}_current"] + ([f"{base}_raw"] if feed.keep_history else []))
                 if not self._table_exists(db, t)]
      if missing:
          raise RuntimeError(f"cdc seed: tables {missing} do not exist in {db}. Enable the feed and wait for "
                             f"ct-replica-current/ct-replica-raw to create them, then seed.")
      ctx.seed_at = datetime.now(tz=timezone.utc)

  def _write_cdc(self, feed, ctx, rows):
      cols = [c.target_column for c in feed.columns]
      cur = [tuple(r.get(c) for c in cols) + (0, 0, ctx.seed_at) for r in rows]
      self._client.insert(f"{_q(db)}.{_q(base + '_current')}", cur, column_names=cols + ["_commitseq", "is_deleted", "_captured_at"])
      if feed.keep_history:
          raw = [tuple(r.get(c) for c in cols) + ("R", 0, 0, ctx.seed_at) for r in rows]
          self._client.insert(f"{_q(db)}.{_q(base + '_raw')}", raw, column_names=cols + ["_op", "_commitseq", "_intentseq", "_captured_at"])
      return len(rows)
  ```
  `commit_run`/`rollback_run`: no-op for `cdc` (per-batch inserts are already durable; a failed seed is simply re-run — version 0 rows are idempotent under RMT and harmless duplicates in `_raw` carry `_op='R'`).
- [x] **Step 5: Tests** (stub client as the existing sink tests do): missing tables -> `RuntimeError` naming them; `_write_cdc` sends `_commitseq=0` and `is_deleted=0`; `_raw` insert only when `keep_history`; `_op == "R"`.
- [x] **Verify:** `cd ct_batch && python -m pytest`.

---

## Phase 5 — Pilot on `CLICKS`

### Task 15: `SCWT_TASK` end to end (v0.9 step 6)

- [x] **Step 1:** Confirm registration: `SELECT SOURCE_TABLE, CD_TABLE FROM ASN.IBMSNAP_REGISTER WHERE SOURCE_TABLE='SCWT_TASK'` returns a row; capture is running.
- [x] **Step 2:** In the Config UI create feed `scwt_task_replica`: source `CSNX.SCWT_TASK`, introspect columns, PK `TASK_ID` (confirm against `SYSCAT.KEYCOLUSE`), target `clickhouse` / `ct_master` / `scwt_task`, mode `cdc`, keep history on, retention 36. Save, enable.
- [x] **Step 3:** Within 60 s: `cdc-service` logs discovery; both writers log `ensure` for `ct_master.scwt_task_current` / `_raw`; `SHOW TABLES FROM ct_master` lists both tables and both views.
- [x] **Step 4:** Click **Seed now**. `batch_feed_runs` shows `success`, `rows_written` = `SELECT COUNT(*) FROM CSNX.SCWT_TASK`.
- [ ] **Step 5:** Verify:
  ```sql
  SELECT count() FROM ct_master.v_scwt_task;                       -- = DB2 count
  SELECT _op, count() FROM ct_master.scwt_task_raw GROUP BY _op;   -- R = DB2 count, then I/U/D growing
  ```
  Update a task in DB2; within ~10 s `v_scwt_task` reflects it and `vh_scwt_task` shows the `U` row after the `R` row. Delete a test row; it disappears from `v_` and appears in `vh_` as `D`.
- [ ] **Step 6:** `docker compose restart cdc-service` while updates are flowing; confirm no gap (compare `vh_` against `CD_TASK` for the window) and no duplicates in `_raw` beyond `_op='R'`.

### Task 16: One reference table with `keep_history = false`

- [ ] Pick a small code table already registered (or register one), create a `cdc` feed with keep history **off**, enable, seed. Confirm only `<t>_current` and `v_<t>` exist, `ct-replica-raw` logs that it skips the table, and a code change in DB2 shows up in `v_<t>` within seconds. This proves the 65-table path from v0.9.

---

## Out of scope for this plan (tracked for later)

- Per-table streams via `ct-router` if shared backpressure becomes a problem.
- `IBMSNAP_UOW.IBMSNAP_LOGMARKER` join for true commit timestamps (then re-partition `_raw`).
- Config UI panels for `ct.cdc.status` / `ct.replica.status.*`.
- Postgres `OffsetStore`.
- The same PEL-drain fix for `ct_writer` and `ct_event_store` (they share the defect).

---

## Pilot findings (2026-09-12, `SCWT_TASK` on `CLICKS`)

Result: seed of 221,851 rows in 92 s; `v_scwt_task` = DB2 count; 500-row keyed sample, all 125 columns, 0 mismatches. Steps 5 (live update/delete through `ct.replica`) and 6 (poller restart with no gap) still need a write on `CLICKS`.

Fixed during the pilot (all with tests):

1. **`ct_batch/sinks/clickhouse.py` — value coercion for every ClickHouse write path.** DB2 `TIME` arrives as `datetime.time` and the type map sends it to `String`; clickhouse-connect 1.8 cannot encode it (`'datetime.time' object has no attribute 'encode'`). Values bound for `String` columns are now ISO-formatted; `Date` values are clamped to 1970-01-01..2149-06-06 and `DateTime64` to 1900..2299, which is what the server itself does on its input path. `COMPLETE_DATE` on `CLICKS` holds 9 impossible dates (`0001-07-01`, `8026-08-04`, ...) that would otherwise fail a batch. This also affects the 121 existing `full_refresh` ClickHouse feeds: `clickhouse-connect` is unpinned (`>=0.7.0`) and the 26 Aug success ran an older version. **Recommend pinning** `clickhouse-connect==1.8.0` in `ct_batch`, `ct_replica_writer`, `ct_writer`, `ct_event_store`, `ct_api`.
2. **`ct_replica_writer/schema.py` — views are `CREATE OR REPLACE`.** ClickHouse expands a view's `SELECT *` at creation; `IF NOT EXISTS` left `v_`/`vh_` frozen without columns added by drift `ALTER`s.
3. **`ct_replica_writer/sinks.py` — `_ensure` order is table, drift `ALTER`s, then views**, so a rebuilt view sees the new columns in the same reconcile.

4. **`ct_batch/sources/db2.py` + `BatchFeedForm.mapDb2TypeToPostgres` -- introspect carries DECIMAL precision.** `SYSCAT.COLUMNS` was read without `LENGTH`/`SCALE`, so the UI mapped every `DECIMAL` to `numeric(18,4)`; `SCWT_ITEM.INVENTORY_VALUE DECIMAL(15,5)` and `AVG_UNIT_WEIGHT DECIMAL(11,6)` were silently rounded (169 of 44,000 sampled cells). Discover now returns `DECIMAL(p,s)` and the UI maps it exactly. Existing feeds built by introspect carry the old default; re-introspect any with scale > 4. Second pilot, `SCWT_ITEM` (196,536 rows): seed 52 s, 500-row/88-column sample 0 mismatches after correcting the two types and recreating the tables (type changes are not automated).

Found, not changed:

- The existing `csnx-scwt_task` mapping (copied for the pilot) has drifted from `CLICKS`: it names `SCHEDULE_TASK` and `TASK_SUB_TYPE`, which do not exist there, and omits `AVL_QTY_IMPACT` and `TASK_CREATE_SEQ`. The runner writes a missing source column as NULL silently; the pilot feed was corrected via the API, the batch feed was left alone. Worth a warning in `runner._map_row` when a mapped source column is absent from the fetched row, and a re-introspect of the 121 feeds against `CLICKS`.
- The two phantom columns remain on `ct_master.scwt_task_*` as all-NULL columns (column removal is not automated by design).
- `cdc-service` writes `ct.cdc.status` only when a poll returns rows, so an idle table has no status entry; a periodic heartbeat would make "idle" distinguishable from "dead".
