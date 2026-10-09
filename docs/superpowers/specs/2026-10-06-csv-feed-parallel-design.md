# CSV Feed Service — Parallel Feeds and Faster Disk — Design

**Status:** Proposed
**Date:** 2026-10-06
**Owner:** Daryl
**Related:**
- `2026-09-29-csv-snapshot-feeds-design.md` — the service this changes (`ct_csv_feed/`)
- `2026-09-12-cdc-replica-feeds-design.md` — the `ct.replica` contract; unchanged

## Problem

`ct-csv-feed` processes the 117 CSV feeds one after another. On 4 October 2026 the
daily run took most of a day. On 5 October it was still on SCWT_ASSIGN_DETAIL the next
morning. Three causes, measured on Daryl's PC with Docker Desktop:

1. **One feed at a time.** The 110 small tables take about a minute in total. The five
   large ones (ASSIGN_DETAIL, SHIPPED_PALLET_DETAIL, ITEM_MOVEMENT, SHIP_LIN, SHIP_CAS)
   take 20 to 60 minutes each, and they queue behind one another.
2. **Every temporary file goes through the Windows bind mount.** Sort chunks, the
   staging file and the merged baseline are all written under `/data/csv/.state`, which
   is `.\data\csv` on the Windows host. Writes there ran at 12 to 100 MB/min. Container-
   local disk is many times faster.
3. **The baseline is rewritten even when nothing was dropped.** In `missing_rows=keep`
   mode the service merges yesterday's baseline with today's staging file every day.
   When today's drop contained every baseline row (the normal case for a full snapshot),
   the merged file is identical to the staging file, so a 5 GB baseline is copied for
   nothing.

## Goal

A daily run of all 117 feeds should finish in about the time the single largest table
takes on its own, and that time should drop because its temporary files no longer go
through the bind mount. No change to what is published, to the baseline format, or to
the `ct.replica` contract.

## Non-goals

- Splitting one table across several workers. One feed is still one unit of work.
- Changing the diff algorithm, the keep/delete semantics, or the commitseq scheme.
- Changing the replica writers. (Their batch size and timeout were already changed on
  4 October: `TABLE_BATCH_ROWS=5000`, `send_receive_timeout=900`.)

## Design

### 1. Worker pool

`CsvFeedService.scan()` becomes a dispatcher over a `concurrent.futures.ProcessPoolExecutor`
with `CSV_WORKERS` workers (new `Config` field, env `CSV_WORKERS`, default `3`).

Processes, not threads: reading, JSON-encoding, sorting and comparing rows is Python CPU
work and the GIL would serialise threads.

Each worker process builds its own Redis client and `Publisher` on first use (module-level
lazy init keyed by pid). `CsvFeed` and `Config` are plain dataclasses and pickle as they
are. The worker entry point is a module-level function
`_run_feed(cfg, feed, mode)` where `mode` is `"process"` or `"adopt"`; it returns the
status dict or raises, and the dispatcher writes the `error` status on exception exactly
as `scan()` does today.

Dispatcher loop, replacing the body of `run()`:

```
every tick (SCAN_INTERVAL_S, as now):
    refresh feeds
    collect finished futures; log result; drop from in_flight
    pending = [f for f in feeds if f not in in_flight and needs_run(f)]
    order pending by source file size, largest first
    while free slots and pending: submit next; add to in_flight
```

Rules:

- A feed is never in flight twice. `in_flight` is keyed by feed id.
- Largest file first. The big tables start immediately and the small ones fill the
  remaining slots, so the run ends when the largest table ends, not after it.
- `run-once [FEED]` and `adopt [FEED]` use the same pool and wait for every future.
- Shutdown (`SIGTERM`): stop submitting; set a `multiprocessing.Event` that the workers'
  `should_continue` reads; wait for in-flight feeds to stop at their next chunk boundary
  (the existing "interrupted, baseline not advanced" path); then exit. No feed loses its
  baseline on shutdown, same as today.

### 2. Temporary files on container-local disk

New `Config` field `work_dir` (env `CSV_WORK_DIR`, default `/work`). Sort chunks (the
`tempfile.TemporaryDirectory`), `<slug>.staging.jsonl` and `<slug>.staging.jsonl.merged`
move from `state_dir` to `work_dir`. Baselines stay in `state_dir`
(`/data/csv/.state`), which must survive restarts and is where `adopt` and the operator
look.

