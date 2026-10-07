# CSV Feed Service — Parallel Feeds and Faster Disk — Implementation Plan

> Steps use checkbox (`- [ ]`) syntax. Tasks 1-9 were built on 2026-10-07 (see the implementation record at the end); Task 10, the rollout, is open.

**Goal:** Process the CSV feeds in a pool of worker processes, largest file first. Keep sort chunks, staging and merged files on container-local disk. Skip the baseline merge when no row went missing. Show running feeds in `ct.csv.status`.

**Spec:** `docs/superpowers/specs/2026-10-06-csv-feed-parallel-design.md`

**Constraints from the request:** no change to the replica writers (`ct_replica_writer/`) or to the `ct.replica` message format (`publisher.build_message`). Every test the spec lists gets written, and the existing `ct_csv_feed` tests keep passing.

---

## Where things stand (checked 2026-10-06)

| Item | State |
|---|---|
| Existing tests | **113 pass** (`pytest tests`, Python 3.14 in a scratch venv with `ct_csv_feed/requirements.txt`). `test_day_two_drop…` passed this time. |
| Container Python | 3.12 (`python:3.12-slim`). Tests also need to run there (Task 9). |
| `data/csv/.state` | 46 GB on the Windows disk. 117 baselines, 39 of them empty (0 bytes). **Leftovers from interrupted runs:** 7 `*.staging.jsonl`, 1 `*.merged`, 5 `tmp*` sort directories. |
| Largest baselines | 8.3 GB, 7.8 GB, 5.9 GB, 5.6 GB, 3.1 GB |
| Docker | `docker info` and `docker system df` did not answer during the check; Docker Desktop needs to be healthy before Task 9 and the rollout. |

---

## Review of the spec — points the plan adds or settles

| # | Spec text | Gap | Plan |
|---|---|---|---|
| P1 | Workers read a `multiprocessing.Event` for `should_continue`. | An Event cannot be passed as a task argument to `ProcessPoolExecutor`; it must reach the workers when they start. | Create the Event from the pool's context and pass it through `initializer=_init_worker, initargs=(stop_event, cfg)`. |
| P2 | Process pool, start method unstated. | The container's Python 3.12 forks by default; Python 3.14 (used locally) uses forkserver on Linux; Windows spawns. Forking a parent that already holds a Redis connection is unsafe, and behaviour would differ by machine. | Use `multiprocessing.get_context("spawn")` explicitly. Workers import `service.py` fresh; per-process state is built in the initializer. |
| P3 | SIGTERM handling. | Child processes must not run the parent's `stop` handler, or Ctrl-C in a terminal hits every process. | Workers ignore SIGINT and SIGTERM in `_init_worker`; only the parent handles them and sets the Event. |
| P4 | "Each worker builds its own Redis client and `Publisher`." | `process()` and `adopt()` are methods of `CsvFeedService`, which also writes status. | Each worker builds one `CsvFeedService` per process (pid-keyed), with its own Redis client, and `running` read from the Event. The loader is not needed in workers. |
| P5 | Startup "removes anything left in `work_dir`". | A misconfigured `CSV_WORK_DIR` (for example `/data/csv/.state`) would delete every baseline. | Refuse to start if `work_dir` is, contains, or is inside `state_dir` or `csv_root`. Delete only inside a valid `work_dir`. |
| P6 | Nothing under `.state` except baselines (acceptance). | Today's leftovers (7 staging, 1 merged, 5 tmp directories) would stay forever, because only `work_dir` is cleaned. | At startup also remove `*.staging.jsonl`, `*.staging.jsonl.merged`, `*.baseline.jsonl.tmp` and `tmp*` directories from `state_dir`. These names only; never `*.baseline.jsonl`. |
| P7 | Cross-device promote: copy to `<baseline>.tmp`, fsync, `os.replace`. | The copy must give the new baseline a fresh mtime. `_needs_run` compares the source mtime with the baseline's, and a copy that kept an older mtime would reprocess the same drop forever. | `shutil.copyfile` (not `copy2`), fsync, `os.replace`, then remove the staging file. Remove `.tmp` if the copy fails. Try `os.replace` first and fall back only on `EXDEV`, so same-device setups (tests, overrides) stay atomic renames. |
| P8 | Acceptance: only `*.baseline.jsonl` under `.state`. | The cross-device promote writes `<baseline>.tmp` there for the length of the copy. | Read the criterion as "after the run": the `.tmp` exists only during a promote. |
| P9 | `adopt [FEED]` uses the pool. | Today `adopt` stops at the first failure and returns 1. | Run every matching feed; log each failure; return 1 if any failed. A small behaviour change, noted in the commit. |
| P10 | Keep mode: skip the merge when `stats.deletes == 0`. | Holds only if the diff generator was fully consumed. | It is: the publish loop drains `changes` on every non-interrupted path, and the keep-mode filter still passes deletes through the counting generator. The interrupted path returns before the merge. No extra work, but a test pins it. |
| P11 | Test fixtures. | `Config()` will default `work_dir` to `/work`, which does not exist on Windows or in pytest. | The `env` and `glob_env` fixtures set `CSV_WORK_DIR` to a `tmp_path` directory. Fixtures only; no existing assertion changes. |
| P12 | Disk: 3 × 3 × JSON size, 24 GB worst case. | The named volume lives in Docker Desktop's virtual disk, not on C:. | Check Docker Desktop's disk limit (Settings → Resources) is at least 64 GB before rollout; document it. |
| P13 | `mem_limit: 6g`. | Docker Desktop's VM needs at least that much memory. | Check Settings → Resources → Memory ≥ 8 GB before rollout; document it. |

