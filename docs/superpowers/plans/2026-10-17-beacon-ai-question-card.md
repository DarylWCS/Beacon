# Beacon AI Question Card — Implementation Plan

> **For agentic workers:** Steps use checkbox (`- [ ]`) syntax for tracking. Phase 0 is decisions and the review below; Phases 1–3 follow the spec's phases.

**Goal:** A Beacon card that holds an operations question ("What is the status of picking across all the DCs?"), answers it from the data on a schedule, and shows a status, a headline, findings with checked figures, and risks.

**Spec:** `docs/superpowers/specs/2026-10-17-beacon-ai-question-card-design.md`. Read with this plan; the plan does not repeat its prompts, shapes or rendering rules, only where they change.

**Architecture:** One new card type, `insight`, with `insight_binding` beside the other three bindings. A **planner** (the existing agent loop with a read-only tool subset and a `save_plan` tool) writes 1–8 data steps once; a **runner** executes them on every refresh with no model, through the paths that already exist (`compute_values` for metric steps, `sql_guard` + `ch_ai` for SQL steps); one **analyst** call writes the answer through a forced `report_answer` tool; the server checks every figure against the step rows and clamps the status to what the data supports. Runs are rows in a new `insight_runs` table; the card's `data` holds the latest answer.

**Tech stack:** ct-api (FastAPI, `app/ai/`, `app/metrics/service.py`, pytest with `FakeProvider`), Beacon (`ct_ui`: React 19, TypeScript, TanStack Query, Vitest).

**Checked against the code and the live stack on 2026-10-18** (main `f5ed028`):

