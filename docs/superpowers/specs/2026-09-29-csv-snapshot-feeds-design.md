# CSV Snapshot Feeds — Design

**Status:** Implemented 2026-09-29
**Date:** 2026-09-29
**Owner:** Daryl
**Related:**
- `2026-09-12-cdc-replica-feeds-design.md` — the `ct.replica` contract and the `<t>_raw` / `<t>_current` shape this reuses wholesale
- `2026-05-13-clickhouse-batch-sink-design.md` — the `ClickHouseSink` whose `cdc` seed body does the initial load
- `2026-07-13-named-connections-design.md` — the connection registry a `csv` type joins
- *ClickHouse Database Architecture v1.0* (15 Sep 2026)

## Goal

Land a customer site's daily full-snapshot CSV extracts into the existing `ct_master`
replica tables, through the same `<t>_current` / `<t>_raw` shape the DB2 CDC feeds
produce, so that every downstream consumer — `v_<t>` / `vh_<t>`, `v_task_cycle_times`,
Beacon query cards, the AI catalog, `ct-query` — sees realistic volumes of real
warehouse data without knowing or caring that it did not come from DB2.

The customer rows share primary-key space with the existing `CPY_CD='CLICK'` test data,
so the CSV becomes the **source of truth** for every table it covers, and the DB2 CDC
feed for that table stops.

## Non-goals

- **Business events.** CDC mappings fire off DB2 CD rows. A CSV-driven change produces
  no `ct.events` traffic, so `ct_events.*` and the metrics built on it stay empty for
  customer data. Entity lifecycles that read the replicas (`ct_master.v_task_cycle_times`)
  do light up, because the CSnx tables carry their own milestone columns.
- Retiring the DB2 CDC path. It is untouched; the affected feeds are converted, not deleted.
- Schema inference from CSV. A CSV feed inherits the column list and primary key that
  were already regenerated from the CLICKS catalog.
- Formats beyond delimited text (plain or gzip).
- Backfilling a history of snapshots. One snapshot per table is the starting state;
  history accrues from the daily deltas onward.

## Context — what exists

Two paths reach ClickHouse today.

**CDC replica.** `cdc-service` polls the ASN CD tables, joins `IBMSNAP_UOW` for the
commit time, trims any partial trailing commit, and publishes one JSON envelope per
changed row to the single Redis stream `ct.replica` (`ct_csnx/poll.py:74`). Two consumer
groups land it: `ct-replica-raw` → `<t>_raw` (MergeTree history), `ct-replica-current` →
`<t>_current` (`ReplacingMergeTree(_commitseq, is_deleted)`). The writers own all DDL —
column types, the `tenant_id` key prefix, TTL, drift `ALTER`s, and both views.

**Batch.** `ct_batch` is `SELECT`-based. For a `cdc` feed it performs only the one-shot
**Seed Now** (`ct_batch/sinks/clickhouse.py:417`), inserting current rows straight into
`<t>_current` at `_commitseq = 0` and `<t>_raw` with `_op = 'R'`.

**The enabling fact.** Nothing downstream of `ct.replica` knows the source was DB2.
`ct_replica_writer/loader.py:Feed` reads only target-side fields: `target_schema`,
`target_table`, `primary_key_columns`, `keep_history`, `retention_months`, `columns`.
Anything that can write the envelope inherits column mapping, transforms, type mapping,
table creation, tenant stamping, per-PK collapse, insert dedup, TTL and both views.

**Four constraints found in the existing code that shape this design.**

1. `ct.replica` is published with `MAXLEN ~5,000,000` and trims unconsumed entries. A
   first load of 114 tables at full volume through Redis would exceed that and lose rows
   silently. The initial load must not go through the stream.
2. `_write_cdc_seed` hardcodes `_commitseq = 0`. Correct for a seed, but two seeds at the
   same version leave the ReplacingMergeTree tie-break to merge order, which is not
   deterministic. "Re-run Seed Now each day" is therefore not a valid refresh strategy.
