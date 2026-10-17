# Sparkline Columns in Reports — Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking. Phase 0 is decisions; Phases 1–4 deliver the feature end to end; Phase 5 is the first real report.

**Goal:** A report (and so a Beacon report card) can show a **sparkline in a cell**: a short series that belongs to the row's key. Nothing here is specific to any one kind of data. The key can be anything the report returns -- an item, a customer, a warehouse, an employee, a location -- and the series anything with a date: shipped units per item per week, picks per employee per day, receipts per vendor per month. The item example below is only an illustration.

**Architecture:** A report column can be a **series column**. Its definition is a small *sub-query* stored on the column, not part of the report's main SQL. The sub-query returns `(key, bucket, value)` rows for a list of keys. For each page of the report, the engine runs the main query as it does today, collects the page's keys, runs the sub-query **once for the whole page** with those keys bound, fills missing buckets with 0 and attaches one array of numbers to each row. Beacon and the ct-config preview draw the array as a sparkline. No new services and no new tables; the definition lives in `reports.columns` (JSON).

**Tech stack:** ct-api (FastAPI, `app/reports/engine.py` + `service.py`, pytest), ct-ui / Beacon (`ReportCardLive`, `Sparkline`, Vitest), ct-config (report editor, Vitest).

**Status (2026-10-16): built**, Phases 1–5, on `feat/report-sparklines`. Deviations from the plan as written:
- 3.2 has no separate **Test series** button: Test run sends the sparkline columns with the definition, so the preview shows them drawn, and a failing one is shown as an alert above the rows.
- The engine wraps every series query as `SELECT toString(key), toDate(bucket), toFloat64(value) FROM (...)`, so an author need not match types exactly and a query without those three columns fails at save time.
- A seeded report can ship its sparkline columns: the engine learns the rest on the first run (`service._learned`), and `seed_reports` takes `columns` and `row_limit` from the spec.
- 4.5 needs nothing: the assistant has no tools that write reports.
- 5.3 timing on Cloud, `item_sales_trend`, 100 rows: main query 0.2–1.0 s, series query 1.9 s (328 rows, 42 of 100 items with sales). Pre-filtering on `item_code` unpacked from the keys was slower (9 s): `dv_shipment_line` is sorted by shipment, not item, so neither form uses the index. If it needs to be faster, the fix is a projection on the replica by item, not the query.
- The week of 17 Aug 2026 is near-empty in `dv_shipment_line` (17 lines). That is the source data, not the window.

**Design (to be split into `docs/superpowers/specs/` if it grows):** this file. Builds on report cards (`docs/superpowers/specs/2026-10-10-report-cards-design.md`) and board variables (CLAUDE.md, "Board variables").

---

## Why this shape

| Option | Verdict |
|---|---|
| **A. One sub-query per row** | Rejected. A 100-row page would need 101 ClickHouse queries. |
| **B. Join the series into the report's own SQL** (`groupArray` in a subquery, `LEFT JOIN` on the key) | Allowed, but not the main path. The series is computed for **every** key before `LIMIT` cuts the page, so on `dv_item` (all items) it reads 12 weeks of shipments for the whole catalogue to show 100 rows. It also turns every report author into a ClickHouse array expert. Supported for free in Phase 1: any `Array(number)` column the SQL returns renders as a sparkline. |
| **C. A series column with its own sub-query, run once per page for the page's keys** | **Chosen.** One extra query per page, bounded by the page size. The main SQL stays a plain SELECT. The sub-query can be reused, filters to just the keys shown, and can follow the board's Date. |

## The series column

The example shows an item's weekly shipped units. Any key column and any dated source work the same way.

Stored as one entry in `reports.columns`, with `format: "spark"` and a `series` object:

```json
{
  "k": "sales_12w", "label": "Shipped, last 12 weeks", "format": "spark", "align": "left",
  "series": {
    "key": "item_code",
    "bucket": "week",
    "points": 12,
    "sql": "SELECT item_code AS key, toStartOfWeek(header_ship_date, 1) AS bucket, sum(shipped_qty) AS value FROM ct_reporting.dv_shipment_line WHERE item_code IN {keys:Array(String)} AND header_ship_date >= {from:Date} AND header_ship_date < {to:Date} GROUP BY key, bucket"
  }
}
```

