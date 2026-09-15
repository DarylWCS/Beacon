# Beacon Assistant — AI chat infrastructure for ct_ui — Design

**Status:** Draft (options reviewed, recommendation made; pending approval before an implementation plan)
**Date:** 2026-09-13
**Owner:** Daryl
**Related:**
- `2026-06-09-ct-ui-atlas-ops-design.md` — the Atlas Ops UI; §2 defers "real Claude LLM tool-calling behind the same endpoint", which this spec delivers
- `2026-06-28-metrics-serving-layer-design.md` — the `/values` engine (accumulator → ClickHouse SQL → formula) the assistant drives for chart cards
- `2026-06-28-dimensional-metrics-design.md` / `2026-06-28-metric-binding-editor-design.md` — `metric_binding` incl. `group_by`
- `2026-09-13-measures-and-lifecycles-in-clickhouse-design.md` — **lands concurrently**: retires `ct-accumulator`/`ct-entity`, makes measure `filter` real (`app/metrics/predicate.py`), extends the formula grammar. This design assumes it has landed.
- `2026-06-27-current-state-tables-design.md` — `_raw` / `_current` naming and the `FINAL` rule
- `2026-09-12-cdc-replica-feeds-design.md` — `ct_master.<t>_raw` / `<t>_current` replicas and the `v_*` / `vh_*` views
- `docs/architecture-containers.html` — container reference this adds to
- Summary page: `docs/ai-assistant-summary.html`

## 1. Goal

Replace the keyword matcher behind `POST /assistant/message` with a real assistant that:

1. **Builds cards from plain language** — KPI / line / bar / donut cards by creating or binding *metrics* through the existing semantic layer; table cards from a governed, read-only ClickHouse query.
2. **Answers operational questions** about the warehouse data ("how many picks did DC-West do yesterday?", "which planned receipts are booked for tomorrow?") with the query it ran shown to the user.
3. **Knows the data model and the vocabulary** — ClickHouse databases, table conventions, event types, master data, and the CSnx terms of art (PR, whse, cpy_cd, facl, trader, assignment, section, wave).
4. Exposes the same knowledge and tools to **other agents** (Claude Code, Claude Desktop) through an MCP server, without a second implementation.

Non-goals for this design are listed in §16.

## 2. Where we are today (verified 2026-09-13)

**UI (`ct_ui`).** `ChatDock` / `ChatPanel` / `useAssistant` post `{text, board_id}` to `/assistant/message` and expect `{trace[], reply, card?, chips?}`. The "reasoning trace" is animated on a 360 ms timer and the board update is delayed by that same timer. Each message is single-turn: no session id, no history. Only `**bold**` is rendered. Starter chips and the card library are the prototype's retail seed ("Revenue trend", "Top SKUs").

**Backend (`ct_api`).** `app/atlas/intent.py` is a deterministic phrase → library-key resolver that instantiates seeded cards from `app/atlas/seed.py`. Its docstring says it must not ship. `app/api/routes/atlas_assistant.py` is the only caller.

**Semantic layer.** Accumulators are **measures** (the table and API path keep the historical name), metrics are formulas over them, and cards bind to metrics via `metric_binding {metric_id, window, bucket, group_by?}`. `GET /api/v1/values` compiles them to ClickHouse SQL (`app/metrics/sql.py`), applies the measure's validated row filter (`app/metrics/predicate.py`), evaluates the formula (`app/metrics/formula.py` — arithmetic plus `IF`, `CLAMP`, `MIN`, `MAX`, `ABS`) and serves `value/delta/spark` or `groups`. **Nothing evaluates arbitrary SQL today**, and no card type has a stored-query data source.

**Config that already describes the domain** (`ct_config`, via the API):

| Source | Count | What it carries | What it lacks |
|---|---|---|---|
| `event_types` | 6 | name, one-line description, fields (name, type), current-table config | field descriptions; several numeric fields typed `string` (e.g. `Pick Qty`) |
| `accumulators` (measures) | 4 | type, `event_sources`, `group_by`, validated `filter`, `preaggregate` | descriptions |
| `metrics` | 6 | formula, unit, thresholds, tags | half are smoke-test leftovers |
| `batch_feeds` | 123 | table description, source→target column map, primary key, load mode | **zero** column descriptions; ~110 of 123 have not been run locally |

**ClickHouse** (`clickhouse` service, user `ct`):

| Database | Tables | Columns | Contents / conventions |
|---|---|---|---|
| `ct_events` | 9 | 142 | `<slug>_raw` = ReplacingMergeTree(ingested_at) ORDER BY event_id; `<slug>_current` = RMT(version) ORDER BY entity key; legacy `events`. **All event fields are `Nullable(String)`**, incl. quantities. Read with `FINAL`. |
| `ct_master` | 16 | 1,236 | CDC replica feeds: `<t>_raw` MergeTree history (`_commitseq`, `is_deleted`, `_captured_at`), `<t>_current` RMT(_commitseq); `v_<t>` (current, non-deleted) and `vh_<t>` (history) views hide `FINAL`/`is_deleted`. |
| `ct` | 6 | 210 | Scheduled batch tables (`scwt_plan_ship_*`, `scwt_parcel_type`), plain MergeTree. |
| `public` | 4 | 365 | Older `item_master_*` copies (candidates for cleanup). |

