# Customer CSV drop folder

Daily complete snapshots, one file per table, mounted into `ct-batch` and `ct-csv-feed`
at `/data/csv`. See `docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md`.

```
data/csv/
  SCWT_TASK_2026-09-29.csv      <- the drop; the feed's `file` is a glob, newest wins
  SCWT_ITEM_2026-09-29.csv
  .state/
    <feed-id>.baseline.jsonl    <- yesterday's snapshot, sorted; the diff's other side
```

`.state/` must survive container restarts. Losing a baseline does not lose data, but the
next run cannot tell a change from a delete and refuses to guess -- re-seed and re-adopt
that feed.

Only baselines live in `.state/`. Everything temporary -- sort chunks, today's staging
file, and the merged baseline in keep mode -- is written to `/work` inside the
`ct-csv-feed` container (the `ct-csv-work` Docker volume), because writing through this
Windows folder ran at 12-100 MB/min. A staged file is copied here only once its changes
are published, as `<feed-id>.baseline.jsonl.tmp` and then renamed. The service empties
`/work` and removes any staging, merged, `.tmp` or `tmp*` leftovers from `.state/` when it
starts; it never touches a `*.baseline.jsonl`.

`ct-csv-feed` processes up to `CSV_WORKERS` feeds at once (default 3), largest drop first.
Disk: about `CSV_WORKERS` x 3 x the JSON size of the largest tables in flight, in `/work`,
which is 24 GB worst case for three of the biggest tables; it lives on Docker Desktop's
virtual disk, so give that at least 64 GB (Settings > Resources). Memory: about 1-1.5 GB per
worker; the container is capped at 6 GB. If either runs short, set `CSV_WORKERS=2`.
`ct.csv.status` shows an `action=running` entry for every feed in progress.

Nothing here is source. `.gitignore` keeps all of it out of the repo.