- **Agent loop.** `run_turn(*, db, provider, ch_ai, text, owner, board_id, session_id, effort, max_tool_rounds=12, row_limit=200, max_sql_retries=3)` (`app/ai/agent.py:168`). It always offers **every** registered tool (`tool_registry.definitions()`, line 201; `test_every_registered_tool_is_offered` asserts it), always creates or loads a `ChatSession` and writes every message to `atlas_chat_messages`, finds the board only by `Board.owner`, and ends only on a non-`tool_use` stop, no tool calls, or rounds exhausted. `pause_turn` ends the turn silently. None of `tool_names`, `system_tail`, `stop_after_tool` exist.
- **System prompt.** `render_hot_catalog(*, tables, metrics, measures, glossary, examples)` puts `BEHAVIOUR` last, hard-wired (`prompt.py:177-188`); cached 300 s in `CatalogCache`. `cache_control` sits on the last tool and the system block (`providers/anthropic_p.py:64-79`), tools sorted by name, so a different tool subset is a different cache prefix.
- **Provider.** `stream_turn(*, system, messages, tools, effort)`; model from the `AiProvider` row (default `claude-opus-5-5`); adaptive thinking is on whenever the provider has the capability, with no per-call switch; **no `tool_choice` anywhere**.
- **Tools.** All nine planner tools exist under the spec's names (`search_catalog`, `describe_table`, `sample_values`, `find_examples`, `run_sql`, `list_metrics`, `list_measures`, `preview_metric`, `list_board_cards`). `needs_write` exists on `ToolDef` but nothing filters on it. `run_sql` keeps **no record of what it ran**. `preview_metric` does not pass `as_of`, `board_filters` or `target`.
- **Tenant scope.** Only the metric path is scoped (`scope_for` → `compute_values(scope=)`). `ch_ai` is not: `ct_ai` is a tenant service user, exempt from the `tenant_scope` row policy, and **query cards apply no tenant filter**. Every replica row is tenant 1 today.
- **Cards.** `atlas_cards` bindings are `JSON`, not JSONB. `type` has a CHECK constraint in the model and in the `main.py` startup ALTERs; Alembic is a record only (live `alembic_version` = 002, files to 017). Cards are created only from library keys (`CardCreate{key}`, `seed.instantiate`); `BLANK_DATA[type]` must have an entry or a type change raises KeyError. Card routes are owner-scoped (`current_user()`, always `maya`), not `current_scope`.
- **Board variables.** Query cards bind the viewer's on-screen `as_of` / `var=` from the request (`run_card_query`); the assistant's `run_sql` binds the board's *saved* values (`_board_params`).
- **Metrics.** Only `fill_rate_qty` has thresholds. `plan_pick_shippers` / `plan_pick_units` are measures with no metric of their own (only `picking_pct_compl` and `scratch_pct` use them). `picks_shippers` has no facility breakdown. `pick_rate`, `units_per_hour`, `scratch_pct`, `arrived_on_time_pct`, `received_pallets_pct_of_plan` exist.
- **Catalogue.** Domains are `inbound, outbound, inventory, master, labour, transport, finance, other` (`models/ai_catalog.py:35`), not the spec's six. No `AiQueryExample` rows exist. Hiding a table is a direct `UPDATE ai_catalog_tables SET hidden`, reset by the bootstrap for unverified rows.
- **UI.** No dark theme (themes `calm | precise | soft`, like the chart-types plan's C14). No chat drawer for `sql` events: `SqlDisclosure` inline; `ui/Drawer.tsx` exists. `createSseParser` is reusable; `streamAssistant` hard-codes its URL. `TYPE_ICON: Record<Card['type'], IconName>` (`CardShell.tsx:11`) breaks typecheck without an entry. The card ⋯ menu is inline in `CardShell.tsx:67-104`. `Board.tsx` special-cases `blank_report` to open a dialog after the card is created; the same hook opens the new dialog.
- **Background work.** One nightly loop (`tenant_check.nightly_loop`, an `asyncio` task); no scheduler, no advisory locks in ct-api; one uvicorn worker.
- **`ct_ai` reads `ct_reporting`.** Checked on Cloud: `SELECT count() FROM ct_reporting.dv_booking` as `ct_ai` returns 8,816, so SQL steps on `dv_` views need no new grant. The same check showed Cloud **idling**: the first three queries timed out at 45 s while the service woke.
- **Parameters.** No parameters table. The 30-minute arrival tolerance is a literal in `dv_booking.is_on_time`; the source rows carry `tolerance_minutes_early` / `tolerance_minutes_late`.

---

## Spec review — amendments this plan assumes

| # | Finding | Resolution carried into the plan |
|---|---|---|
| **A1** | **The agent loop has no allowlist, no system tail, no stop-on-tool, and always writes chat history.** | Split `run_turn`'s loop into `_run_loop(...)` that both callers use. New keyword parameters with defaults that keep chat unchanged: `tool_names: list[str] \| None = None`, `behaviour: str = BEHAVIOUR` (passed to `render_hot_catalog`, which gains the parameter), `stop_after_tool: str \| None = None`, `persist: bool = True`. The planner calls it with `persist=False` and keeps its trace (steps, SQL, usage) on its `insight_runs` row instead of in `atlas_chat_*`. A tool outside `tool_names` that the model calls gets the existing "No tool named …" result, and the run records it (acceptance 9). `test_every_registered_tool_is_offered` still holds for chat. The planner's catalogue cache is keyed separately (different tools, different prefix). |
| **A2** | **`save_plan` cannot check "was run this turn"**: `run_sql` records nothing, and the guard rewrites the SQL (whitespace, LIMIT). | `ToolContext.sql_ok: dict[str, int]` — normalised `safe.sql` → row count, filled by `run_sql` on success. The planner's context has `row_limit = 50`, so the SQL the planner ran is byte-for-byte the SQL `save_plan` validates with `max_limit=50`. A step whose normalised text is not in `sql_ok` is rejected with "run it with run_sql first". |
| **A3** | **The analyst needs a forced tool and no thinking**, neither of which the provider can do. | `stream_turn` gains `tool_choice: dict \| None = None` and `thinking: bool \| None = None` (None = provider default). Anthropic: `tool_choice={"type":"tool","name":"report_answer"}` and thinking omitted. `FakeProvider` records both. `report_answer` is the only tool in that call, so its `strict` schema does not meet the "schema too complex" limit seen with three strict tools; `save_plan` stays **non-strict** (its steps are a discriminated union) and is validated with pydantic. |
| **A4** | **SQL steps have no tenant scope**, and "same as query cards" means none. | Keep parity with query cards for Phase 1 (one tenant), and close the gap cheaply for this card: the runner always binds `{tenant:UInt16}` from `current_scope`, and `save_plan` rejects a SQL step that reads a table with a `tenant_id` column without `tenant_id = {tenant:UInt16}`. The planner prompt says so. Query cards are left as they are (separate change; noted in Risks). |
| **A5** | **Which board variables?** A cached answer on the card is shared, but two viewers can have different on-screen variables. | Every run carries a `scope_key` = `as_of` + sorted variables. `card.data` holds the answer for the board's **saved** variables. `/run` is called with the viewer's on-screen `as_of` / `var` (as query cards are); the cache is the latest `ok` run with the same `scope_key` and `plan_version`, younger than `max_age_s`. A viewer who changes facility gets a fresh run, not another facility's answer (acceptance 4). |
| **A6** | **Metric steps need `as_of`, `board_filters`, `target`**, which `preview_metric` drops; and the plan's "plan alone" has no metric. | The runner calls `compute_values(... cache=False, scope=..., as_of=..., board_filters=..., target=...)` directly with the same `ch` adapter `preview_metric` uses, and catches its `HTTPException`s. Phase 0 creates metrics over the plan measures (`plan_pick_shippers_m`, `plan_pick_units_m`) so a step can use `target = metric`. |
| **A7** | **Status needs thresholds that do not exist** (only `fill_rate_qty`). Every Phase 1 card would read "No target". | Phase 0 sets thresholds on the metrics the three questions use (values from you, see 0.2). And the server **clamps** the analyst: it computes the strongest status the step results support (a red RAG, a breach flag > 0, a value past its target → red; amber RAG → amber; a met target or threshold → green; none → unknown) and lowers the model's status to it. The model can explain a status, not invent one (decision 7, enforced). |
| **A8** | **Paths and storage differ.** No `app/routers/`; JSON not JSONB; Alembic is a record. | Routes in `app/api/routes/insight.py`, included in `main.py`. `insight_binding JSON` and `insight_runs` (JSON columns) via the model + `create_all` + startup `ALTER … ADD COLUMN IF NOT EXISTS` and the type CHECK re-created in the startup list; `alembic/versions/018_insight_cards.py` as the record. `insight_runs` joins the test `conftest` `wanted` list. |
| **A9** | **Cards are created from library keys only.** | `LIBRARY` gains an "AI" group with `blank_insight` → `BLANK_DATA['insight']` (an empty `InsightResult`, `plan_status='none'`). `Board.tsx` treats it like `blank_report`: create, then open `AskQuestionDialog`; Cancel before Save deletes the card. Also: the `TYPE_ICON` entry, `CardUpdate.type`, `_check_binding_fits_type`, the examples-board icon map, and an `insight` branch in `render_board_context` (otherwise the assistant sees "sample data"). |
| **A10** | **Locks and concurrency.** No advisory locks in ct-api; one worker. | Per-card lock: `pg_try_advisory_lock(hashtext('insight:'||card_id))` on a dedicated connection held for the run, polled for up to 10 s, then the cached answer with `stale: true`. Per-tenant cap of 2: an `asyncio.Semaphore` per tenant in-process, correct for one worker (a second worker would double it; noted in Risks). |
| **A11** | **Timeouts.** `ch_ai` has a 45 s client timeout and the server profile 15 s, nothing per call. | `asyncio.wait_for` per step (10 s), analyst (20 s), whole run (60 s). A timed-out ClickHouse query keeps running server-side until its 15 s cap; acceptable. |
| **A12** | **Planner ending without a plan.** `pause_turn`, a text-only reply or rounds exhausted end the loop with no `save_plan`. | The planner run is `failed` with "stopped without saving a plan" and `plan_status='failed'`; the dialog shows the trace and a Try again. `pause_turn` is resumed by the shared loop (one more round), for chat too. |
| **A13** | **Catalogue failures** must set `plan_status='failed'` and trigger the daily auto re-plan. | Classified as: `SqlNotAllowed` "Unknown table" (a hidden or dropped table), ClickHouse codes 47/60/81 (unknown identifier/table/database), a metric 404 or a breakdown 422 from `compute_values`. Timeouts and other ClickHouse errors are run errors only (`checked[].error`), not plan failures. |
| **A14** | **No dark theme; no chat drawer for SQL.** | As the chart-types plan (C14): tokens only, checked in calm / precise / soft. The evidence drawer is new, on `ui/Drawer` with `SqlDisclosure` for the step's SQL. |
| **A15** | **Seed cards.** `seed_atlas` only seeds an empty database. | `POST /boards/questions` creates an **"Operations questions"** board once, with the three example cards and **hand-written plans** (metric and SQL steps against what exists), so the demo needs no model call to plan; their first run makes one analyst call. Re-plannable like any card. |
| **A16** | **Catalogue domains differ** from the spec's six. | Keep the existing vocabulary (search, seeds and the bootstrap use it). Phase 2 adds glossary terms that map the spec's words onto it: picking → `outbound` + `labour`; receiving, putaway, inbound → `inbound`; shipping, loading → `outbound`. DC = facility; warehouse = `whse` within a facility. |
| **A17** | **Acceptance 5 hides a table** but there is no API to, and the bootstrap undoes it. | The test uses a direct `UPDATE ai_catalog_tables SET hidden = true` on a step's table, re-run, then sets it back. Noted in the acceptance. |
| **A18** | **Model cost per refresh.** The analyst runs every 15 min per card on the provider's model (Opus). | Setting `ai_insight_analyst_model` (env, default: the provider's model) so the analyst can use a smaller model; the planner keeps the provider's. Decision 0.3. |