3. `ReplicaFeedLoader._parse` (`ct_csnx/replica_feed_loader.py:26`) keys feeds by
   `(source_config.schema, source_config.table)` and warns-and-drops duplicates. It has
   no notion of a cdc feed that is not a DB2 feed.
4. `ct_replica_writer/message.py:95` maps with `.get()`, so a source column absent from
   the payload becomes NULL silently — unlike `ct_batch/runner.py:_map_row`, which raises.
   A misspelled CSV header would quietly null a column.

## Architecture

```
customer drop folder  (daily, one complete snapshot CSV per table)
        |
        |  first load, once per table                 every subsequent day
        v                                                     v
  ct-batch  "Seed Now"                              ct-csv-feed  (new)
  CSVSource -> ClickHouseSink                       sort by PK; merge-join against
  load_mode=cdc seed body                           the retained previous snapshot
        |                                                     |
        | direct INSERT, Redis not involved                   | I / U / D deltas only
        v                                                     v
 ct_master.<t>_current   _commitseq = 0                    ct.replica
 ct_master.<t>_raw       _op = 'R'                             |
                                             +-----------------+-----------------+
                                             v group: replica-raw                v group: replica-current
                                     ct-replica-raw                      ct-replica-current
                                     ct_master.<t>_raw                   ct_master.<t>_current
                                     + view vh_<t>                       + view v_<t>
```

One feed definition serves both halves. The seed and the deltas write the same tables
through the same column mapping, and the replica writers cannot tell the two apart
beyond the value of `_commitseq`.

## Design decisions

### 1. Repurpose the existing feed rather than add a second one

Each covered table already has exactly one enabled `cdc` feed with the right
`target_schema`, `target_table`, `primary_key_columns` and a column list regenerated
from the CLICKS catalog with exact `DECIMAL(p,s)`. That feed is **edited in place**:
`source_type` `db2` → `csv`, `source_connection_id` repointed at the csv connection, and
`source_config` replaced with the file spec. Everything else stays.

This preserves the rule already stated in `CLAUDE.md` — one cdc feed per source table —
and it means no two enabled feeds can ever target the same `<t>_current`, which is the
failure mode worth designing out. It also makes the poller disengage on its own: once
`source_config` no longer carries a DB2 `schema`/`table`, the table drops out of
`_wanted_tables()` and `CDTableRegistry.reconcile` stops polling it, keeping the stored
offset (`ct_csnx/cd_registry.py:182`).

Reversibility comes from a backup rather than from leaving a disabled duplicate behind:
`scripts/convert_feeds_to_csv.py` writes every original feed row to a JSON file before
mutating, and takes a `restore` subcommand that puts them back. This is the pattern
`scripts/repoint_feeds.py` and `scripts/move_replicas_to_ct_master.py` already use.

*Rejected:* a second feed per table with the DB2 one disabled. Non-destructive and
trivially reversible, but it leaves a loaded gun on the table — re-enabling the DB2 feed
gives two sources writing one table with incomparable versions (see decision 4).

### 2. `ReplicaFeedLoader` filters on `source_type`

Today a cdc feed with no DB2 `schema`/`table` in its `source_config` logs
`"cdc feed %s has no source schema/table; skipping"` on every refresh. At a 30-second
`MAPPING_REFRESH_INTERVAL_S` and ~114 feeds that is a warning storm that would bury real
problems. `_parse` gains a `source_type == "db2"` guard and skips anything else without
comment. `BatchFeedResponse` already carries `source_type`, so this is a two-line change
with no API work. Covered by `ct_csnx/tests/test_replica_feed_loader.py`, the first test
file for that module.

### 3. Initial load through the seed path, never through the stream

Constraint 1 above. `CSVSource` is registered in `ct_batch/sources/__init__.py` and the
existing **Seed Now** button (`POST /feeds/{id}/run`, which the scheduler leaves alone
for cdc feeds — `ct_batch/scheduler.py:86`) drives `ClickHouseSink._write_cdc_seed`
unchanged. Rows land at `_commitseq = 0` in `_current` and `_op = 'R'` in `_raw`, which is
exactly the semantic the seed was built for: a starting state that every later change
outranks. `scripts/seed_cdc_feeds.py` already drives this N feeds at a time and needs no
change.