Two consequences for any SQL-generating assistant: it must know when `FINAL` (or a `v_*` view) is required, and it must cast `Nullable(String)` quantities with `toFloat64OrNull()`.

**Scale is growing, and the design is sized for the end state, not today.** 123 batch feeds are configured and roughly ten have landed; **120+ tables are expected in ClickHouse**, which at `ct_master`'s current average of ~77 columns per table means on the order of **8,000-10,000 columns**. Three design consequences, all reflected below:

1. **Columns never go in the prompt.** The hot layer carries a table *index* only (§6c); column detail always arrives through `describe_table`. At 10,000 columns this stops being an optimisation and becomes the only workable shape.
2. **`search_catalog` is the primary entry point, not a fallback.** With 120 tables a model cannot reliably eyeball an index, so ranking quality is a first-class concern and gets its own eval cases.
3. **The catalog needs a `domain`** (inbound, outbound, inventory, master, labour, transport, ...) so the index can be grouped for the reader and `search_catalog` can be filtered. A flat 120-line list is worse than six grouped lists of twenty.

**Latent defect worth fixing first.** `Perform a Pick.Pick Qty` is typed `string`, so `pick_qty` is `Nullable(String)` in `_raw`; the `pick_qty` SUM accumulator will fail in ClickHouse (`sum` over String). The assistant will hit the same wall. Retyping the field is a config change plus a `_raw` column migration — flagged, not solved here.

## 3. Options considered

### 3a. How the model learns the data model ("grounding")

| # | Approach | Pros | Cons | Decision |
|---|---|---|---|---|
| A | **Static catalog in the system prompt**, prompt-cached | Simplest; deterministic; near-free once cached; no infra | ~1,950 columns is noise that lowers accuracy and goes stale; no per-question focus | **Adopt for a small "hot" layer only** (§6c): glossary, conventions, event types, metrics, verified examples ≈ 6–10K tokens |
| B | **Vector RAG** over DDL + docs (embeddings in pgvector or ClickHouse vector functions) | Standard pattern; scales to large prose corpora | Embedding similarity is weak on identifiers like `cpy_cd`, `dly_seq`; needs a third-party embedding model (Anthropic has none), chunking, re-index jobs, a similarity threshold to tune; we have almost no prose to retrieve | **Defer.** Revisit when a real document corpus exists (process docs, runbooks). Keep the catalog tables (§6) embedding-ready (a `search_text` column) so this is additive later |
| C | **Tool-based retrieval** — the model calls `search_catalog`, `describe_table`, `sample_values`, `find_examples`, `run_sql` and iterates on errors | Precise; uses live metadata; self-corrects from real ClickHouse errors; no new infra; the industry's current default for text-to-SQL agents | More round trips → latency; must be streamed and parallelised; needs guardrails on `run_sql` | **Adopt as the core** |
| D | **Semantic-layer first** — the model creates/binds *metrics* for chart cards instead of writing SQL | Correctness guaranteed by the existing engine; definitions are reusable and governed; matches the repo's stated architecture | Only expresses what measures can: one dimension per card, and `RATE` still raises (`filter` is enforced as of the measures slice) | **Adopt as the card-building path.** SQL is used only for table cards and free-form questions |

**Rationale.** The knowledge the model needs is overwhelmingly *structured* metadata already held in `ct_config` and `system.columns`. The three levers with the best-evidenced accuracy gains in text-to-SQL are column descriptions, curated few-shot examples, and a run→fix loop — none of which need a vector store. Hybrid A+C+D is what "agentic RAG" means in practice.

### 3b. How the tools are packaged (the MCP question)

| # | Approach | Pros | Cons | Decision |
|---|---|---|---|---|
| i | **In-process tools** in `ct-api` via the Anthropic Python SDK tool runner | Lowest latency; shares the ClickHouse client, metrics engine, SQLAlchemy models already in `ct_api` | Tools usable only by the chat | **Adopt for the chat path** |
| ii | **Separate `ct-mcp` container** implementing the tools | Reusable by Claude Code / Desktop / other agents | Second implementation of DB access, or a chatty HTTP hop back to `ct-api` for every call; another container | Rejected as *the* implementation |
| iii | **Anthropic server-side MCP connector** (`mcp_servers=` on the Messages API) | No client loop for MCP tools | Requires a publicly reachable, authenticated MCP URL; our services are on a private compose network | Rejected for this deployment |
| iv | **FastMCP app mounted inside `ct-api`** at `/mcp` (streamable HTTP), wrapping the *same* tool functions as (i) | One implementation, two entry points; no new container; Claude Code adds it with one command | Couples MCP lifecycle to `ct-api`; needs an auth token before exposure beyond localhost | **Adopt** |

### 3d. Which model provider

