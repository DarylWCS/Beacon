# Report cards: stored, parameterised table reports in Beacon

Date: 2026-10-10. Status: phase 1 built (this document); phases 2 and 3 open.

## Problem

Beacon could show a table only through a card's own `query_binding`, created by the
assistant: one-off SQL per card, no selection criteria, no way to pick a report, 200 rows,
no sorting or export. Managers want a library of standard reports and, later, their own.

## Decision

Option B of the review (2026-10-10): a report library in `ct_config`, referenced by cards.

* **`reports` table** (`ct_api/app/models/report.py`): id, name, description, category,
  `sql`, `params` (criteria), `columns` (learned, labels/format editable), `default_sort`,
  `row_limit` (≤ 1000), `visibility` (`system` | `shared` | `private`), `owner`.
* **A card stores only `report_binding`** = `{report_id, params, sort}` on `atlas_cards`
  (type `table`). Fixing a report fixes every card. `params` are where the card opens;
  viewers change criteria and sort on the card without saving them.
* **Criteria** (`ReportParam`): `text` (contains), `select` (equals; options fixed, from an
  options query, or the column's distinct values), `number`, `date`, `date_range` (presets
  today … last month, or inclusive from/to; tenant-local days, which is what the
  `ct_reporting` views hold).
  * With `column`: filters the report's output, so the SQL needs nothing.
  * Without: the SQL uses `{name:Type}` (date range `{name_from:DateTime}` /
    `{name_to:DateTime}`) — for filtering before a `GROUP BY`. Must be required or have a
    default.
* **Execution** (`ct_api/app/reports/engine.py`, `service.py`): the report's SQL is wrapped
  as `SELECT * FROM (<sql>) AS report WHERE … ORDER BY … LIMIT n+1 OFFSET m`, validated by
  `app/ai/sql_guard.validate_sql` against the catalogue, and run as the read-only `ct_ai`
  user with every value a ClickHouse bind parameter. Only column names checked against the
  report's own output columns, and integers, are put into the text.
* **Saving** runs the definition for zero rows to learn its columns, so a definition the
  guard or ClickHouse refuses is a 422 at save time. Seeded reports learn theirs on first run.
* **Export**: CSV with the column labels, capped at 10,000 rows (`ct_ai`'s result cap);
  the `X-Report-Truncated` header says when it stopped.

## API

`/api/v1/reports`: list (visible to the user), get, create, update, delete (409 while a
card shows it); `POST /reports/preview` (test an unsaved definition); `POST
/reports/{id}/run` `{params, sort, offset, limit}`; `POST /reports/{id}/export`;
`POST /reports/{id}/options/{param}`.

## Prerequisites fixed along the way

* `sql_guard` read the `from` in `{from:DateTime}` as a `FROM` clause; well-formed
  `{name:Type}` placeholders are now blanked before keyword checks.
* `ct_reporting` was not in the assistant's catalogue, so every `dv_`/`rv_` view was an
  "Unknown table". `scripts/ai_catalog_bootstrap.py` now includes it (kinds
  `reporting_view` / `measure_view`) and can reach ClickHouse Cloud (`CH_SECURE=true`).
  Run: `python scripts/ai_catalog_bootstrap.py --only ct_reporting --skip-samples` with the
  Cloud `CH_*` settings.
* Duplicating a card now keeps its metric, query and report bindings.

## Seeded system reports (`ct_api/app/reports/seed.py`)

Inserted only when missing, so admin edits survive restarts.

| id | over | criteria |
|---|---|---|
| `assignments_by_ship_date` | `dv_assignment` | ship date, warehouse, section, status, work type, employee |
| `completed_assignments` | `dv_assignment` | completed, warehouse, section, work type, employee |
| `cycle_count_variances` | `dv_cycle_count` | counted, warehouse, section, item |
| `scratched_shipment_lines` | `dv_planned_shipment_line` | ship date, warehouse, customer, item |
| `shippers_picked_by_employee` | `dv_assignment` (aggregate) | period (placeholder), warehouse |

There is no "open assignments" report: `dv_assignment.is_complete` is set for every row
with an end time (all of them), and the meaning of status `A` / `C` / `U` is unconfirmed.

## Defaults chosen (open questions from the review)

* SQL is written by admins in ct-config; Beacon users connect reports and change criteria.
* Viewers may change criteria on the card; the card's saved criteria are where it opens.
* `private` is stored per owner but Beacon has no login yet (every request is `maya`).

## Next

* Phase 2: user-created reports in Beacon (guided editor, test run) and an assistant
  `create_report` tool.
* Phase 3: paging beyond 1,000 per page, "publish as ct-query dataset", sharing, schedules.