`CSVSource` implements the four-method `Source` protocol (`ct_batch/sources/base.py`):

- `discover_columns` reads the header row and returns every column as
  `{"name": <header>, "type": "VARCHAR", "nullable": true}`. This exists so the UI's
  introspect button works, **not** as a way to build a feed — a repurposed feed keeps its
  catalog-derived types, and a genuinely new CSV table should have its types set by hand.
- `fetch` streams `csv.DictReader` in `batch_size` chunks, applying the null/encoding
  rules in decision 6.

A header missing a mapped column needs no check on this path: `runner._map_row` already
raises, naming the feed and the column. The delta path is different — see decision 6.

### 4. Synthetic commit sequence in a reserved high band

`_commitseq` is the ReplacingMergeTree version and must be comparable across everything
that ever writes the table. One value per load, because a daily snapshot load *is* one
logical transaction:

```python
CSV_BAND  = 1 << 100
commitseq = CSV_BAND | int(load_time.timestamp() * 1_000_000)   # constant for the load
intentseq = row_ordinal                                          # 0, 1, 2, ... within the load
```

`UInt128` holds this with room to spare (`2**100` is about 1.3e30 against a 3.4e38
ceiling), the value is strictly monotonic across loads, and it is never 0 so it always
outranks a seed row. The band bit makes provenance a one-predicate test —
`_commitseq >= pow(2, 100)` means the row came from a CSV load — independently of
whatever magnitude DB2's `IBMSNAP_COMMITSEQ` log sequence numbers happen to reach.

**The consequence, stated plainly:** on a key written by both sources, the CSV always
wins, permanently. That is the intent here, and it is precisely why decision 1 takes the
DB2 feed out of service rather than leaving it running. Two live sources on one key would
leave DB2's changes visible in `_raw` and invisible in `_current` forever.

One commitseq per load also means the per-PK collapse in
`ct_replica_writer/sinks.py:collapse_latest` has nothing to do within a load — each key
appears at most once in a complete snapshot — so the tie-break rule is never exercised.

### 5. Daily delta by sorted merge-join against the retained previous snapshot

Today's file and yesterday's file are both sorted by primary key (external sort; the
files are on disk already) and walked in lockstep:

| condition | emitted |
|---|---|
| key in today only | `I` |
| key in both, row differs | `U` |
| key in both, row identical | nothing |
| key in yesterday only | `D`, carrying yesterday's row image |

Constant memory regardless of table size, and a snapshot where most rows are unchanged
produces a small delta instead of re-landing the whole estate in `_raw` every night.

Diffing **file against file** rather than file against `<t>_current` is deliberate and is
what makes deletes safe: the baseline contains only customer rows, so the diff can only
ever emit a `D` for a row the CSV itself previously supplied. Reading the baseline back
from ClickHouse would see every other row in the table as "missing from today's file" and
delete it.

The previous snapshot is retained per table under a `.state/` directory beside the drop
folder, kept for `CSV_RETAIN_DAYS` (default 7) so a bad drop can be re-diffed against an
older baseline. It is stored as sorted JSON lines rather than CSV, so `None` survives the
round trip instead of coming back as `""` and undoing the null coercion. The baseline is
keyed on **feed id**, not table name, so renaming a feed cannot orphan it.

A table with no retained baseline is an error, not an implicit "everything is an insert"
— that combination means the seed was skipped, and silently re-inserting the whole table
at delta versions would work but would double `_raw`.

**How a seeded table gets its first baseline.** This gap surfaced during implementation:
the seed runs in `ct-batch`, which knows nothing about the state directory. A separate
command, run once per feed straight after the seed:

```
docker compose exec ct-csv-feed python service.py adopt SCWT_TASK
```

It stages the current file as the baseline and publishes nothing, which is exactly right
— the seed already loaded that very file, so the correct delta is empty. Deliberately a
command rather than something the watch loop does on its own: an automatic adopt would
turn "nobody ever seeded this table" into a silent no-op instead of a loud failure.

