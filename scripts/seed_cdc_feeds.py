"""Seed every enabled cdc replica feed through ct-batch, N at a time.

Usage: python scripts/seed_cdc_feeds.py [concurrency=3] [--include-pilots] [--only=NAME,NAME]

--only seeds just the named feeds. Use it for feeds added later: re-seeding a feed that
is already seeded adds a second copy of every row to its <table>_raw history.

Equivalent to pressing "Seed Now" on each feed's edit page. Seed rows carry version 0,
so re-seeding never overwrites a change captured by CDC. Requires ct-api (:8001) and
ct-batch (:8002) published on localhost. Prints one line per feed as it finishes and
writes seed_results.json to the current directory.
"""
import json
import sys
import time

import requests

API = "http://localhost:8001/api/v1"
BATCH = "http://localhost:8002"
args = [a for a in sys.argv[1:] if not a.startswith("--")]
CONCURRENCY = int(args[0]) if args else 3
# The four original pilot feeds were seeded by hand; skip them unless asked.
SKIP = set() if "--include-pilots" in sys.argv else {"SCWT_ITEM", "SCWT_ITEM_PACK", "SCWT_LOCATION", "scwt_task_replica"}

feeds = requests.get(f"{API}/batch-feeds", params={"enabled": "true", "load_mode": "cdc"}, timeout=30).json()
ONLY = {n.strip() for a in sys.argv[1:] if a.startswith("--only=") for n in a[7:].split(",") if n.strip()}
if ONLY:
    missing = ONLY - {f["name"] for f in feeds}
    if missing:
        sys.exit(f"no enabled cdc feed named: {', '.join(sorted(missing))}")
    todo = [f for f in feeds if f["name"] in ONLY]
else:
    todo = [f for f in feeds if f["name"] not in SKIP]
print(f"seeding {len(todo)} feeds, {CONCURRENCY} at a time", flush=True)


def latest_run(fid, after_iso):
    runs = requests.get(f"{API}/batch-feeds/{fid}/runs", params={"limit": 3}, timeout=30).json()
    for r in runs:
        if r["started_at"] >= after_iso:
            return r
    return None


running: dict[str, tuple[dict, str, float]] = {}
results = []
queue = list(todo)
t0 = time.time()
while queue or running:
    while queue and len(running) < CONCURRENCY:
        f = queue.pop(0)
        started = time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(time.time() - 5))
        r = requests.post(f"{BATCH}/feeds/{f['id']}/run", timeout=30)
        if r.status_code != 202:
            results.append((f["name"], "trigger-failed", 0, r.text[:200]))
            print(f"TRIGGER FAIL {f['name']}: {r.status_code} {r.text[:200]}", flush=True)
            continue
        running[f["id"]] = (f, started, time.time())
    time.sleep(3)
    for fid, (f, started, t_start) in list(running.items()):
        run = latest_run(fid, started)
        if run is None:
            if time.time() - t_start > 120:
                results.append((f["name"], "no-run-record", 0, ""))
                print(f"NO RUN RECORD {f['name']} after 120s", flush=True)
                del running[fid]
            continue
        if run["status"] in ("running", "pending"):
            continue
        del running[fid]
        results.append((f["name"], run["status"], run["rows_written"], run["error_message"] or ""))
        print(f"{run['status']:8} {f['name']:40} rows={run['rows_written']:>8} "
              f"{(run['error_message'] or '')[:160]}", flush=True)

ok = [r for r in results if r[1] == "success"]
bad = [r for r in results if r[1] != "success"]
print(f"\ndone in {time.time() - t0:.0f}s: {len(ok)} succeeded ({sum(r[2] for r in ok)} rows), {len(bad)} failed", flush=True)
for r in bad:
    print("  FAILED", r[0], r[1], r[3][:300], flush=True)
json.dump(results, open("seed_results.json", "w"), indent=1)