Requested 2026-09-13: the provider and its properties must be **configurable** — Anthropic, Gemini, OpenAI, and OpenAI-compatible endpoints (LM Studio, Ollama, vLLM) for open-source models.

| # | Approach | Pros | Cons | Decision |
|---|---|---|---|---|
| i | **Anthropic only**, as originally specced | Simplest; full use of prompt caching, adaptive thinking, server-side fallbacks, strict tools | No self-hosting, no cost escape hatch, no air-gapped option | Rejected — the requirement is explicit |
| ii | **A third-party gateway** (LiteLLM, OpenRouter) in front of one client | One API for many providers; provider list maintained by someone else | Another service to run; lowest-common-denominator features; an extra hop for every token; provider-specific behaviour leaks through anyway | Rejected for now — reconsider if the provider list grows past three |
| iii | **A thin `Provider` protocol in `app/ai/providers/`** with three implementations: Anthropic, OpenAI-compatible (covers OpenAI, LM Studio, Ollama, vLLM — they all speak `/v1/chat/completions` with `tools`), and Gemini | No new service; tools defined once and adapted per provider; each provider can use its own strengths; a capability struct lets the agent degrade rather than break | Real work: three client paths, three tool-schema adaptations, three streaming shapes; features that do not port must degrade explicitly | **Adopt the protocol; implement Anthropic only for now** (decided 2026-09-13). The other two are Phase 6 of the plan — the seam is built and tested from day one, the implementations wait until the assistant works end to end |

**Two things to be honest about, recorded here so nobody is surprised later.**

- **Feature parity is not achievable, only graceful degradation.** Explicit prompt-cache breakpoints, adaptive thinking, and server-side refusal fallbacks are Anthropic-specific. OpenAI caches prefixes automatically (so the byte-stable prompt work in §6c still pays off), Gemini has explicit context caching with different semantics and minimums, and a local model has none. The agent reads a `Capabilities` struct and adjusts; it never assumes a feature is present.
- **Quality will differ sharply, and a local open-source model is the hardest case.** Picking the right 3 tables out of 120+, then composing correct ClickHouse with `FINAL` and casts over multiple tool round-trips, is at the top of what current models do well. A small local model through LM Studio will struggle, and the honest position is that it is a **configurable experiment gated on the eval set (§15), not a supported path**. This is precisely what the eval exists to settle — run it per provider and read the numbers rather than arguing about them.

### 3c. Where conversation state lives

| Option | Verdict |
|---|---|
| Postgres `ct_config` (`atlas_chat_sessions`, `atlas_chat_messages`) | **Adopt.** Durable, auditable, survives reload, shows history in the UI, same DB the boards live in |
| Redis | Optional: per-user rate limit, in-flight cancel flag, 60 s cache of `describe_table`. Not required for phase 1 |
| Client-only (localStorage) | Rejected — no audit, no cross-device, and the server must replay history anyway |

## 4. Decisions (approved for planning)

| Decision | Choice |
|---|---|
| Grounding | Hot catalog in cached system prompt + tool-based retrieval + semantic-layer card building; vector RAG deferred |
| Card building | Chart cards via `create_accumulator` / `create_metric` / `bind_card` (the `/values` engine). Table cards via a stored, validated read-only SQL (`query_binding`) |
| Tool packaging | One Python package `ct_api/app/ai/`; called in-process by the chat; exposed via FastMCP at `/mcp` |
| Model | **Default** `claude-opus-5`: adaptive thinking, `output_config.effort="medium"` for chat turns, streaming, prompt caching on `tools`+`system`, `strict: true` on card-shaped tools, server-side `fallbacks: "default"` (beta `server-side-fallback-2026-07-01`) so a safety refusal degrades to a reply rather than a failed turn |
| Provider | **Configurable** via a `Provider` protocol (§3d, §8d) — Anthropic, OpenAI-compatible (OpenAI / LM Studio / Ollama / vLLM), Gemini. Selected and tuned at runtime from `ct_config`; **API keys stay in env**, the DB row names the variable. Anthropic is the default and the only path with full feature use |
| Catalog scale | Sized for **120+ tables / ~10,000 columns**: table index in the prompt, columns only via `describe_table`, a `domain` on every table for grouping and filtering |
| ClickHouse access | New read-only user `ct_ai` with hard limits (§9); SQL validator in front of it |
| Catalog home | New tables in `ct_config`, edited in the Config UI, bootstrapped from `system.columns` + `batch_feeds` + `event_types` |
| Conversation state | Postgres, append-only message log per session |
| Transport | Keep `POST /assistant/message` (non-streaming, same envelope). Add `POST /assistant/stream` (SSE) as the UI's primary path |
| Writes | Card/metric creation is reversible → no confirmation gate. Form cards that write back to DB2 are **out of scope** and, when they come, are gated |

## 5. Architecture & data flow