### 6. Value conventions at the CSV boundary

The stream path inserts as `JSONEachRow` with `date_time_input_format = best_effort`, so
ClickHouse parses the target column's type out of the JSON value. DB2 decimals already
travel as JSON strings today (`ct_csnx/poll.py:serialize` stringifies anything that is not
`int | float | str | bool`), so CSV string values need no special handling. What does need
handling:

- **Empty cells become `null`, not `""`.** `""` into a `Nullable(Int32)` fails the insert.
  The null token is configurable per feed (`source_config.null_token`, default: the empty
  string) because extracts vary.
- **Headers must match `source_column` exactly**, case included — the DB2 catalog gives
  uppercase. The delta loader validates the header against the feed's column list at open
  and **fails the run** on a mismatch, rather than inheriting `map_row`'s silent `.get()`
  (constraint 4). A column present in the file but not in the feed is ignored with a log.
- **Rows are projected to the feed's column list** as they are read. This is what lets a
  baseline written yesterday be compared against a file read today: an unmapped column
  appearing in the extract cannot make every row look changed.
- **A row whose field count disagrees with the header fails the run**, naming the line. A
  partially-read snapshot is worse than none — tomorrow it reads as a pile of deletes.
- **Encoding and dialect** come from `source_config` (`encoding`, default `utf-8-sig` to
  absorb a BOM; `delimiter`, default `,`). Gzip is detected by extension.
- **Date sentinels** are left alone. ClickHouse saturates out-of-range dates on input
  (`0001-01-01` becomes `1970-01-01`, `9999-12-31` becomes `2149-06-06`), which is what
  the DB2 path already produces and what `ct_master.v_task_cycle_times` already filters on.

### 6b. The file spec is a glob, not a fixed name

Added during implementation, because decision 7 does not work without it. A fixed
`source_config.file` can only name one file, but `business_date_from = 'filename'`
requires the date to be *in* the name — the two are contradictory unless the feed can
match a family of files.

So `file` is either a literal name (the customer overwrites one file every night) or a
glob: `SCWT_TASK_*.csv`. For a glob the newest drop wins, chosen **by name rather than
mtime**, because both `YYYY-MM-DD` and `YYYYMMDD` sort correctly as text and a re-copied
older file must not be able to look like today's. Both the seed path
(`ct_batch/sources/csv_source.py`) and the delta path resolve identically, so Seed Now and
the nightly run always read the same file. Either form is refused if it resolves outside
the connection's root.

### 7. `_commit_ts` is the snapshot's business date

`<t>_raw` partitions by `toYYYYMM(_commit_ts)` and expires by it. Setting `_commit_ts` to
the extract's business date — from `source_config.business_date_from` (`filename` or
`mtime`) — puts each night's delta in the partition of the day it describes, so the TTL
ages history out correctly. `_captured_at` stays as the load time, keeping
`_captured_at - _commit_ts` meaningful as delivery lag, exactly as it is for DB2.

`business_date_from = 'filename'` with a name that carries no date is an error, not a
silent fall back to mtime: getting this wrong scatters a night's delta into the wrong
partition, which only shows up months later when the TTL drops it early.

### 8. Backpressure on publish

A delta that outruns the writers would push `ct.replica` toward `MAXLEN` and trim
unconsumed entries. The publisher pipelines `XADD` in chunks of 5,000 and, every chunk,
compares `XLEN` against a high-water mark (`CSV_STREAM_HIGH_WATER`, default 2,000,000);
above it, it sleeps until the length falls back under the mark. Slower is always
acceptable for a nightly job; losing rows is not. `Config.__post_init__` refuses a
high-water mark at or above `REPLICA_STREAM_MAXLEN`, since that would never engage.

### 9. A `csv` connection type

The Config UI derives `source_type` *from* the selected connection
(`ct_config/src/components/batchFeeds/BatchFeedForm.tsx`), so a csv feed cannot be
created or edited in the UI at all without one. Four small edits, matching the existing
shape:

| File | Change |
|---|---|
| `ct_api/app/connections_spec.py` | `"csv": {"params": ["root"], "secrets": []}` |
| `ct_batch/conn_config.py` | `elif self.conn_type == "csv": self.csv_root = p.get("root", "")` |
| `ct_config/src/lib/connectionSpec.ts` | `csv: [{ name: 'root', label: 'Drop folder (mounted path)' }]` |
| `ct_config/src/types/connection.ts` | add `'csv'` to `ConnType` |

`root` is the mounted directory; a feed's `source_config.file` is resolved relative to it
and cannot escape it. `ct-batch` and `ct-csv-feed` mount the same host directory
(`./data/csv`) at that path.

## The new service

`ct_csv_feed/`, one more compose service in the house style (`config.py` from env,
`service.py` loop, pure functions in their own modules with unit tests, no shared imports
across service boundaries).

| Module | Contents |
|---|---|
| `reader.py` | glob/dialect/encoding/gzip handling, header validation, null coercion, external sort by PK, baseline stage/promote |
| `diff.py` | the merge-join of decision 5 — pure, the core test surface |
| `sequence.py` | the reserved-band commitseq of decision 4 |
| `publisher.py` | envelope construction and the chunked, back-pressured `XADD` of decision 8 |
| `feeds.py` | loads `?enabled=true&load_mode=cdc` from ct-api and keeps the csv-sourced ones |
| `service.py` | the watch loop, plus the `run-once` and `adopt` commands |

Commands: `python service.py` (watch, the container's CMD), `run-once [FEED]` (one pass
now, ignoring mtimes) and `adopt [FEED]`.

**Sorting once, not twice.** Today's file is sorted and written to a staging path, and
that file serves both as the "today" side of the diff and — after a successful publish —
as tomorrow's baseline, by `os.replace`. So a run sorts once, and the atomic rename *is*
the "advance the baseline" step, which is why it can be the last thing that happens.

**Run records.** The plan said runs would be recorded in `batch_feed_runs` through ct-api.
There is no endpoint for that — `ct_batch/runner.py` writes the table directly with
pg8000, and ct-api exposes only `GET /{id}/runs`. Giving this service a Postgres client,
or adding a write endpoint, both cost more than the nicety is worth on a first cut.
Instead it reports into the Redis hash `ct.csv.status`, one field per feed, which is the
pattern every other stream-side service already uses (`ct.cdc.status`,
`ct.replica.status.<mode>`). Surfacing CSV loads in the UI's run-history panel is a
follow-up, and would want `POST /batch-feeds/{id}/runs` for the seed path too.

## Guarantees and failure modes

| Failure | Effect | Recovery |
|---|---|---|
| Publisher crashes mid-file | Part of the delta is on the stream; the baseline is not yet advanced | Re-run. `_current` is idempotent on version (same commitseq, same row); `_raw` may gain duplicate rows. **Delta publishing is at-least-once into `_raw`, exactly-once into `_current`.** |
| SIGTERM mid-publish | Same, reported as `interrupted` in `ct.csv.status` | Restart; the next scan re-diffs the same drop. |
| Malformed row (wrong field count) | Whole file fails at read, naming the line | Fix the extract and re-drop. A partial load is worse than none: it would look like deletes tomorrow. |
| Header drift (column added at source) | Unmapped column ignored with a log; the projection keeps the diff honest | Add it to the feed mapping when wanted; the writers `ALTER` on the next reconcile, and history for it starts then. |
| Header drift (mapped column removed) | Run fails with the missing column named | Fix the extract, or drop the column from the mapping. |
| Missing baseline | Run fails, telling you to seed then `adopt` | Seed the table first. |
| Duplicate key in a snapshot | Run fails | `primary_key_columns` does not identify a row in this extract; landing it would write one arbitrary row per key and look correct. |
| Null in a primary key column | Run fails, naming the column | PK columns are the sorting key and non-Nullable by construction. |
| ClickHouse down | Writers retry, `ct.replica` grows | Backpressure (decision 8) stalls the publisher rather than trimming the stream. |
| Two drops of the same day | Second is a no-op delta against the first | Idempotent by construction — identical files diff to nothing. |
| An older dated file lands late | Ignored; the glob picks the newest by name | None needed. |
| DB2 feed re-enabled by hand | Two sources, one table; DB2 changes become invisible in `_current` | Disable it again. The band bit makes it easy to see: `SELECT count() FROM <t>_current WHERE _commitseq > 0 AND _commitseq < pow(2,100)`. |

