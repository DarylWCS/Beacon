# CDC Replica Feeds — Design

**Status:** Draft
**Date:** 2026-09-12
**Owner:** Daryl
**Related:**
- Artifact: *Control Tower Feed Architecture* v0.9 (9 Sep 2026) — this design implements its steps 1 and 5
- *ClickHouse Database Architecture v1.0* (15 Sep 2026) — supersedes v0.9 on one point: a change history is kept on **every** captured table, reference tables included
- `2026-05-13-clickhouse-batch-sink-design.md` (the `ClickHouseSink` this extends)
- `2026-06-27-per-event-type-router-design.md` (stream / consumer-group patterns reused here)
- `2026-06-27-current-state-tables-design.md` (`_raw` / `_current` naming)
- `docs/db2-cdc-setup.md` (ASN registration on `CLICKS`)

## Goal

Add a fourth batch-feed load mode, **`cdc`**, that replicates a DB2 table into ClickHouse from the SQL Replication change-data (CD) table instead of re-querying the source. The CDC poller already running in `cdc-service` picks up every committed change, publishes it to one shared Redis stream, and two independent subscribers land it in ClickHouse: one into an append-only **MergeTree** history table (`<t>_raw`), one into a **ReplacingMergeTree** current-state table (`<t>_current`). Each subscriber batches per table so inserts are as large as the traffic allows.

A table becomes a replica feed by configuration alone — no compose edit, no new service per table.

## Non-goals

- Per-table Redis streams (v0.9 planned 51). One stream for now; the router pattern exists if that changes.
- A materialized view from `_raw` to `_current`. The two subscribers replace it (see *Divergences from v0.9*).
- The `ct_reporting` view layer beyond the two per-table views (`v_<t>`, `vh_<t>`) the writers can create for free.
- True commit timestamps from `IBMSNAP_UOW.IBMSNAP_LOGMARKER`. v1 stamps poller capture time; the UOW join is a follow-up.
- Retiring the three existing load modes or the Postgres/Snowflake sinks.
- CD-table pruning policy on DB2 (DBA-owned; noted as a capacity assumption).

## Context — what exists and what is wrong with it

**The poller.** `ct_csnx/service.py` already does the hard part: discovers CD tables from `ASN.IBMSNAP_REGISTER`, introspects their columns, splits `X`-prefixed before-images from after-images, and polls each table ordered by `(IBMSNAP_COMMITSEQ, IBMSNAP_INTENTSEQ)`. It has three defects a replication feed cannot tolerate:

1. **Offsets live in memory.** `CDTable.last_commitseq` is a dataclass field; `_init_offsets()` seeds it from `MAX(COMMITSEQ)` at startup. Every restart skips whatever committed during downtime. v0.9 marks fixing this **Blocking** (step 1).
2. **Unbounded polls.** `_poll_cd_table` runs `SELECT *` with no row limit. A backlog after downtime, or a bulk update on `SCWT_ITEM_MOVEMENT`, is fetched in one cursor and processed row-by-row with no checkpoint until the whole result is consumed.
3. **Table set is an env var.** `CDC_SOURCE_TABLES` is fixed at deploy time, not driven by config.

**The batch runner.** `ct_batch` is `SELECT`-based by construction (`sources/db2.py` issues `SELECT * FROM table [WHERE watermark > ?]`). Its `ClickHouseSink` already knows how to build MergeTree and ReplacingMergeTree tables from a feed's column list and type-maps DB2 types. That DDL knowledge is reused; the SELECT path is reused only for the initial seed.

**The writers.** `ct_writer` (per-event-type) has the exact consumer shape needed — `EventBuffer` with size/time flush, insert-then-`XACK`, config-driven table creation — but keyed by event type on separate streams. The replica writer generalizes that buffer to be keyed by table on one stream.

## Architecture