```
ct_ui ChatPanel ──POST /assistant/stream (SSE)──▶ ct-api
                                                    │
                                                    │  app/ai/agent.py — Anthropic SDK tool runner
                                                    │  model claude-opus-5 · streaming · cached prefix
                                                    │
                        ┌───────────────────────────┼─────────────────────────────┐
                        ▼                           ▼                             ▼
             app/ai/tools/catalog.py      app/ai/tools/metrics.py       app/ai/tools/sql.py
             search_catalog               list_metrics / list_accumulators   run_sql (validated)
             describe_table               create_accumulator / create_metric create_table_card
             sample_values                preview_metric (→ /values engine)
             find_examples                bind_card / list_board_cards
                        │                           │                             │
                        ▼                           ▼                             ▼
             Postgres ct_config           Postgres ct_config              ClickHouse (user ct_ai,
             ai_catalog_* · ai_glossary   metrics · accumulators ·        readonly, capped) +
             ai_query_examples            atlas_cards                     system.columns
                                                    │
                                    Postgres ct_config: atlas_chat_sessions / _messages
                                    Redis (optional): rate limit · cancel · describe cache

ct-api /mcp  (FastMCP, streamable HTTP) ── same tool functions ──▶ Claude Code / Claude Desktop
```

**One turn, end to end.**

1. UI opens an SSE stream with `{session_id?, board_id, text}`. Server loads the session's message log (or creates a session), appends the user turn.
2. `agent.run_turn()` builds the request: cached `tools` + cached `system` (hot catalog §6c, rules §8b, board context) + message history; starts a streaming tool-runner loop.
3. Each `tool_use` block is executed by the matching function in `app/ai/tools/`. The server emits an SSE `step` event with a human label ("Looked up **Perform a Pick**", "Ran query · 0.4 s · 312 rows") when the call starts and completes. Parallel tool calls execute concurrently and return as one user message.
4. Text deltas stream as `text` events. When a card-creating tool succeeds the server emits a `card` event carrying the persisted `CardResponse`. When `run_sql` runs, a `sql` event carries the statement and row count for the UI's "Show query" disclosure.
5. On `end_turn` the server persists the assistant content blocks (including `tool_use` / `tool_result`, verbatim, append-only), emits `done`, and returns usage for logging.
6. Errors are typed: `refusal` (stop_reason, after fallback), `timeout`, `clickhouse_error`, `validation_error`, `rate_limited`. The UI shows a specific message for each rather than today's generic string.

## 6. The semantic catalog (`ct_config`)

The catalog is what the model reads. It is configuration, so it lives in `ct_config`, is editable in the Config UI, and is versioned by `updated_at`.

### 6a. Tables

```
ai_catalog_tables
  id uuid pk, database text, table text, kind text            -- 'event_raw' | 'event_current' | 'master_raw' | 'master_current' | 'master_view' | 'batch' | 'other'
  display_name text, description text, business_process text -- prose the model reads
  grain text                                                  -- "one row per pick event", "one row per task (latest)"
  needs_final bool, preferred_view text                       -- e.g. ct_master.v_scwt_task
  entity_key jsonb, time_column text                          -- for windows/ordering
  source_ref text                                             -- 'event_type:<id>' | 'batch_feed:<id>' | null
  domain text                                                 -- inbound | outbound | inventory | master | labour | transport | finance | other
  tags text[], hidden bool default false                      -- hidden: exclude from search and from the index
  search_text tsvector (generated)                            -- Postgres FTS today; embedding column later
  updated_at, updated_by

ai_catalog_columns
  id uuid pk, table_id fk, name text, ch_type text
  description text, unit text, role text                      -- 'dimension' | 'measure' | 'key' | 'time' | 'meta'
  cast_hint text                                              -- e.g. toFloat64OrNull(pick_qty)
  low_cardinality bool, sample_values jsonb, valid_values_ref text  -- SCCT_VALIDVALDSC field/table when known
  fk_table_id fk null, fk_column text null                    -- join hints
  search_text tsvector (generated)

ai_glossary
  term text pk, expansion text, definition text, see_also text[]   -- "PR" → "Planned Receipt", "whse" → warehouse …

ai_query_examples
  id uuid pk, question text, sql text, card_type text null, notes text
  verified bool, verified_at, verified_by, last_run_ok bool, tags text[]
  search_text tsvector (generated)

atlas_chat_sessions   (id uuid pk, owner text, board_id fk null, title text, created_at, last_activity_at)
atlas_chat_messages   (id bigserial pk, session_id fk, seq int, role text, content jsonb, usage jsonb null, created_at)
                      -- content = the exact Anthropic content-block array; append-only; UNIQUE(session_id, seq)
```

Migration: Alembic file for record + idempotent direct DDL, following the repo convention noted in `CLAUDE.md`.

### 6b. Bootstrap (script `scripts/ai_catalog_bootstrap.py`)