---

## Phase 0 — Decisions and set-up

- [ ] **0.1 Plan metrics (A6).** Create `plan_pick_shippers_m` ("Planned picks", formula `plan_pick_shippers`) and `plan_pick_units_m`, 1d, breakdowns facility / warehouse / section / ordertype, through the API.
- [ ] **0.2 Thresholds (A7).** Values needed from you for: `picking_pct_compl` (e.g. red < 80, amber < 95 by the end of the day), `scratch_pct`, `arrived_on_time_pct`, `received_pallets_pct_of_plan`. Without them the cards say "No target", by design.
- [ ] **0.3 Analyst model (A18).** Default the analyst to Sonnet 5.5 (`claude-sonnet-5-5`) or keep the provider's model?
- [ ] **0.4 Tenant filter on SQL steps (A4).** Confirm the `{tenant:UInt16}` rule for this card only.

## Phase 1 — The card

API

- [ ] **1.1 Storage.** `Card.insight_binding` (JSON); `models/insight.py` `InsightRun` (`id`, `card_id` FK cascade, `kind`, `scope_key`, `plan_version`, `started_at`, `finished_at`, `status`, `step_results`, `result`, `trace`, `usage`, `error`); CHECK constraint with `'insight'` in model + startup list; `ADD COLUMN IF NOT EXISTS`; Alembic `018_insight_cards.py`; conftest `wanted`.
- [ ] **1.2 Schemas.** `InsightBinding`, `InsightPlan`, `InsightStep` (discriminated on `kind`; metric step reuses `MetricBinding` fields and `TargetSource`), `InsightResult`, `Figure`, `Evidence`; `CardResponse.insight_binding`; `CardUpdate.type` + `insight_binding` (a changed question sets `plan_status='none'`); `_check_binding_fits_type`; `BLANK_DATA['insight']`; `LIBRARY` "AI" group (A9).
- [ ] **1.3 Agent loop (A1, A12).** `_run_loop` with `tool_names`, `behaviour`, `stop_after_tool`, `persist`; `render_hot_catalog(behaviour=)`; resume `pause_turn`; `_label_for` "Saved the plan" / "Wrote the answer". Tests: chat unchanged (existing suite), allowlist enforced, stop after `save_plan`, nothing written to `atlas_chat_*` with `persist=False`, an off-list tool call recorded.
- [ ] **1.4 Provider (A3).** `tool_choice` and `thinking` on `stream_turn`; Anthropic kwargs; `FakeProvider` records them; test.
- [ ] **1.5 Tools.** `ToolContext.sql_ok` filled by `run_sql` (A2). `tools/insight.py`: `save_plan` (≤ 8 steps; SQL validated with `max_limit=50`, must be in `sql_ok`, tenant rule A4; metric exists and `group_by` offered; writes the plan, bumps `version`) and `report_answer` (strict, the analyst's shape). Both registered but **not** offered to chat (excluded from the default set by a new `chat=False` flag on `register`). Tests from the spec (unrun SQL, 9th step, unknown metric) plus tenant rule and LIMIT.
- [ ] **1.6 Prompts.** `PLANNER` and `ANALYST` in `prompt.py` as the spec writes them, plus the tenant sentence (A4); byte-stability tests; `render_board_context` `insight` branch (A9).
- [ ] **1.7 Runner.** `app/ai/insight/runner.py`: scope (A5), steps concurrently (cap 4, 10 s each, A11), metric steps through `compute_values` (A6), SQL through `validate_sql(max_limit=50)` + `ch_ai` with board params + `tenant`, `_rows_out` truncation, failure classification (A13), `step_results` saved.
- [ ] **1.8 Analyst.** `app/ai/insight/analyst.py`: compact markdown tables (≤ 50 × 12, nulls `–`, raw numbers), one forced `report_answer` call, 20 s.
- [ ] **1.9 Verify and clamp.** `verify.py`: `verify_figures` (commas, `%`, units, printed precision, cited rows or whole step) and `clamp_status` (A7). Tests: verified, unverified, `1,234`, `95.2%`, `-0.8pp`; clamp red→unknown with no evidence, keep red with a red RAG.
- [ ] **1.10 Locks and queue (A10).** `locks.py`: per-card advisory lock, per-tenant semaphore. Tests: second caller gets the cached answer with `stale: true`; one `insight_runs` row for two concurrent opens.
- [ ] **1.11 Routes.** `app/api/routes/insight.py`: `POST /cards/{id}/insight/plan` (SSE: `step`, `text`, `sql`, `plan`, `result`, `error`, `done`), `POST /cards/{id}/insight/run?force=&as_of=&var=` (SSE; cached `result` when fresh; 409 without a plan), `GET …/runs`, `GET …/runs/{run_id}`. SSE framing and heartbeat copied from `atlas_assistant_stream.py` into a shared helper. Stale rule and 409 tested.

Beacon

- [ ] **1.12 Types and SSE.** `types/card.ts` additions; `TYPE_ICON` entry; `CardData` union; `api/assistant.ts` `streamSse(url, body, onEvent)` shared by chat and the card; `lib/insight.ts` (`isStale`, `scopeKey`, figure chips).
- [ ] **1.13 Card.** `InsightCard.tsx` (every state in the spec), `InsightCardLive.tsx` (reads `card.data`, calls `/run` when stale for the on-screen scope, keeps the last answer dimmed with "Updating…"), `CardBody.tsx` routing first; ⋯ menu: Re-plan, Show plan.
- [ ] **1.14 Evidence drawer.** `InsightEvidenceDrawer.tsx` on `ui/Drawer`: purpose, rows with cited rows highlighted, `SqlDisclosure` or the metric binding (from `GET …/runs/{id}`).
- [ ] **1.15 Dialog.** `AskQuestionDialog.tsx` (+ Container): question (400), title, refresh (5 min / 15 min / 1 hour / manual), the board-variables note, Plan → streamed trace → first answer, Save, Cancel deletes. `Board.tsx` opens it after adding `blank_insight`.
- [ ] **1.16 Seed board (A15).** `POST /boards/questions` with the three cards and hand-written plans; Beacon "Add question examples" entry next to "Chart examples".
- [ ] **1.17 Tests.** Vitest: every card state, `isStale`, drawer highlights cited rows, dialog cancel deletes. `npm run typecheck`, `npm test`, `pytest`.

## Phase 2 — The data pack

- [ ] **2.1 Parameters.** `ct_config.parameters` (tenant, facility nullable, carrier nullable, key, value, unit, effective_from) with CRUD in ct-config, pushed to `ct_plan.parameter_values` on the budgets path (`app/budgets/sync.py` pattern), read through `ct_reporting.dv_parameter`. Keys as the spec. Decision 2.1a: `arrival_tolerance_min` as a parameter, or the source's own `tolerance_minutes_early/late` columns per booking?
- [ ] **2.2 Status views** (step 40, `tenant_id` first): `dv_open_assignment` (joins `dv_assignment` for `work_type`, since `dv_assignment_line` lacks it), `dv_shipment_due` (`header_sched_ship_time` parsed to a timestamp; door from the shipment header if catalogued, else omitted), `dv_receipt_due`, `dv_putaway_backlog` (from `dv_task`, `task_type_code = 'P'`, `is_open`). Breach flags as columns. Edit step 40 by anchoring on `^CREATE OR REPLACE VIEW`, `git diff --stat` after.
- [ ] **2.3 Measures and metrics** with facility / warehouse breakdowns and thresholds. Reuse what exists: `pick_rate`, `units_per_hour` (not new `kv_pick_rate`), `scratched_shippers` / `scratch_pct` (for `kv_scratched_lines`), `arrived_on_time_pct`. New: picks today per facility (`picks_shippers` needs a facility breakdown), `active_pickers`, `receipts_late_arrival`, `receipt_variance_pct`, `putaway_backlog_pallets`, `putaway_oldest_min`, `shipments_due`, `shipments_late`, `shipments_at_risk`, `on_time_ship_pct`.
- [ ] **2.4 Catalogue (A16).** Domains on the new views; glossary terms; one verified `AiQueryExample` per example question; `ai_catalog_bootstrap.py --only ct_reporting`.
- [ ] **2.5 Re-plan** the three example cards; update their hand-written plans in `POST /boards/questions`.

## Phase 3 — Operation

- [ ] **3.1 Run history** in the ⋯ menu (`GET …/runs`).
- [ ] **3.2 Daily auto re-plan** (one per card per day, on board open after a catalogue failure, A13); nightly cleanup to 30 runs per card in the existing nightly loop pattern.
- [ ] **3.3 Open in chat**: a chat session seeded with the card's question, last result and step summaries.
- [ ] **3.4 `create_insight_card`** assistant tool (write, offered to chat): creates the card and starts the planning run; the chat shows the card when the plan is saved.
- [ ] **3.5 Daily token cap per tenant**: a `Tenant.insight_daily_tokens` column (null = no cap), summed from `insight_runs.usage` for the tenant's day; over the cap, runs return the cached answer with a note.
- [ ] **3.6 `same_weekday_4w` baseline** in `compute_values` (`baseline`, `baseline_series`).

## Acceptance (the spec's, with these notes)

1–4, 6–10 as the spec. 4: the card is re-run with the on-screen facility (A5). 5: hide the table with a direct `UPDATE` (A17). 7: needs 0.2's thresholds, or a test metric with them. 10: themes calm / precise / soft (A14). 9 also asserts nothing was written to `atlas_chat_*`.

## Risks

- **Query cards stay unscoped by tenant** (A4 fixes this card only). Worth its own change before a second tenant.
- **One worker assumed** for the per-tenant cap and the nightly loop.
- **Thresholds are the product.** Without 0.2 the cards are correct but grey; Phase 2's measures without thresholds do not change that.
- **Data reach.** Most operational tables hold facility 1 only today, so "across all the DCs" answers about one DC until facilities 2 and 3 arrive in the other tables. Hourly pallet facts need the pallet audit feed (built 17 Oct, data until 17 Oct).
- **Cold Cloud.** An idle ClickHouse Cloud service takes over a minute to wake, longer than the 10 s step and 60 s run budgets (A11). The first open after an idle spell fails its steps; the card keeps its last answer and says so, and the next refresh succeeds. If that is too often, a wake-up `SELECT 1` before the steps, with its own 90 s budget, is a small addition.
- **Cost.** Planner runs are a few chat turns each; the analyst is one call per card per refresh per scope. 0.3 and 3.5 bound it.