```
DB2 CLICKS                       cdc-service (ct_csnx)                     Redis
+--------------+   poll, bounded  +--------------------------+
| CSNX_CDC.CD_*| ---------------> | CDTableRegistry           |   business events
|  (ASN log)   |  commit-aligned  |   union of:               | -------------> ct.events --> router --> ct.events.<type>
+--------------+                  |   - CDC mapping tables    |
                                  |   - cdc batch feeds       |   replica rows (one per CD row)
                                  | per-table offsets --------+-> ct.cdc.offsets (hash)
                                  | per-table status  --------+-> ct.cdc.status  (hash)
                                  +--------------------------+ -------------> ct.replica  (single stream, MAXLEN ~)
                                                                                    |
                                                              +---------------------+---------------------+
                                                              v group: replica-raw                        v group: replica-current
                                                   ct-replica-raw (ct_replica_writer)          ct-replica-current (ct_replica_writer)
                                                   per-table buffers -> big inserts            per-table buffers -> collapse per PK -> insert
                                                              |                                            |
                                                              v                                            v
                                                   ClickHouse <db>.<t>_raw   MergeTree           ClickHouse <db>.<t>_current  ReplacingMergeTree(_commitseq)
                                                   + view vh_<t>                                  + view v_<t> (FINAL, is_deleted = 0)

                                  ct_batch -- manual "Seed now" run -- SELECT * FROM source --> _current (version 0) [+ _raw op 'R']
```

One DB2 read serves both consumers. A CD row fans out to the event transform (if a mapping matches) and to `ct.replica` (if the table is an enabled `cdc` feed). Neither path knows about the other.

## Design decisions

### 1. The poller stays in `cdc-service`; it does not become a new service

A CD row is read from DB2 once and fanned out. `SCWT_TASK` is both an event source and a replicated table today; a separate replication poller would read the same CD rows twice and keep two offset sets for one table. It would also duplicate discovery/introspection code that is already correct.

The cost is coupling: a large replica backlog shares the poll loop with the event path. Bounded batches (decision 4) and round-robin across tables keep any one table from monopolizing a cycle.

*Rejected:* a standalone `ct_replicator` service. Cleaner isolation, but double the DB2 load on shared tables and a second copy of the CD-table logic to keep in sync.

### 2. Config: `load_mode = 'cdc'` on the existing `batch_feeds` table

A replica feed is a batch feed. It reuses `source_type='db2'`, `source_config={schema, table}`, `target_type='clickhouse'`, `target_schema` (ClickHouse database), `target_table` (base name — the writers append `_raw` / `_current`), `primary_key_columns` (the `_current` sorting key), and the whole `columns` list with per-column `target_type` and `transform`. The UI's introspect button already pre-populates columns from `SYSCAT.COLUMNS`.

New columns on `batch_feeds`:

| Column | Type | Default | Meaning |
|---|---|---|---|
| `keep_history` | boolean not null | `true` | Whether `ct-replica-raw` writes this table. Architecture v1.0 (15 Sep 2026) keeps a history on every captured table, so this is `true` everywhere today. The column stays as an escape hatch for a table that later proves not to need one. |
| `retention_months` | integer null | `36` in UI | TTL on `_raw`. `NULL` = no TTL. |

Constraint changes:

- `batch_feeds_load_mode_check` gains `'cdc'`.
- `schedule_cron` becomes nullable; new check `load_mode = 'cdc' OR schedule_cron IS NOT NULL`.
- New check `load_mode <> 'cdc' OR (target_type = 'clickhouse' AND cardinality(primary_key_columns) > 0)`.

Applied the way this repo applies schema changes today: idempotent statements in the `ct_api/app/main.py` lifespan (the pattern already used for `atlas_boards.group_id`), plus a migration file under `ct_api/alembic/versions/` for the record. The list endpoint gains a `load_mode` query filter so the poller can ask for exactly `?enabled=true&load_mode=cdc`.

### 3. One stream, one row per entry

Stream `ct.replica`. Entry field `data` holds JSON, matching every other stream in the system so `scripts/consume_cdc_raw.py` reads it unchanged:

```json
{
  "feed_id": "b3f1...",
  "schema": "CSNX", "table": "SCWT_TASK",
  "op": "I",
  "commitseq": "0000000000d6e8a41f2c",
  "intentseq": "0000000000d6e8a41f30",
  "captured_at": "2026-09-12T14:03:11.412Z",
  "row": { "TASK_ID": 110249212, "STATUS": "C" }
}
```

`op` is `I | U | D`. `commitseq` / `intentseq` are the 10-byte `IBMSNAP_*SEQ` values as hex. `captured_at` is the poller's wall clock.