---

## File map

| File | Change |
|---|---|
| `ct_csv_feed/config.py` | `workers` (`CSV_WORKERS`, default 3, at least 1) and `work_dir` (`CSV_WORK_DIR`, default `/work`); validation for P5. |
| `ct_csv_feed/reader.py` | `promote_baseline` falls back to copy, fsync and replace on `EXDEV` (P7). |
| `ct_csv_feed/service.py` | Paths for staging, merged and sort chunks move to `work_dir`. Keep-mode merge is skipped when `deletes == 0`. `running` status entry. `missing_kept` log line. Worker entry point `_run_feed` and `_init_worker`. `Dispatcher`. `run`, `run-once` and `adopt` go through it. Startup cleanup (P5, P6). |
| `ct_csv_feed/tests/test_dispatcher.py` | **new**: dispatcher tests |
| `ct_csv_feed/tests/test_worker.py` | **new**: per-process init tests |
| `ct_csv_feed/tests/test_reader.py` | added: cross-device promote tests |
| `ct_csv_feed/tests/test_service.py` | fixtures set `CSV_WORK_DIR` (P11); added: keep-mode merge-skip, running status, work-dir placement, cleanup tests |
| `docker-compose.yml` | `ct-csv-feed`: `CSV_WORKERS`, `CSV_WORK_DIR`, `ct-csv-work:/work` named volume, `mem_limit: 6g`; `ct-csv-work` under `volumes:` |
| `data/csv/README.md`, `docs/docker-services.md` | `/work`, disk and memory sizing, `CSV_WORKERS` knob, `.state` holds baselines only |

**Untouched:** `ct_replica_writer/`, `publisher.py` (envelope and backpressure), `diff.py`, `sequence.py`, `feeds.py`.

---

## Tasks

### Task 1: configuration

- [x] `Config.workers: int` from `CSV_WORKERS`, default `3`; `ValueError` below 1.
- [x] `Config.work_dir: str` from `CSV_WORK_DIR`, default `/work`.
- [x] `__post_init__`: refuse `work_dir` equal to, inside, or containing `state_dir` or `csv_root`, compared as resolved absolute paths (P5).
- [x] Tests (`test_service.py` or a small `test_config.py`): defaults; `CSV_WORKERS=0` refused; `CSV_WORK_DIR=<state_dir>`, `<state_dir>/x` and a parent of `state_dir` each refused.