- `key`: a column the main query returns. Its values on the page become `{keys:Array(String)}`. Keys are compared as strings, so `toString()` on both sides when the key is numeric. A key made of several columns is one combined column built in both queries (D3).
- `bucket`: `day` | `week` (Monday start, as `dv_calendar`) | `month`. `points`: 2–60.
- `{from:Date}` / `{to:Date}` are bound by the engine: the window of `points` buckets ending with the bucket that contains *today*, or the **board's Date** when the card is on a board with one (`as_of`, same rule as metric cards and date presets). `to` is exclusive.
- The sub-query must return exactly the columns `key`, `bucket` and `value`. The engine turns them into `{key: [v1 … vN]}`, oldest first, with 0 for a bucket that has no row.
- A row whose key is not in the result gets all zeros. A row with a NULL or empty key gets an empty array, drawn as nothing.
- The sub-query may also use the report's placeholder criteria (`{name:Type}`), so a warehouse criterion can narrow the series too.

---

## Phase 0 — Decisions

Decided 2026-10-16:

- [x] **D1 Current bucket: included.** The window ends with the bucket in progress (this week, so far), as metric windows do. The tooltip says "so far" for the last point.
- [x] **D2 CSV export: kept, with dates.** The cell is the numbers separated by spaces (`12 8 0 15 …`), and the column heading carries the bucket start dates (`Shipped, last 12 weeks (2026-07-27 … 2026-10-12)`), so a spreadsheet can split it.
- [x] **D3 Composite keys: one combined column.** v1 takes one key column. A key made of several columns (e.g. `item_owner + item_code`, `facility + warehouse + location`) is built as one column in the main SQL (`concat(item_owner, '|', item_code) AS item_key`), with the same expression in the sub-query.

Still to confirm (the build proceeds with this unless told otherwise):

- [ ] **D4 Limits.** At most 3 series columns per report and 60 points, and the sub-query's result capped at `page rows × points` (the guard's `max_limit`).

## Phase 1 — Render arrays as sparklines (small, independently useful)

- [ ] **1.1** `engine.infer_columns`: an `Array(Int*/UInt*/Float*/Decimal*)` column, including Nullable or LowCardinality wrappers, infers `format: "spark"`. Add `"spark"` to `ColumnFormat` in `app/schemas/report.py`.
- [ ] **1.2** `engine.cell`: a list or tuple of numbers becomes a JSON list of floats, with `None` turned into 0. Today it is `str(value)`.
- [ ] **1.3** `engine.check_definition` / `build`: refuse sorting or a column criterion on a `spark` column (422: "cannot sort by a sparkline column").
- [ ] **1.4** Beacon `ReportCardLive`: a `spark` cell renders `<Sparkline values w={72} h={20} fill={false} />`, with a `title` tooltip giving the first value, the last value and the range. Its header is not a sort button. `reportFormat.formatCell` returns `''` for `spark`.
- [ ] **1.5** ct-config `ReportResultsTable` (the preview) renders the same. ct-config gets a small copy of `Sparkline`, since the two UIs share no package.
- [ ] **1.6** CSV export: as D2.
- [ ] **Tests:** engine (array inference, cell, sort refused); Beacon (a spark cell draws an SVG, its header is not sortable); ct-config preview. One report-run API test with a fake ClickHouse returning an array column.

## Phase 2 — The series column in ct-api