`row` carries **source** column names and values, not target names. The poller stays dumb; the subscribers apply the feed's column mapping and transforms (the same `_map_row` / `apply_transform` logic `ct_batch` uses). Mapping changes therefore never require re-capture, and the stream is a faithful log that a future target can replay. For `D`, `row` is the before-image when the registration is `IMAGE BOTH`, else the CD row's own column values — the same fallback `service.py` uses for delete envelopes today.

Published with `XADD ... MAXLEN ~ REPLICA_STREAM_MAXLEN` (default 5,000,000) through a Redis pipeline, one round trip per poll batch.

*Why one row per entry, not one batch per entry:* ack granularity. Subscribers regroup rows per table anyway, and a message that fails to parse can be dead-lettered on its own.

### 4. Offsets persist in Redis, written after publish, at commit boundaries only

Hash `ct.cdc.offsets`, field `<CD_SCHEMA>.<CD_TABLE>`, value `<commitseq_hex>:<intentseq_hex>`. Redis already runs with `--appendonly yes`.

Ordering per poll batch: fetch -> publish events -> publish replica rows -> `HSET` offset. A crash anywhere before the `HSET` re-polls the same rows: **at-least-once**, never lost. Both sinks are built to absorb that (decision 6).

Polls are bounded: `... FETCH FIRST {REPLICA_BATCH_ROWS} ROWS ONLY` (default 5,000). Because the whole system relies on `_commitseq` as the version, **a batch never ends mid-commit**: if the fetch returned exactly N rows, trailing rows sharing the last `commitseq` are trimmed and re-read next cycle. If trimming would empty the batch (one commit larger than N — a bulk update), the poller re-queries that single `commitseq` without a limit. The offset is therefore always the last row of a complete commit, which is also what makes v0.9's "replay from a stored commit sequence" true.

Startup: load the stored offset; if none exists for a table, seed from `MAX(COMMITSEQ)` as today (start "now"). This is deliberate — see decision 7 for how a new feed gets its initial contents.

*Rejected:* offsets in `ct_config` Postgres. Stronger durability, but `cdc-service` has no Postgres client or Cloud SQL dependency today and would gain both for one small table; Redis is already a hard dependency and holds the queue the offsets describe. Escape hatch: `OffsetStore` is a two-method protocol; a Postgres implementation is a drop-in.

### 5. Two subscribers, one codebase, per-table batching

New service `ct_replica_writer/`, deployed twice from the same image with `SINK_MODE=raw` and `SINK_MODE=current` and distinct consumer groups (`replica-raw`, `replica-current`). This is the `ct_event_store` `EVENT_SINK=` pattern.

**Per-table buffering.** A `TableBuffer` holds `feed_id -> list[(msg_id, message)]`. The read loop drains `XREADGROUP ... COUNT 2000 BLOCK 500` into the buffers. A table flushes when any of:

- its rows >= `TABLE_BATCH_ROWS` (default 20,000), or
- its oldest pending row is older than `FLUSH_INTERVAL_S` (default 5 s), or
- total buffered rows across tables >= `MAX_BUFFERED_ROWS` (default 200,000) — flush the largest tables first until under the limit.

Under steady load a busy table flushes on size (large inserts); a quiet one flushes on time (bounded latency). The memory guard keeps a burst on one table from growing the process unbounded.