### Task 2: cross-device promote (`reader.py`)

- [x] `promote_baseline(staging, baseline)`: try `os.replace`; on `OSError` with `errno.EXDEV`, copy to `baseline + ".tmp"` with `shutil.copyfile`, open and fsync it, `os.replace(tmp, baseline)`, then remove `staging`. On any failure during the fallback, remove the `.tmp` and re-raise. Other `OSError`s propagate unchanged.
- [x] Tests (`test_reader.py`), with a monkeypatched `os.replace` that raises `OSError(errno.EXDEV, …)` on the first call from a different directory:
  - the baseline lands intact (same lines as staging) and `<baseline>.tmp` is gone;
  - the staging file is removed;
  - the new baseline's mtime is not older than the staging file's (P7);
  - a failing copy leaves the old baseline untouched and no `.tmp` behind;
  - a non-EXDEV `OSError` is raised as before;
  - the two existing promote tests still pass (same-device path).

### Task 3: temporary files to `work_dir` (`service.py`)

- [x] `_staging_path` → `work_dir/<slug>.staging.jsonl`; the merged file stays `staging + ".merged"`, so it lands in `work_dir` too.
- [x] Both `tempfile.TemporaryDirectory(dir=…)` calls (in `adopt` and `process`) use `work_dir`.
- [x] `_baseline_path` unchanged (`state_dir`).
- [x] `startup_cleanup()`: create `work_dir`; empty it; remove the leftover patterns from `state_dir` (P6). Called once from `main()` before any feed runs, never from workers.
- [x] Tests (`test_service.py`):
  - after `process`, `state_dir` contains only `*.baseline.jsonl`;
  - a staging file appears in `work_dir` during the run (spy on `stage_snapshot`);
  - `startup_cleanup` removes leftover staging, merged, `.tmp` and `tmp*` directories from `state_dir` and leaves baselines, and empties `work_dir`.

### Task 4: skip the merge when nothing went missing

- [x] In `process()`, keep mode: if `stats.deletes == 0`, `promote_baseline(staging, baseline)`; else merge as today.
- [x] The log line prints `missing_kept=N` in keep mode, instead of the `DiffStats` default `deletes=N`. The status entry is unchanged.
- [x] Tests (`test_service.py`), patching `service.merge_baseline` with a spy:
  - keep mode, today contains every baseline row (inserts and updates only): the spy is not called, and the baseline equals the staging content;
  - keep mode, a row missing from today: the spy is called once, and the baseline is the union (the existing `test_keep_mode_baseline_is_everything_seen` still passes);
  - delete mode: the spy is never called.

### Task 5: running status

- [x] `_write_status(feed, action="running", started_at=<iso>, file=<basename>)` at the start of `process()` and `adopt()`, after the source file resolves.
- [x] Test: with a publisher stub that records `r.hashes` at its first call, the feed's status is `running` mid-run and `publish` after.

### Task 6: worker entry point and per-process state

- [x] Module-level `_WORKER: dict[int, CsvFeedService]` and `_STOP: Event | None`.
- [x] `_init_worker(stop_event, cfg)`: ignore SIGINT and SIGTERM (P3); store the Event.
- [x] `_worker_service(cfg) -> CsvFeedService`: build once per `os.getpid()` with `redis.from_url(cfg.redis_url, decode_responses=True)` and no loader; its `running` is a property reading `not _STOP.is_set()` when `_STOP` is set.
- [x] `_run_feed(cfg, feed, mode) -> dict`: `mode` is `"process"` or `"adopt"`; returns the method's dict and lets exceptions propagate (the dispatcher records them).
- [x] `CsvFeedService.running` becomes a property backed by a callable, so the parent (flag) and workers (Event) share one code path.
- [x] Tests (`test_worker.py`), with `redis.from_url` monkeypatched to a factory that returns a new fake per call:
  - two calls under the same pid return the same service and client; the factory is called once;
  - a different `os.getpid()` (monkeypatched) gets a new service and a new client;
  - `running` turns false when the Event is set;
  - `_run_feed(cfg, feed, "adopt")` and `"process"` delegate and return the dicts; an unknown mode raises `ValueError`;
  - `CsvFeed` and `Config` survive `pickle.dumps` and `pickle.loads` (spawn needs it);
  - one real `spawn` pool of 2 runs a trivial module-level function and returns two different pids, proving the module is importable in a fresh process. Mark it `slow`.