1. Read `system.tables` / `system.columns` for `ct`, `ct_events`, `ct_master` (skip `public` → `hidden=true`). Only tables that **exist locally** are catalogued so the model is never told about the ~110 unrun feeds.
2. Join to `batch_feeds` (by `target_table`) for table descriptions and primary keys, and to `event_types` (by slug) for descriptions, field names, `current_entity_key`.
3. Derive `kind`, `needs_final`, `preferred_view` from engine + naming (`_raw`/`_current`/`v_`/`vh_`), `time_column` from `timestamp` / `_captured_at` / `maint_date`, `cast_hint` for `Nullable(String)` fields whose event-type field or name suggests a quantity.
4. Sample low-cardinality columns (`uniq() <= 50`) and store `sample_values`.
5. **Draft descriptions with the model**, batch, one table per request, prompt = DDL + feed description + event-type description + glossary; write them with `verified=false` for review in the Config UI. Reviewed rows flip to verified.
6. Seed `ai_glossary` from a hand-written YAML (`ct_api/app/ai/seed/glossary.yaml`) — the CSnx vocabulary is human knowledge, not derivable.
7. Idempotent: re-runs add new tables/columns and never overwrite a human-edited description.

### 6c. The hot layer (system prompt, cached)

Rendered from the catalog on a 5-minute TTL and byte-stable between renders (sorted keys, no timestamps) so the cache prefix holds:

- ClickHouse conventions (databases, `_raw`/`_current`/`v_*`, `FINAL`, `toStartOfInterval`, `argMax`, `uniqExact`, `WITH FILL`, `toFloat64OrNull`, timezone of `timestamp`)
- The glossary (~40 terms)
- The 6 event types with fields and `cast_hint`s; the metrics and accumulators (ids, formulas, sources)
- Table index: one terse line per catalogued table (`db.table — grain`), **grouped under `domain` headings**. At 120+ tables this is ~2K tokens and is the single most valuable thing in the prompt: it is how the model knows what exists at all. Hidden tables are excluded.
- 15–25 verified examples (question → SQL), tagged by intent
- Board context is appended **after** the cache breakpoint: board name, existing cards (titles, types, bindings) so "make that a bar chart" resolves

Budget: ≈ 8–14K tokens at 120 tables, of which the index is ~2K. **Full column detail is never in the prompt** — at ~10,000 columns it could not be, and it arrives via `describe_table` instead. If the index alone ever exceeds ~4K tokens, drop the per-table grain line for low-traffic domains before dropping tables from the index: knowing a table exists matters more than knowing its grain.

## 7. Tool surface (`ct_api/app/ai/tools/`)

All tools are plain typed Python functions (`@beta_tool` for the runner; the same functions registered on FastMCP). Names, arguments and behaviours:

| Tool | Args | Returns / behaviour |
|---|---|---|
| `search_catalog` | `query`, `kind?` (`table`/`column`/`term`/`example`), `limit=10` | Postgres FTS over `ai_catalog_*`, `ai_glossary`, `ai_query_examples`; ranked hits with one-line context |
| `describe_table` | `database`, `table` | Columns (name, type, role, description, `cast_hint`, samples for low-card), engine, `needs_final`, `preferred_view`, `entity_key`, `time_column`, row count, min/max of `time_column` |
| `sample_values` | `database`, `table`, `column`, `limit=20` | Distinct values with counts over the last 30 days (guarded by `run_sql` limits) |
| `find_examples` | `question`, `limit=5` | Verified examples nearest by FTS rank |
| `list_metrics` / `list_accumulators` | — | Ids, display names, formulas, sources, `group_by` |
| `create_accumulator` | `id`, `type`, `event_sources[]`, `group_by[]`, `filter`, `description` | Validates event type + field exist, the field is numeric-castable for SUM/AVG, and `filter` parses against the shared fields (`predicate.validate`); rejects `RATE`. Creates via the existing service layer |
| `create_metric` | `id`, `display_name`, `formula`, `unit`, `description`, `good?` | Validates formula with `formula.referenced_accumulator_ids`; creates |
| `preview_metric` | `metric_id`, `window`, `bucket`, `group_by?` | Runs the `/values` engine; returns the payload so the model can sanity-check before binding |
| `bind_card` | `board_id`, `type` (kpi/line/bar/donut), `title`, `metric_binding` | Creates the card via `_card_from_spec` + `metric_binding` (same path as the Connect dialog); returns `CardResponse`. `strict: true` |
| `run_sql` | `sql`, `purpose` | §9 validator → `ct_ai` user → rows (≤ 200) + columns + elapsed + the final SQL actually run (LIMIT injected). ClickHouse errors are returned as `is_error` tool results so the model can fix and retry (max 3 per turn) |
| `create_table_card` | `board_id`, `title`, `subtitle?`, `sql`, `columns[]` (`k`, `label`, `align?`, `mono?`) | Validates SQL exactly like `run_sql`, executes once, stores `query_binding {sql, columns, refresh_s}` on the card; returns `CardResponse`. `strict: true` |
| `list_board_cards` | `board_id` | Titles, types, bindings — context for follow-ups |

**New card data source.** `atlas_cards` gains `query_binding JSON` (nullable), mirroring `metric_binding`. A new endpoint `GET /api/v1/cards/{id}/query` executes the stored SQL through the same validator/user and returns `TableData`. `TableCardLive` (mirroring `KpiCardLive`) renders it; `CardBody` routes bound `table` cards to it, replacing the "coming soon" state.

