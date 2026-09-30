# Customer CSV drop folder

Daily complete snapshots, one file per table, mounted into `ct-batch` and `ct-csv-feed`
at `/data/csv`. See `docs/superpowers/specs/2026-09-29-csv-snapshot-feeds-design.md`.

```
data/csv/
  SCWT_TASK_2026-09-29.csv      <- the drop; the feed's `file` is a glob, newest wins
  SCWT_ITEM_2026-09-29.csv
  .state/
    <feed-id>.baseline.jsonl    <- yesterday's snapshot, sorted; the diff's other side
    <feed-id>.staging.jsonl     <- today's, promoted to baseline once publishing succeeds
```

`.state/` must survive container restarts. Losing a baseline does not lose data, but the
next run cannot tell a change from a delete and refuses to guess -- re-seed and re-adopt
that feed.

Nothing here is source. `.gitignore` keeps all of it out of the repo.