### Task 7: dispatcher

- [x] `Dispatcher(executor_factory, workers, size_of, submit_fn)`, separated from `CsvFeedService`, so tests can drive it with a fake executor and fake futures:
  - `tick(feeds, needs_run)`: collect done futures (log result; on exception, write `error` status exactly as `scan()` does now); build pending = not in flight and `needs_run`; sort by `size_of(feed)` descending (missing file = size 0, last); submit while slots are free and not stopping. Returns the feeds submitted.
  - `stop()`: no more submissions; set the Event.
  - `drain()`: wait for every in-flight future, recording results.
- [x] `size_of(feed)`: `os.path.getsize(resolve_snapshot(...))`, 0 on `CSVReadError` or `OSError`.
- [x] `CsvFeedService.run()` becomes: startup cleanup is done in `main`; create the spawn pool with the initializer; loop `refresh_feeds()`, `dispatcher.tick(…)`, sleep in 1 s slices; on stop, `dispatcher.stop()` then `drain()`, then shut the pool down.
- [x] `run-once [FEED]`: submit every matching feed (force, ignoring mtimes) through the same dispatcher, then `drain()`. `adopt [FEED]`: same with `mode="adopt"`; exit 1 if any failed (P9).
- [x] Keep one code path. `scan()` becomes a thin wrapper that runs the dispatcher with an in-process synchronous executor. The existing `test_scan_*` tests then exercise the same logic as production, and `CSV_WORKERS=1` is just a pool of one.
- [x] Tests (`test_dispatcher.py`) with a `FakeExecutor` whose `submit` returns controllable futures:
  - 2 slots, 5 pending with sizes 10, 50, 30, 40, 20: submits the 50 and 40 feeds first;
  - a feed already in flight is never submitted again, even though `needs_run` is still true for it;
  - completing one future frees a slot: the next tick submits the next largest (30);
  - after `stop()`, `tick` submits nothing, and the stop Event is set;
  - a future that raised writes an `error` status for that feed and frees its slot;
  - a feed whose file is missing (size 0) is submitted last, and its `needs_run` false means it is not submitted at all;
  - `drain()` waits for every in-flight future and records each result;
  - `run-once` with a feed name submits only that feed.

### Task 8: compose and docs

- [x] `docker-compose.yml`, `ct-csv-feed`: `CSV_WORKERS: "3"`, `CSV_WORK_DIR: /work`, volume `ct-csv-work:/work` beside the existing bind mount, `mem_limit: 6g`; add `ct-csv-work:` under the top-level `volumes:`. Comment the disk (about 3 × 3 × JSON size of the largest tables in flight) and memory knobs.
- [x] `data/csv/README.md`: `.state/` holds only `*.baseline.jsonl`; staging and sort files are in the container's `/work`; disk sizing; `CSV_WORKERS=2` if short of disk or memory.
- [x] `docs/docker-services.md`: the `ct-csv-feed` entry gains the worker pool, `/work`, disk and memory notes, and the Docker Desktop resource checks (P12, P13).
- [x] `docker compose config -q` passes.

### Task 9: run the tests

- [x] Locally: `pytest -q ct_csv_feed/tests` (scratch venv from `requirements.txt`). Expected: the 113 existing tests and the new ones pass, with the `slow` spawn test included.
- [x] Container Python, matching production:
  ```
  docker run --rm -v "${PWD}/ct_csv_feed:/app" -w /app python:3.12-slim \
    sh -c "pip install -q -r requirements.txt && python -m pytest -q tests"
  ```