## 8. Agent loop & model configuration

### 8a. Request shape (Python SDK)

- `client.beta.messages.tool_runner(...)` with `model="claude-opus-5"`, `max_tokens=16000`, `output_config={"effort": "medium"}`, `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`.
- Thinking: leave adaptive (default on Opus 5). Do **not** disable it — the skill notes tool calls can leak into text when disabled.
- `cache_control: {"type": "ephemeral"}` on the last tool definition and on the hot-layer system block; board context and the user turn follow the breakpoint.
- Streaming via `client.beta.messages.stream` inside the loop so SSE deltas flow; parallel `tool_use` blocks executed with `asyncio.gather` and returned as **one** user message.
- Effort is per-route: `low` for `search_catalog`-only questions is a later tuning; start at `medium` everywhere and measure.
- Every turn logs `usage` (input, cache_read, output) to `atlas_chat_messages.usage`; a zero `cache_read_input_tokens` on the second turn of a session is a bug (silent invalidator).

### 8b. System rules (in the cached prefix)

- Prefer the semantic layer: for a KPI/trend/breakdown, reuse an existing metric; else create accumulator → metric → `preview_metric` → `bind_card`. Never write SQL for a chart card.
- For a table or a question, `describe_table` before `run_sql`; read `_current`/`v_*` for state, `_raw`/`vh_*` for history; always `FINAL` on RMT tables unless the `preferred_view` is used; cast quantities per `cast_hint`; bound every query by `time_column`.
- Ask one clarifying question (returned as `chips`) only when the request is ambiguous between materially different cards; otherwise pick the most likely reading and say what you assumed.
- Reply in one or two sentences; the card is the deliverable. Say which table(s) the number came from.
- Never claim a card was added unless the tool returned a card id.

### 8d. Provider abstraction

`app/ai/providers/` holds a protocol and three implementations. The agent loop (§8a) is written against the protocol and **never imports a vendor SDK directly**.

```python
class Capabilities(TypedDict):
    prompt_caching: bool      # explicit cache breakpoints honoured
    thinking: bool            # a reasoning mode exists and can be surfaced
    parallel_tools: bool      # multiple tool calls per assistant turn
    strict_tools: bool        # schema-valid arguments guaranteed
    server_fallbacks: bool    # refusal degrades server-side
    max_context: int

class Provider(Protocol):
    name: str
    capabilities: Capabilities
    async def stream_turn(self, *, system: str, messages: list[Msg],
                          tools: list[ToolDef], effort: str) -> AsyncIterator[ProviderEvent]: ...
```

`ProviderEvent` is the neutral union the agent already emits to SSE: `text_delta`, `thinking_delta`, `tool_call`, `turn_end(stop_reason, usage)`. Each implementation adapts in both directions:

| | Anthropic | OpenAI-compatible | Gemini |
|---|---|---|---|
| Client | `anthropic` SDK, `client.beta.messages.stream` | `openai` SDK against a configurable `base_url` — covers OpenAI, LM Studio, Ollama, vLLM | `google-genai` SDK |
| Tool schema | `{name, description, input_schema, strict}` | `{type:"function", function:{name, description, parameters, strict}}` | `FunctionDeclaration` — **note it rejects some JSON Schema keywords**, so the neutral schema is down-converted |
| Tool results | `tool_result` blocks in one user message | one `role:"tool"` message **per call** | `functionResponse` parts |
| Caching | explicit `cache_control` breakpoints | automatic prefix caching — the byte-stable prompt still pays off | explicit context caching, different minimums; skip in v1 |
| Reasoning | adaptive thinking, `display:"summarized"` | `reasoning_effort` where supported, else nothing | thinking config where supported |
| Refusal | `stop_reason:"refusal"` + server fallbacks | a normal finish; detected from content | safety ratings on the response |

**Degradation rules, enforced in the agent rather than per provider:** no `prompt_caching` means the prompt is still rendered byte-stably and the cache_control markers are simply not sent. No `strict_tools` means every tool argument is validated against its JSON Schema server-side before the tool runs, and a mismatch returns an `is_error` tool result the model can correct. No `parallel_tools` means one call per round and more rounds, so `ai_max_tool_rounds` is raised for that provider. No `server_fallbacks` means a refusal surfaces as `error.kind = "refusal"` with no retry.

**Configuration lives in `ct_config`** (`ai_providers`: `id`, `kind`, `model`, `base_url`, `api_key_env`, `effort`, `max_tool_rounds`, `capabilities_override`, `enabled`, `is_default`) and is edited in the Config UI, so switching provider is not a redeploy. **Secrets never go in the database** — `api_key_env` names an environment variable and the value is read from the process environment.

### 8c. Response envelope

`POST /assistant/message` keeps `{trace[], reply, card?, chips?}`: `trace` is now the list of real step labels. `POST /assistant/stream` emits SSE events: `session {id}`, `step {id, label, status}`, `text {delta}`, `sql {sql, rows, ms}`, `card {card}`, `chips {chips[]}`, `done {usage}`, `error {kind, message}`.

