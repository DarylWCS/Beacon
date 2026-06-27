# Event Simulator

Replays raw WMS table exports (CSV/XLSX) as business events onto the Redis
`ct.events` stream, to test ClickHouse inserts and metric/alert calculations.
See `docs/superpowers/specs/2026-06-27-event-simulator-design.md` for the design.

## Install

```bash
cd simulate
python -m venv .venv && .venv/Scripts/activate   # Windows; use bin/activate on *nix
pip install -r requirements.txt
```

## Use

1. Copy `config/mapping.example.yaml` to `config/mapping.yaml` and edit it to
   match your export's real column names. The `fields` keys should match the
   event type's configured fields in ct-api so they land in typed ClickHouse
   columns.
2. Put the export files in a directory (e.g. `./data/SCWT_TASK.csv`).
3. Run (needs the compose stack up: `redis`, `clickhouse`, `ct-api`,
   `ct-router`, `ct-writer`):

```bash
# Bulk load, keeping the original timestamps:
python main.py --mapping config/mapping.yaml --exports ./data

# Shift so the newest event ≈ now (lights up last-hour/day metric windows):
python main.py --mapping config/mapping.yaml --exports ./data --shift-to-now

# Emit only the first 100 events (quick test on a large export):
python main.py --mapping config/mapping.yaml --exports ./data --limit 100

# Paced replay at 10× real time (watch alerts fire live):
python main.py --mapping config/mapping.yaml --exports ./data --mode paced --speed 10

# Preview without writing to Redis:
python main.py --mapping config/mapping.yaml --exports ./data --dry-run
```

Re-running the same export is safe: event ids are deterministic, so ClickHouse
(`ReplacingMergeTree`) dedups rather than duplicating.

## Test

```bash
cd simulate && python -m pytest -v
```