- [ ] **2.1** Schema: `ReportColumn.series: SeriesSpec | None` with `key`, `bucket`, `points` and `sql`, validated (identifier key, bucket enum, 2 ≤ points ≤ 60). Only a `spark` column may have `series`. At most 3 per report (D4).
- [ ] **2.2** **Keep series columns through a save.** `infer_columns` drops every column the main query does not return, and a series column never is in that result. Series columns are kept from `existing` regardless of the result, placed after the learned columns unless the author ordered them, and `check_definition` requires their `key` to be a returned column. This is the easiest thing to get wrong; write its test first.
- [ ] **2.3** `engine.series_window(bucket, points, today) -> (from, to, starts[])`: pure, with week starting Monday and month on the 1st. Unit-test month ends, leap years and an `as_of` in the middle of a week.
- [ ] **2.4** `engine.build_series(spec, keys, window, values) -> Built`: wraps the sub-query and binds `keys`, `from`, `to` and the report's placeholder criteria, failing on any other placeholder. `check_definition` also checks that a series' SQL uses only `keys`, `from`, `to` and the report's placeholder criteria, and that it returns `key, bucket, value`. Do this at save time by describing it for no rows, as the main SQL is (`service.describe`).
- [ ] **2.5** `service.run` (and `export_csv`): after the main page, for each series column, run `validate_sql(..., max_limit=len(keys) * points)` and execute as `ct_ai`, then build `{key: values}` with zero fill and set the cell on each row. Skip the sub-query when the page has no keys. A failing sub-query does **not** fail the report: the column's cells are `null`, and the response gains `series_errors: {column: message}` so the card can say "trend unavailable".
- [ ] **2.6** `RunResponse` adds `series_errors` and, per series column, `series_buckets: [ISO dates]`, so a tooltip can name the weeks.
- [ ] **Tests:** keep-on-save (2.2); window maths (2.3); zero fill and missing keys; one extra query per page, with the keys bound as an array and not interpolated into the SQL; the guard refusing a sub-query over a hidden table; a failing sub-query giving `series_errors` and still returning rows; `as_of` from the board moving the window.

## Phase 3 — Editing in ct-config

- [ ] **3.1** `ReportForm`: an **Add sparkline column** action next to the learned columns. It opens a panel with label, key (a select of the report's columns), bucket, points and the sub-query SQL, plus help text with the `{keys:Array(String)}`, `{from:Date}` and `{to:Date}` contract and a worked example.
- [ ] **3.2** **Test series** runs the sub-query for the first 5 keys of the current preview and shows the rows, so an author sees the `key, bucket, value` shape before saving.
- [ ] **3.3** Preview (`/reports/preview`) carries series columns, so Test run shows the sparklines.
- [ ] **Tests:** add, edit and remove a series column; the key select lists only real columns; a save round-trips `series`.

## Phase 4 — Beacon details

- [ ] **4.1** Tooltip per cell: "w/c 27 Jul 12 … w/c 12 Oct 15 (so far)", from `series_buckets`.
- [ ] **4.2** `series_errors` shown once under the table ("Shipped, last 12 weeks: unavailable — …"), not per cell.
- [ ] **4.3** Board Date: the report card already passes `as_of` (board variables); check that the series window follows it.
- [ ] **4.4** Docs and copy: the help text in 3.1 uses a generic example (any key, any dated source), not items only.
- [ ] **4.5** The assistant: its report tools, if any create reports, learn the series contract. Today the assistant only *connects* cards to reports, so this may be a prompt line only. Check `app/ai/tools/` when building.

## Phase 5 — First real report (pilot)

The pilot proves the mechanism on one real report. It is not the only intended use.

- [ ] **5.1** Check the example against the data on the designated server: `dv_shipment_line.header_ship_date` type (Date vs DateTime), whether `shipped_qty` is the right "sales" measure (shipped vs ordered), and item key uniqueness (owner + code, D3).
- [ ] **5.2** Seed a system report **Item sales trend** (`app/reports/seed.py`) over `dv_item`, with `Shipped, last 12 weeks` as a series column on `dv_shipment_line`, and criteria warehouse and item text. Seeds are insert-only, so an existing database gets it through the API.
- [ ] **5.3** Time a 100-row page on Cloud: the main query plus one series query. Target under 2 s. If the series query is slow, add `ct_reporting` projections or narrow the date filter before the `IN`.
- [ ] **5.4** CLAUDE.md: extend the "Report cards" note with series columns.

---

## Risks

- **Series columns dropped by a re-describe** (2.2): each re-save relearns the columns. Covered by the first test written.
- **Large `IN` lists:** bounded by the page size (`row_limit` ≤ 1000). ClickHouse handles that fine as a bound array, but keep the binding (not interpolation) so the query cache and the guard see one statement.
- **Tenancy:** the sub-query runs as `ct_ai`, exactly like the report's main query, so it inherits the same scoping. No new exposure, but no extra protection either.
- **Key type mismatches** (numeric key vs `Array(String)`): documented, plus a save-time check that runs the sub-query for the first key of a describe run and warns when it matches nothing.