## 9. SQL guardrails

**ClickHouse user `ct_ai`** (`clickhouse/users.d/ct-ai-user.xml`): `readonly=1`, grants `SELECT` on `ct`, `ct_events`, `ct_master` and `system.tables/columns/parts` only (no `public`, no `system.query_log`); profile `max_execution_time=15`, `max_result_rows=10000` (`result_overflow_mode=break`), `max_memory_usage=2G`, `max_rows_to_read=500M`, `max_bytes_to_read=20G`, `max_concurrent_queries_for_user=4`; quota per hour on queries and read bytes. `ct-api` gets `CLICKHOUSE_AI_USER/PASSWORD` env vars hardcoded to the local service like the existing block.

**Validator** (`app/ai/sql_guard.py`, pure, unit-tested): single statement; must start with `SELECT` or `WITH`; reject `INSERT/ALTER/DROP/CREATE/TRUNCATE/RENAME/SYSTEM/KILL/OPTIMIZE/SET/GRANT`, `INTO OUTFILE`, `FORMAT`, `SETTINGS`, table functions (`url(`, `file(`, `s3(`, `remote(`, `mysql(`, `postgresql(`, `jdbc(`, `executable(`), `system.` except the allowlist; every referenced table must exist in the catalog and not be `hidden`; inject `LIMIT 200` when absent and lower a higher LIMIT; run `EXPLAIN SYNTAX` first and refuse if it fails. Defence in depth: the validator is the first line, the read-only user is the second.

**Transparency.** Every executed statement is returned to the UI (`sql` event) and stored in the message log; `system.query_log` (queried by an admin user, not `ct_ai`) is the audit trail.

## 10. API changes (`ct_api`)

- `POST /api/v1/assistant/message` — unchanged contract; internals call `agent.run_turn(stream=False)`.
- `POST /api/v1/assistant/stream` — SSE (`text/event-stream`), body `{session_id?, board_id, text}`.
- `GET /api/v1/assistant/sessions?board_id=` / `GET /api/v1/assistant/sessions/{id}` — history for the panel on reload.
- `DELETE /api/v1/assistant/sessions/{id}` — user clears a conversation.
- `GET /api/v1/cards/{id}/query` — executes a `query_binding` (§7).
- `GET/PUT /api/v1/ai/catalog/...`, `/ai/glossary`, `/ai/examples` — CRUD for the Config UI; `POST /api/v1/ai/examples/{id}/verify` re-runs and flags.
- `/mcp` — FastMCP streamable-HTTP app mounted on the FastAPI instance, bearer-token protected (`AI_MCP_TOKEN` env), localhost-only in compose until auth lands.
- New settings: `ANTHROPIC_API_KEY` (from `.env`), `AI_MODEL` (default `claude-opus-5`), `AI_EFFORT` (default `medium`), `AI_MAX_TOOL_ROUNDS` (default 12), `AI_SQL_ROW_LIMIT` (200).

## 11. UI changes (`ct_ui`)

- `useAssistant`: hold `session_id` (per board, persisted server-side, remembered in Zustand); consume SSE via `fetch` + `ReadableStream`; remove the timer-driven trace and the timer-coupled board update — apply the `card` event to the boards query immediately and keep the one-time `_new` badge.
- `ChatPanel`: render `step` events live (existing `ThinkingSteps` look, real data); stream `text`; render markdown (bold, lists, inline code, tables) via a small renderer — no heavy dependency; add a **Show query** disclosure under assistant messages that carry `sql`; keep `chips`.
- Error states per `error.kind`, including a distinct message for a safety refusal.
- Starter chips generated from live metrics and catalog (`GET /assistant/suggestions?board_id=`), not the retail seed.
- `TableCardLive` + `CardBody` routing for `query_binding` (§7); table card menu gets **Show query** and **Refresh**.
- Chat history loads on panel open; **New conversation** action.

## 12. MCP server

`ct_api/app/ai/mcp.py` registers the §7 functions on a FastMCP instance and mounts it at `/mcp`. Claude Code usage:

```bash
claude mcp add --transport http ct-beacon http://localhost:8001/mcp --header "Authorization: Bearer $AI_MCP_TOKEN"
```

The MCP surface exposes the read tools plus `create_*`/`bind_card`; write tools are omitted when the token is a read-only token (two tokens, `AI_MCP_TOKEN_RO` / `AI_MCP_TOKEN_RW`). No separate container; if `ct-api` ever needs isolating from agent traffic, the same module runs standalone under `uvicorn` as a `ct-mcp` service with no code change.

## 13. Roles of ClickHouse and Redis

- **ClickHouse**: the query target (via `ct_ai`) and the metadata source (`system.columns`) for the bootstrap and `describe_table`. Not the catalog store: descriptions are config, edited by people, and belong beside `event_types` and `batch_feeds` in Postgres. Vector search in ClickHouse stays a later option for `ai_query_examples` if FTS proves insufficient.
- **Redis**: optional in phase 1. Phase 3 uses it for a per-owner token bucket (`ct.ai.rate:<owner>`), an in-flight cancel flag the SSE handler polls (`ct.ai.cancel:<session>`), and a 60 s cache of `describe_table` payloads. Nothing durable goes in Redis.