- [x] `test_publisher.py` (envelope tests) passes unchanged, which is the check that the `ct.replica` format did not move.
- [x] `git diff --stat` shows nothing under `ct_replica_writer/` and no change to `build_message`.

### Task 10: rollout (after review, not part of the code change)

- [ ] Pre-flight: Docker Desktop healthy; Resources: memory ≥ 8 GB, disk ≥ 64 GB.
- [ ] `docker compose up -d --build ct-csv-feed`.
- [ ] Logs show the startup cleanup: the leftovers in `.state` removed, `/work` emptied.
- [ ] `ct.csv.status`: up to 3 `running` entries at once, largest tables first.
- [ ] Acceptance from the spec: the run ends within the largest table's time; after the run `.state` holds only `*.baseline.jsonl`; row counts in `ct_master.v_<t>` match a serial run on the same files. The serial comparison is `CSV_WORKERS=1` on a copy of the drop.

---

## Order and checkpoints

Tasks 1 → 2 → 3 → 4 → 5 are independent of the pool and can be reviewed alone: they already fix the bind-mount traffic and the needless merge. Run the full suite after each. Tasks 6 → 7 add the pool. Task 8 is configuration and documentation. Task 9 is the final check in both Pythons. One commit per task, on a branch off `main` (`feat/csv-feed-parallel`).

## Risks

- **Spawn start-up cost.** Each worker imports the modules once (well under a second); negligible against minutes per large table.
- **Disk in Docker Desktop's VM.** Three of the largest tables in flight can need up to 24 GB in `/work`, as JSON chunks, staging and merged files. Mitigation: largest-first ordering puts the three biggest together at the start, so the check in Task 10 is the real test. `CSV_WORKERS=2` is the fallback.
- **Behaviour change for `adopt`.** It now attempts every feed rather than stopping at the first failure (P9).
- **Empty baselines.** 39 of the 117 baselines are 0 bytes. That is likely tables with header-only CSVs, but worth confirming separately; this change does not touch it.

---

## Implementation record (2026-10-07)

Built on branch `feat/csv-feed-parallel`, one commit per task group.

| Task | Commit | Notes |
|---|---|---|
| 1 Config | `de80866` | Also fixed `test_day_two_drop_is_picked_up_and_diffed_against_day_one`: it failed about half the time on Windows because the drop and the adopted baseline could share a clock tick. The test now stamps the drop a second later; the service is unchanged. |
| 2 Cross-device promote | `dc51737` | |
| 3-5 Work dir, merge skip, running status | `4a8c670` | Startup cleanup runs only for `watch`, not for `run-once` or `adopt`: one started with `docker compose exec` beside the running service must not delete its files. |
| 6-7 Workers and dispatcher | `21ce80c` | **Added: a failed feed waits one scan interval before it is retried.** A failed feed keeps its old baseline, so it still needs a run, and slots now refill as soon as a feed finishes: without the back-off, a feed that fails at once (not seeded, a bad file) would be resubmitted every second. The watch loop re-checks the drop folder each scan interval or when a worker finishes, not every second. `run-once` now exits 1 when any feed failed (it always returned 0). |
| 8 Compose and docs | `7f2f807` | `docs/docker-services.md` had no `ct-csv-feed` section; one was added. |
| 9 Tests | — | **155 pass** locally (Python 3.14) and in `python:3.12-slim` with `ct_replica_writer` mounted, so the four envelope tests ran against the real decoder (without it they skip). No change under `ct_replica_writer/` or to `publisher.py`, `diff.py`, `sequence.py`, `feeds.py`. The image builds and imports. |

New tests: `test_config.py` (6), `test_dispatcher.py` (11), `test_worker.py` (6, including a real spawn pool of two), and in `test_reader.py` (5) and `test_service.py` (13).

Docker Desktop on the dev PC: 12.4 GB memory, 16 CPUs (enough for `mem_limit: 6g`). Its disk limit was not checked; see Task 10.

**Open: Task 10, the rollout.** It restarts `ct-csv-feed`, which interrupts any feed in flight; by design that feed's baseline does not advance, so it is redone on the next run.
