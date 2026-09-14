# SQL-backed chart cards (query cards of any type)

**Date:** 2026-09-14 · **Status:** implemented on `feat/ai-assistant`

## Problem

Atlas chart cards (kpi / line / bar / donut) could only be bound to a *metric*, and metrics
only read business events (`ct_events.<type>_raw`). After the 2026-09-14 conversion the
replicas hold 5.6 M rows across 114 tables (`ct.*`, `ct_master.*`) that no chart could
reach: the only SQL-backed card was the table card Beacon creates from a stored query.

## Decision

Extend the existing `query_binding` (stored, guard-validated SELECT; re-validated on every
read; run as the read-only `ct_ai` user) to every card type instead of adding a second
mechanism. The server shapes the query result into the exact data dict the card's static
component already renders, so a query card and a metric card draw through the same
components and the UI change is one routing branch.

Alternative rejected: event-shaped ClickHouse views over the replicas registered as event
sources. More moving parts (view per table, event-type rows, measure/metric definitions)
for the same outcome, and it would have hidden SQL the user could not see.

## Shape convention

`QueryBinding.shape` is optional. Without it the result is read by convention so the model
(or a person) can write a plain SELECT:

| card | reads |
|---|---|
| kpi | first numeric column; one row = value, several rows = ordered series (last row is the value, all rows the sparkline, delta vs the previous row). `shape.previous` names a comparison column instead. |
| line | first non-numeric column (else first column) = labels; every other numeric column = a series |
| bar / donut | labels as above; first numeric column = values |
| table | unchanged (`columns` list, rows stringified) |

`shape` fields: `label`, `values[]`, `previous`, `unit`, `good`, `delta_label`, `foot`, `yfmt`.
Mismatches (a named column the query no longer returns, a bar with no numeric column) are a
`ShapeError` → HTTP 422 on read, tool error on create — the card shows the message.

## Pieces

- `ct_api/app/atlas/query_shapes.py` — pure `resolve_shape` / `shape_result`; tests in
  `tests/test_query_shapes.py`.
- `GET /cards/{id}/query` returns data shaped for `card.type` (was TableData only).
- `QueryBinding.columns` now optional; `QueryBinding.shape` added (`schemas/atlas.py`, `types/card.ts`).
- Beacon tool `create_query_card(board_id, title, type, sql, columns?, shape?)`;
  `create_table_card` kept as a thin wrapper. Prompt behaviour: metrics for event types,
  query cards for replica tables.
- UI: `QueryCardLive` (any type) replaces `TableCardLive`; `CardBody` routes a card with a
  `query_binding` there first (query wins over metric when both exist); `useCardQuery` hook.

## Not done

- No SQL editor in the bind dialog: query cards are created by Beacon (or the API).
- No client-side formatting tokens beyond what the static cards already accept (`yfmt`).