## Capacity

- Volume is stated to be comparable to the current tables. The **seed** bypasses Redis
  entirely, so its only ceiling is ClickHouse insert throughput.
- The **delta** is what crosses Redis, and its size is the day-over-day churn, not the
  table size. This is the number to measure on the first two drops: if a high-churn table
  turns out to rewrite most of its rows nightly, its `_raw` grows by roughly a table-copy
  per day and `retention_months` on that feed needs revisiting.
- Each delta row crosses Redis three times (one `XADD`, two `XREADGROUP`), as for DB2.
- The external sort spills runs of `SORT_CHUNK_ROWS` (default 200,000) and needs disk
  roughly equal to the largest single snapshot. A table that fits in one run never
  touches disk.

## Operations

**Converting a table**

```bash
python scripts/convert_feeds_to_csv.py list
python scripts/convert_feeds_to_csv.py convert --connection csv-customer SCWT_TASK   # dry run
python scripts/convert_feeds_to_csv.py convert --connection csv-customer SCWT_TASK --yes
```

The script backs up the feed row, flips `source_type` / `source_config` /
`source_connection_id`, and leaves the feed enabled. Within `MAPPING_REFRESH_INTERVAL_S`
the poller drops the DB2 table; the replica writers carry on unchanged because nothing
target-side moved. Then, per feed:

1. drop the first snapshot into the csv connection's root (`./data/csv`)
2. **Seed Now** on the feed's edit page
3. `docker compose exec ct-csv-feed python service.py adopt SCWT_TASK`

**Daily:** drop files; the service scans every `SCAN_INTERVAL_S`, diffs, publishes,
advances baselines. `ct.csv.status` carries per-feed counts and the last error.

**Rolling back one table:** `convert_feeds_to_csv.py restore --from <backup>.json --yes`.
Restoring the DB2 source resumes polling from the stored offset, but those changes carry
DB2-magnitude commitseqs, which now lose to every CSV row already written to
`<t>_current`. A clean rollback therefore means rebuilding the table
(`scripts/rebuild_replica_tables.py`), not just restoring the feed. The script says so.

## UI

- `csv` added to the connection type list and to the feed form's source types (decision 9).
- The cdc load-mode hint used to read *"Stream every committed change from the DB2 log via
  SQL Replication. No schedule."* It now reads *"Replicate a table into ClickHouse as
  current state plus history. Fed by the DB2 log (SQL Replication) or by daily CSV
  snapshots, depending on the source. No schedule."*
- When `source_type` is `csv`, the source panel shows the file spec (`file`, `delimiter`,
  `encoding`, `null_token`, `business_date_from`) in place of schema/table/where, and the
  introspect button posts the file spec instead.
- Zod mirrors the API constraints: schema/table are required only for db2 sources, `file`
  only for csv, and a csv source is rejected outside `load_mode = cdc`.

## Testing

Pure functions, pytest, no I/O — the `ct_writer` / `ct_replica_writer` test style.

- `diff.py`: insert/update/delete/unchanged across every interleaving; equal-key runs;
  empty today (everything deletes); empty baseline; multi-column keys; key ordering that
  differs from column ordering; unsorted input, duplicate keys and null keys all rejected.
- `sequence.py`: band bit set, monotonic across loads, never 0, fits `UInt128`, clears the
  whole 10-byte DB2 range, and orders above a real `IBMSNAP_COMMITSEQ`.
- `reader.py`: header validation failure names the column; null token; BOM; gzip; quoted
  fields containing the delimiter and newlines; wrong field count; external-sort merge;
  nulls surviving the spill; glob resolution; path-escape refusal.