## 14. Build order (each step independently reviewable)

1. **Foundations.** `ct_ai` ClickHouse user + profile; `sql_guard.py` with tests; `ai_catalog_*`, `ai_glossary`, `ai_query_examples`, `atlas_chat_*` tables; bootstrap script (without model-drafted descriptions); glossary YAML; 25–40 evaluation questions with expected SQL/values (`ct_api/tests/ai/eval.yaml`). Fix the `Pick Qty` typing so the flagship metric works.
2. **Tools + non-streaming agent.** `app/ai/tools/*`, `agent.py`, replace `resolve_intent` behind the unchanged `/assistant/message`. Chart cards through the semantic layer; table cards through `query_binding` + `/cards/{id}/query` + `TableCardLive`. Run the eval; record the baseline.
3. **Streaming UI.** `/assistant/stream`, sessions, `useAssistant` rewrite, live steps, markdown, Show query, error kinds, generated starter chips.
4. **MCP.** `/mcp` mount + tokens; verify from Claude Code against the same eval questions.
5. **Catalog quality.** Model-drafted column descriptions for review; `SCCT_VALIDVALDSC`-backed valid values; Config UI pages for catalog/glossary/examples; example verification job. Re-run eval; tune `effort` per route from measured usage.

## 15. Testing & evaluation

- **Pure units**: `sql_guard` (accept/reject matrix, LIMIT injection, allowlist), catalog renderer (byte-stable output), example ranking, `create_*` validators.
- **Endpoint tests** with a fake Anthropic client that replays recorded tool-call sequences (mirrors the existing fake-ClickHouse style in `values` tests): card created, envelope shape, SSE ordering, error kinds, append-only persistence.
- **Eval set** (`tests/ai/eval.yaml`): question → expected `{card_type, tables_used, sql_or_metric, value±tolerance}`; a runner scores tables-used precision, execution success, value match, card-type match, turns, tokens, latency, and writes a report. Gate: no regression on merge to `main`; target ≥ 85 % value match on the warehouse questions before phase 5.
- **Manual**: the five starter prompts on a seeded board; a follow-up ("make that a bar chart by warehouse"); a refusal-path check; a `run_sql` attempt at `system.query_log` (must be rejected by both layers).

## 16. Out of scope (this design)

- Form cards / any write-back to DB2 (needs auth, confirmation UX, and an audit trail).
- Vector RAG / embeddings; Snowflake or Postgres-targeted feeds as query sources.
- Multi-user auth (single owner `Maya Okafor` as today; `owner` columns present for later).
- Alerts generated by the assistant; scheduled digests (Managed Agents scheduled deployments are the natural fit later).
- `RATE` measure semantics (still raises in `app/metrics/sql.py`); the assistant refuses to create one.
- Measure pre-aggregation (`accumulators.preaggregate` exists but nothing acts on it).

## 17. Decisions and open items

**Decided 2026-09-13:**

- **Mistyped event fields — retype and drop/recreate.** `Pick Qty` and `Picked Weight` become numeric; `arrive_date_time` and `schd_date_time` become dates. Every `ct_events` table holds 0 rows, so there is no migration and no backfill. Plan Task 5.
- **`public` is dropped, not hidden.** It must be preceded by repointing the nine feeds whose `target_schema` is `public` — `ct_batch/sinks/clickhouse.py` resolves the target database from `target_schema`, not `target_config.database`, so dropping first would simply see it recreated. Plan Task 5b.
- **`/mcp` authenticates with OAuth against Azure Entra ID**, matching the rest of the stack's direction. The verifier is pluggable, with a static-bearer mode for local development only, and `/mcp` is not mounted at all when auth is unconfigured. Plan Task 16.

**Still open:**

- **Cost ceiling per user per day** (Redis token bucket). To be set once phase 2 records real usage — the eval run gives the first cost-per-question figure to base it on.
- **Which non-Anthropic providers are actually supported**, as opposed to merely configurable. Decide from eval scores per provider (§15), not in advance. The likely outcome is Anthropic supported, OpenAI viable, a large local model usable for catalog questions but not for card building.
- **When to revisit vector RAG.** Deferred at 120 tables because embedding similarity is weak on identifiers, and that does not improve with scale. Revisit if `search_catalog` recall on the eval falls below ~80%, or when a prose corpus (runbooks, process docs) exists. The `search_text` column is the hook.
- **Where the catalog review pages live** — Config UI (admin audience, sits beside event types and batch feeds) or `ct_ui` (manager audience, the people who know what a column means). Affects Phase 5 only; the API is the same either way.
- **`ct_warehouse`** — two feeds target a ClickHouse database that does not exist. Create it, or repoint them at `ct_master`. Plan Task 5b Step 2.