**Ack.** Only after the table's insert succeeds are that batch's message ids `XACK`ed. Acks are therefore out of stream order (table A's batch acks while older table-B rows are still buffered). Redis consumer groups handle this — the pending-entries list is per message — but it has a startup consequence the existing writers get wrong: `XREADGROUP ... >` returns only never-delivered messages, so on restart a stable consumer name's pending entries are never redelivered. The replica writer **drains its PEL first** (`XREADGROUP ... 0`, flush, ack, repeat until empty) and then switches to `>`. A periodic `XAUTOCLAIM` (idle > 5 min) recovers entries from dead consumers if the service is ever scaled to replicas.

**Idempotent inserts.** Every insert carries `insert_deduplication_token = "<group>:<table>:<first_msg_id>:<last_msg_id>"`, and both table engines set `non_replicated_deduplication_window = 1000`. A crash between insert and `XACK` retries the identical batch with the identical token, and ClickHouse drops it. This is what lets `_raw` be a plain MergeTree as requested rather than a ReplacingMergeTree used for ingest dedup. (`_current` is idempotent regardless — same version, same row.)

On insert failure: keep the buffer, log, back off, retry. Poison messages (unparseable JSON, unknown `feed_id`) are moved to `ct.replica._dlq` with a `reason` field and acked, mirroring `ct-router`.

### 6. ClickHouse table shapes

Type mapping and identifier quoting reuse `_to_clickhouse_type` / `_q` from `ct_batch/sinks/clickhouse.py` (copied — each service is its own Docker build context; this is the repo's existing convention, cf. `slug()` in `ct_router` and `ct_writer`). Primary-key columns are forced non-`Nullable` regardless of the source flag so they can be sorting keys.

**`<db>.<t>_raw`** — owned by `ct-replica-raw`, created only when `keep_history = true`:

```sql
CREATE TABLE IF NOT EXISTS `ct_master`.`scwt_task_raw` (
  `tenant_id`    UInt16 DEFAULT 1,
  <mapped columns>,
  `_op`          LowCardinality(String),      -- I | U | D | R (R = seed row)
  `_commitseq`   UInt128,
  `_intentseq`   UInt128,
  `_commit_ts`   DateTime64(3),               -- IBMSNAP_UOW.IBMSNAP_LOGMARKER, UTC
  `_captured_at` DateTime64(3),               -- when the poller read the CD row
  `_ingested_at` DateTime DEFAULT now()
)
ENGINE = MergeTree
PARTITION BY toYYYYMM(_commit_ts)
ORDER BY (tenant_id, <pk cols>, _commitseq, _intentseq)
TTL toDateTime(_commit_ts) + INTERVAL 36 MONTH            -- from retention_months; omitted when NULL
SETTINGS non_replicated_deduplication_window = 1000;

CREATE VIEW IF NOT EXISTS `ct_master`.`vh_scwt_task` AS
SELECT * FROM `ct_master`.`scwt_task_raw` ORDER BY _commitseq, _intentseq;
```

**`<db>.<t>_current`** — owned by `ct-replica-current`, created for every `cdc` feed:

```sql
CREATE TABLE IF NOT EXISTS `ct_master`.`scwt_task_current` (
  `tenant_id`    UInt16 DEFAULT 1,
  <mapped columns>,
  `_commitseq`   UInt128,                     -- version
  `is_deleted`   UInt8 DEFAULT 0,
  `_commit_ts`   DateTime64(3),
  `_captured_at` DateTime64(3)
)
ENGINE = ReplacingMergeTree(_commitseq, is_deleted)
ORDER BY (tenant_id, <pk cols>)
SETTINGS non_replicated_deduplication_window = 1000;

CREATE VIEW IF NOT EXISTS `ct_master`.`v_scwt_task` AS
SELECT * EXCEPT (_commitseq, _commit_ts, _captured_at, is_deleted)
FROM `ct_master`.`scwt_task_current` FINAL
WHERE is_deleted = 0;
```

The 10-byte `IBMSNAP_*SEQ` values become `UInt128` via `int.from_bytes(b, "big")` (80 bits; fits). v0.9 confirmed ClickHouse accepts `UInt128` as an RMT version on 9 September.

A `D` row lands in `_current` as the row image with `is_deleted = 1` and the delete's `commitseq`, so it wins the version contest and `v_<t>` hides it. It also lands in `_raw` as an ordinary row with `_op = 'D'`, so history keeps the when and the what.

`is_deleted` is the engine's **second argument**, not merely a column the view filters on (changed 15 Sep 2026). ClickHouse then drops a key whose winning row is a delete: `FINAL` is right on its own, `OPTIMIZE ... FINAL CLEANUP` can reclaim the tombstones, and anything reading `_current FINAL` without knowing the convention still gets the correct answer. The `WHERE is_deleted = 0` in `v_<t>` stays as a second line of defence.

**Tenancy** (added 15 Sep 2026). `tenant_id UInt16 DEFAULT 1` leads the column list and the sorting key of both tables. Every row today is tenant 1, written from `TENANT_ID` on the replica writers and on `ct-batch`, which stamps the seed rows — the two must agree, or a seed row and the change that supersedes it sort under different keys and never collapse. A constant key prefix costs nothing to store or scan, and adding it later would mean rebuilding the whole estate. A feed whose source table maps its own `tenant_id` column keeps that column: the writer adds no plumbing copy and leaves it out of the key prefix.

**Commit time** (added 15 Sep 2026). `_commit_ts` is `IBMSNAP_UOW.IBMSNAP_LOGMARKER` for the row's `IBMSNAP_COMMITSEQ`, joined in by the poller, and it is what `_raw` partitions and expires by. `_captured_at` stays as the poll time, so `_captured_at - _commit_ts` is end-to-end capture lag. The join is `LEFT OUTER`: Capture prunes `IBMSNAP_UOW` on the same retention as the CD tables (10080 minutes on CLICKS, autoprune on), so a miss is rare, and a missed row falls back to poll time rather than losing the change. `IBMSNAP_LOGMARKER` carries no zone and is written in the source server's local time; CLICKS runs at `CURRENT TIMEZONE = 0`, so it is already UTC — check that before pointing the service at a server in another zone.

**The version tie.** Two changes to the same row inside one transaction share a `commitseq` and differ only in `intentseq`; RMT takes one version column. Two rules make `_commitseq` sufficient: the poller never splits a commit across batches (decision 4), and `ct-replica-current` **collapses rows per primary key within a batch**, keeping the one with the highest `(commitseq, intentseq)`. `_raw` keeps every row; only `_current` collapses.

**Schema drift.** Adding a column to a feed's mapping triggers `ALTER TABLE ... ADD COLUMN IF NOT EXISTS` on the next reconcile, as `ct_writer.ensure_table` does. Removing or retyping a column is not automated.

### 7. Initial contents: start CDC first, then seed

The CD table holds only changes since registration; a new `cdc` feed needs its starting rows. Rather than a new load path, the existing runner is reused through the "Run now" button, relabelled **Seed now** for `cdc` feeds:

- `runner.py` accepts `load_mode='cdc'`; `ClickHouseSink` gains a `cdc` body that streams `SELECT *` from the source through the normal column mapping into `_current` with `_commitseq = 0`, `is_deleted = 0`, and — when `keep_history` — into `_raw` with `_op = 'R'`.
- The sink **requires** the tables to exist and fails with a clear message otherwise ("enable the feed and wait for ct-replica-* to create the tables"). The writers own DDL; the seed does not carry a third copy.
- The scheduler skips `cdc` feeds entirely (`schedule_cron` is `NULL`).

Order matters and is safe in every interleaving because version 0 loses to every real change: enable the feed (the poller starts at `MAX(COMMITSEQ)` = now), then seed. A row changed during the seed is either read post-change (same content, lower version — harmless) or pre-change (superseded by the change row). A row deleted during the seed is either not read, or read and then overridden by the `is_deleted = 1` row. Runs are recorded in `batch_feed_runs` as today.

### 8. Make business `event_id` deterministic

Persisted offsets turn the event path from effectively at-most-once (restart -> skip to now) into at-least-once. Re-polling a batch after a crash would re-emit business events, and `transform_debezium_message` mints a fresh `uuid4()` per event today (`ct_csnx/transformer.py:199`), so downstream `ReplacingMergeTree(event_id)` tables could not collapse them. `event_id` becomes `uuid5(NAMESPACE, f"{mapping.id}:{cd_schema}.{cd_table}:{commitseq_hex}:{intentseq_hex}")`. Same CD row, same mapping, same id — every existing consumer's dedup then works as intended. This is a small change with system-wide consequence and belongs in the same commit as offset persistence.

## Divergences from v0.9 — and why they are improvements, not compromises

| v0.9 said | This design | Why |
|---|---|---|
| 51 streams: one per history table, one shared for reference | One stream `ct.replica` | One consumer group to create, one lag to watch, one MAXLEN to size. The cost is shared backpressure: an `ITEM_MOVEMENT` burst delays a code-table row by seconds. Per-table buffering in the writer recovers most of the isolation that mattered (insert size). If true isolation is needed later, `ct-router`'s pattern splits `ct.replica` into `ct.replica.<table>` without touching the poller. |
| `_current` maintained by a materialized view off `_raw` | Two independent subscribers | Written when v0.9 gave 65 reference tables no `_raw` at all, which an MV cannot express. **Architecture v1.0 withdrew that**: every captured table now has `_raw`, so this reason no longer holds and the MV is a live option again — see item 6 under *Decisions taken here that you should overrule if wrong*. The two subscribers stay for now because they are built, and because they keep `keep_history` working as a per-table switch. Cost: every row is read from Redis twice, and the two tables converge within one flush interval rather than atomically. An MV would make `_raw` the single source of truth and `_current` rebuildable from it. |
| Offsets "must be persisted" | Redis hash, commit-aligned | Concrete mechanism; see decision 4. |

## Guarantees and failure modes

| Failure | Effect | Recovery |
|---|---|---|
| `cdc-service` crash after publish, before `HSET` | Same CD rows re-published | Writers: dedup token drops the retried block; `_current` idempotent on version. Events: deterministic `event_id` collapses downstream. |
| Writer crash after insert, before `XACK` | Batch redelivered from PEL on restart | Identical token -> ClickHouse drops it. |
| ClickHouse down | Writers retry with backoff; `ct.replica` grows toward MAXLEN | Restore ClickHouse. If MAXLEN trims unconsumed entries, the gap shows as consumer lag < stream length; replay from offsets is possible because CD rows are still in DB2 until pruned. |
| Redis loses AOF (offsets gone) | Poller starts at `MAX(COMMITSEQ)`; changes during the outage are missed | Manual: `HSET ct.cdc.offsets <table> <hex>:<hex>` to an earlier known-good point; at-least-once semantics make over-replay safe. |
| Feed enabled but table not in `IBMSNAP_REGISTER` | Table skipped, error in `ct.cdc.status` and logs | Register the table (`docs/db2-cdc-setup.md`); poller picks it up on next reconcile. |
| One commit larger than `REPLICA_BATCH_ROWS` | Handled: single-commit unbounded re-query | None needed. |
| Column added to source but not to feed mapping | Ignored (not in `row` mapping) | Add to mapping; writer `ALTER`s on next reconcile; history for that column starts then. |

Delivery is **at-least-once end to end**; every sink is idempotent; a stored offset is always a complete commit.

## Capacity assumptions (from v0.9, restated for this shape)

- Redis holds `ct.replica` at MAXLEN 5M entries plus `ct.events`. At ~1 KB per wide row that is ~5 GB worst case; size the Redis container or lower MAXLEN once `ITEM_MOVEMENT` volume is measured.
- Each row crosses Redis three times (one `XADD`, two `XREADGROUP`). Fine at thousands/s; revisit at tens of thousands/s.
- `non_replicated_deduplication_window = 1000` retains the last 1,000 insert-block hashes per table. At 20k-row batches that is millions of rows of protection; a retried batch is always within it.
- DB2 CD tables are pruned by the DBA on a schedule longer than any plausible poller outage.

## Operations

**Adding a table** is config only: create a batch feed, `load_mode = cdc`, `target_type = clickhouse`, mark the key columns, choose `keep_history`, save, enable. Within `MAPPING_REFRESH_INTERVAL_S` the poller discovers its CD table; within `REFRESH_INTERVAL_S` both writers create their tables and views. Then **Seed now**.

**Removing** disables the feed: the poller stops polling and keeps the stored offset; the writers stop; tables remain until dropped by hand.

**Compose.** `cdc-service` gains `REPLICA_STREAM`, `REPLICA_BATCH_ROWS`, `REPLICA_STREAM_MAXLEN`, `OFFSETS_KEY`. Two new services `ct-replica-raw` and `ct-replica-current` build from `./ct_replica_writer`, differ only in `SINK_MODE` and `CONSUMER_GROUP`, and take the same hard-coded local ClickHouse block as the other services. The new writer connects **without** `database=` and runs `CREATE DATABASE IF NOT EXISTS` first — the existing `ct_event_store` sink connects with `database=` and dies on a fresh volume before its own `CREATE DATABASE` can run.

**Observability.** `ct.cdc.status` (per CD table: last offset, last poll, rows in last poll, error) and `ct.replica.status.<mode>` (per table: last flush, rows flushed, pending) are Redis hashes; `XINFO GROUPS ct.replica` gives lag. Surfacing these in the Config UI is a follow-up.

## UI (`ct_config`)

- `LoadMode` gains `'cdc'`; the mode picker shows **CDC replication (ASN)** — *"Stream every committed change from the DB2 log via SQL Replication. No schedule."* — allowed target `clickhouse` only.
- When `cdc` is selected: hide schedule and watermark; show `keep_history` toggle (default on) and `retention_months` (default 36, blank = keep forever); require at least one primary-key column.
- Edit page: "Run now" reads **Seed now** for `cdc` feeds. Same endpoint.
- Zod mirrors the API constraints.

## Testing

- `ct_replica_writer/tests/`: `TableBuffer` flush rules (size, age, global cap, largest-first), per-PK collapse, DDL builders (pk non-nullable, TTL present/absent, dedup window), message codec (hex -> `UInt128`), dedup-token stability. Pure functions, pytest, no I/O — the `ct_writer` test style.
- `ct_csnx/tests/` (first tests in this service): commit-boundary trimming including the single-large-commit case; offset encode/decode; deterministic `event_id`.
- `ct_batch/tests/`: `cdc` seed body — version 0, op `R`, refuses when tables missing.
- Integration, manual, against `CLICKS`: v0.9 step 6 — pilot `SCWT_TASK`, success is `v_scwt_task` matching a fresh `SELECT` from DB2 in row count and a sampled checksum, and `vh_scwt_task` showing the seed rows followed by live changes. The `_current`-only path (`keep_history = false`) is no longer used by any feed under Architecture v1.0; keep one unit test over it so the switch does not rot.

## Decisions taken here that you should overrule if wrong

1. Subscribers apply column mapping; the stream carries source columns.
2. Offsets in Redis, not Postgres.
3. Seed rows are written to `_raw` as `_op = 'R'` when history is kept.
4. Default `retention_months` 36 in the UI; `NULL` allowed.
5. ~~`_raw` partitions by `_captured_at` until the UOW join gives real commit time.~~ **Done 15 Sep 2026**: the poller joins `IBMSNAP_UOW`, `_commit_ts` carries the commit time, and `_raw` partitions and expires by it.
6. Two subscribers rather than a materialized view from `_raw` to `_current`. The original reason went away with Architecture v1.0 — every captured table now has `_raw`, so an MV can express the whole estate. Keeping the subscribers is now a choice about rebuildability: an MV makes `_raw` the single source of truth and `_current` a disposable table you can drop and backfill, which the two-subscriber shape does not give you. Revisit before the remaining 112 tables are registered, not after.
7. `tenant_id` is a fixed `UInt16` stamped from config, not a value carried per row from the source. Nothing in CSnx identifies a tenant, so the alternative is a column that is always 1 while pretending otherwise. Revisit when a second tenant's data actually arrives, at which point the writers need a per-feed tenant rather than a per-deployment one.
8. Seed rows get `_commit_ts = _captured_at = the seed time`. A seed row describes no single commit, so the whole seed shares one `_raw` partition and ages out together. The alternative — the source row's own `maint_date`/`maint_time` — is inconsistent across tables and would scatter one seed over years of partitions.

## Alternatives considered

- **ReplacingMergeTree for `_raw` too** (ingest dedup on `(pk, commitseq, intentseq)`), as `ct_writer` does on `event_id`. Rejected: you asked for a plain MergeTree and v0.9 specifies append-only; the dedup token achieves idempotency without changing the engine. If the token approach proves fragile in practice, this is the fallback.
- **Poller applies the feed mapping and publishes target-shaped rows.** Rejected: couples capture to config, forces re-capture on mapping change, and makes the stream unusable for a second target.
- **One writer process with two sinks.** Rejected: one slow sink would stall the other's acks; two groups give independent lag and independent restarts for the price of a second `XREADGROUP`.
- **Batch-per-entry stream messages.** Rejected: per-message ack and DLQ are simpler; the writer regroups anyway.