`reader.promote_baseline` must handle `work_dir` and `state_dir` being different file
systems: copy to `<baseline>.tmp` in `state_dir`, fsync, then `os.replace`. Today it is a
plain `os.replace`, which fails across devices.

`docker-compose.yml`: a named volume `ct-csv-work` mounted at `/work` on `ct-csv-feed`.
Not a bind mount. On startup the service removes anything left in `work_dir` from a
previous run (safe: everything there is rebuilt from the CSV).

Disk: with `CSV_WORKERS=3` and the three largest tables in flight at once, peak use in
`/work` is about 3 × (chunks + staging + merged) ≈ 3 × 3 × JSON size of the table.
For ASSIGN_DETAIL (8 GB as JSON) that is 24 GB worst case. Document this in
`data/csv/README.md` and `docs/docker-services.md`.

### 3. Skip the merge when no row went missing

In `process()`, keep mode: after the diff, `stats.deletes` is the number of baseline rows
absent from today's drop. When it is `0`, every baseline row is in today's staging
file, so `merge_baseline` would produce a file identical to staging. Promote staging
directly, as delete mode does. Only merge when `stats.deletes > 0`.

### 4. Status visible while a feed is running

`_write_status(feed, action="running", started_at=..., file=...)` when a worker picks a
feed up. The existing `publish` / `error` / `interrupted` entries overwrite it at the end.
The operator can then see which feeds are in progress from `ct.csv.status` instead of
watching file sizes in `.state`.

Also fix the log line in `process()`: in keep mode it currently prints `deletes=N` for
rows that were kept and not published. Print `missing_kept=N` there, matching the
status entry.

## Memory

Each worker holds `SORT_CHUNK_ROWS` (200,000) rows in memory while sorting a chunk, plus
Python overhead. Three workers on wide tables need roughly 3 to 4 GB. Set
`mem_limit: 6g` on `ct-csv-feed` in compose and note that `CSV_WORKERS × SORT_CHUNK_ROWS`
is the knob if the container is OOM-killed.

## Backpressure

Unchanged. Each worker's publisher calls `_await_capacity()`, which (since 4 October)
measures the consumer groups' unread backlog, not `XLEN`. With several publishers the
high-water mark is shared and still correct: every worker pauses when the writers fall
behind and resumes when they catch up.

## Config summary

| Env | Default | Meaning |
|---|---|---|
| `CSV_WORKERS` | `3` | feeds processed at the same time |
| `CSV_WORK_DIR` | `/work` | container-local dir for chunks, staging, merged |
| `SORT_CHUNK_ROWS` | `200000` | unchanged; per worker |

## Tests (`ct_csv_feed/tests/`)

- Dispatcher: with 2 slots and 5 pending feeds, submits the 2 largest first; never
  submits a feed already in flight; fills a slot as soon as one frees; submits nothing
  after `stop()`.
- `promote_baseline` across devices: baseline lands intact and the temp file is gone
  (simulate with a monkeypatched `os.replace` that raises `OSError(EXDEV)` on the
  first cross-dir call).
- Keep mode with `deletes == 0`: baseline equals staging and `merge_baseline` is not
  called. With `deletes > 0`: merged as before.
- Worker init: each process gets its own Redis client (pid-keyed), tested with a fake.
- Existing tests keep passing; `test_day_two_drop...` is flaky on coarse-mtime file
  systems and may be skipped there (pre-existing).

## Rollout

1. Merge, rebuild: `docker compose up -d --build ct-csv-feed`.
2. First run after the change clears `/work` and processes whatever is pending; no
   re-seed, no re-adopt.
3. Watch `ct.csv.status`: up to `CSV_WORKERS` entries with `action=running` at once.
4. If the host is short of disk or memory, set `CSV_WORKERS=2`.

## Acceptance

- A full daily drop with the five large tables finishes in no more than the time the
  largest single table takes, measured from first `running` to last `publish` entry.
- Nothing is written under `/data/csv/.state` except `*.baseline.jsonl` files.
- `ct.csv.status` shows which feeds are running.
- Row counts in `ct_master.v_<t>` after the run match a serial run on the same files.