- `publisher.py`: the envelope is asserted against **`ct_replica_writer/message.py:decode`
  itself**, not a restatement of the field list — the point is that what this service
  writes is something the deployed writers accept.
- `service.py`: the full per-feed flow against a fake Redis, including that the baseline
  is *not* advanced when a publish is interrupted or a read fails.
- `ct_batch/tests/test_csv_source.py`: `CSVSource.fetch` batching, `discover_columns`,
  dialect handling, malformed rows, path-escape refusal.
- `ct_csnx/tests/test_replica_feed_loader.py`: the poller ignores non-db2 cdc feeds.

As built: 108 tests in `ct_csv_feed/tests/`, 18 in `ct_batch/tests/test_csv_source.py`,
9 in `ct_csnx/tests/test_replica_feed_loader.py`. (`ct_batch`'s six pre-existing
collection errors from the missing local `snowflake` module, and `ct_csnx`'s 11
pre-existing `test_transformer.py` failures, are unrelated and unchanged.)

Integration, manual: seed one mid-sized table from a CSV, confirm `v_<t>` row count
matches the file; drop a hand-edited second-day file with one insert, one update and one
delete; confirm `v_<t>` reflects all three and `vh_<t>` shows `R` followed by the three
change rows with the band-bit commitseq.

## Decisions taken here that you should overrule if wrong

1. Repurposing the existing feed in place rather than adding a disabled duplicate.
2. `2**100` as the CSV band. Arbitrary but unambiguous; any value comfortably above DB2's
   LSN range and comfortably below `UInt128` works.
3. One commitseq per load with the row ordinal in `intentseq`, rather than a distinct
   commitseq per row.
4. Delta publishing is at-least-once into `_raw`. Making it exactly-once means stable
   chunk boundaries across retries, which means persisting a per-file publish offset —
   worth doing if duplicate history rows turn out to matter.
5. A missing baseline is an error, and adoption is an explicit command.
6. `discover_columns` reports every CSV column as `VARCHAR`. Type sniffing would be worse
   than useless here: it would look authoritative and be wrong about `DECIMAL(p,s)`.
7. The new code lives in its own service rather than as a fifth load mode inside
   `ct_batch`. `ct_batch` is `SELECT`-and-schedule shaped; a folder watcher that publishes
   to Redis is a different animal, and keeping it separate leaves the batch runner alone.
8. Status goes to Redis rather than `batch_feed_runs` (see *Run records* above).
9. A new drop is detected by mtime against the baseline. A file re-copied with a preserved
   older timestamp would not trigger; `run-once` forces it. A content hash would be exact
   but means reading the whole file to decide whether to read the whole file.

## Alternatives considered

- **Diff against `<t>_current` instead of the previous file.** Self-healing after any loss
  of local state, and no baseline to retain. Rejected: it cannot distinguish "row the CSV
  stopped supplying" from "row that was never the CSV's", so it deletes anything else in
  the table — including the seed rows if a run ever races the seed.
- **Everything through the seed path, daily.** One component instead of two. Rejected on
  constraint 2: repeated seeds at version 0 have no defined winner, and `_raw` would gain
  a full table copy per day with no way to tell which rows actually changed.
- **Everything through the stream, including the first load.** One component instead of
  two. Rejected on constraint 1: the first load would exceed `MAXLEN` and trim silently.
- **A fifth `load_mode` (`snapshot_diff`).** Would put the diff in the UI's mental model
  alongside the others. Rejected for now: the feed is genuinely a cdc feed — same tables,
  same views, same writers — and adding a mode would fork every `load_mode == 'cdc'` check
  across four services and the UI for no behavioural gain.
- **`snapshot_append` into a separate dated table.** Roughly 70 lines total and no new
  service. Rejected: it lands beside the replica estate rather than in it, so `v_<t>`,
  `vh_<t>`, `v_task_cycle_times`, the query cards and the AI catalog would all miss it —
  which is the entire point of the exercise.
