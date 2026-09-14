# Beacon Assistant Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. Steps give signatures, SQL and the code for the parts that are easy to get subtly wrong (the SQL validator, the cache-stable prompt renderer, the SSE contract, the tool-runner loop); routine wiring is described rather than spelled out.

**Goal:** Replace the keyword matcher behind `POST /assistant/message` with a Claude agent that builds real cards and answers real questions over the warehouse data. Chart cards are created through the existing metrics engine; table cards and free-form questions go through a validated, read-only ClickHouse query. The same tool package is mounted as an MCP endpoint so Claude Code can use it.

**Architecture:** One tool package (`ct_api/app/ai/`) with two front doors — an in-process agent loop for the chat (SSE) and a FastMCP app at `/mcp`. The model reads a small cached "hot catalog" rendered from Postgres and pulls detail on demand through tools. The provider is pluggable behind a protocol (Anthropic / OpenAI-compatible / Gemini). Every ClickHouse query passes a pure validator and then a capped read-only user. Conversation history is append-only in `ct_config`.

**Tech Stack:** Python 3.12, `anthropic` SDK behind a provider protocol, FastAPI/SQLAlchemy async (ct-api), clickhouse-connect, FastMCP, React 19 + TanStack Query (ct_ui), Docker Compose, pytest.

**Scope decision 2026-09-13: Claude only for now.** The `Provider` protocol and the neutral tool schema are still built (they cost little and are what make the loop testable without a network), but **only `anthropic_p.py` is implemented**. OpenAI-compatible and Gemini move to Phase 6, to be picked up once the assistant works end to end. Nothing in Phases 1-5 should assume a second provider exists; nothing should make adding one hard either.

**Sized for the end state:** 123 batch feeds are configured and ~10 have landed; plan for **120+ ClickHouse tables and ~10,000 columns**. Every catalog task below is written for that number, not today's ~35 tables.

**Spec:** `docs/superpowers/specs/2026-09-13-ai-assistant-design.md`
**Summary:** `docs/ai-assistant-summary.html`

**Prerequisites (outside this plan):**
- `ANTHROPIC_API_KEY` in the repo-root `.env`. Confirm with `ant auth status` or a one-line `messages.create` smoke test before Task 8.
- The `clickhouse` and `postgres` compose services running with the current seed.
- **The measures slice has landed** (`2026-09-13-measures-and-lifecycles-in-clickhouse.md`): `ct-accumulator`/`ct-entity` retired, `app/metrics/predicate.py` enforcing measure filters, the extended formula grammar, and migration `003`. Several tasks below depend on it; check `git log` before starting.

---

## Conventions this plan follows

Three repo conventions that the steps below depend on:

1. **Alembic is recorded, not run.** Per `CLAUDE.md`, schema changes land as idempotent DDL in the `ct_api/app/main.py` lifespan *and* as an Alembic file for the record. Both, every time.
2. **Tests run on SQLite.** `ct_api/tests/conftest.py` builds an in-memory SQLite database from a *subset* of `Base.metadata` — anything using `postgresql.ARRAY` is excluded because it cannot compile. **Every new model in this plan uses `JSON` for lists and `Text` for search, never `ARRAY` and never `TSVECTOR`**, so the new tables can join the test subset. Postgres-only objects (indexes) are created in the lifespan, not in the model.
3. **Externals are injected as FastAPI dependencies** so tests override them — `get_ch_query` is the existing pattern (`app/clickhouse.py`). The Anthropic client and the AI ClickHouse query function follow it exactly.

---

## File Map

### New directories

| Directory | Purpose |
|---|---|
| `ct_api/app/ai/` | The agent, the prompt renderer, the SQL guard, the tool package |
| `ct_api/app/ai/tools/` | One module per tool group: `catalog`, `metrics`, `sql` |
| `ct_api/app/ai/seed/` | Hand-written glossary and starter query examples (YAML) |
| `ct_api/tests/ai/` | pytest for everything in `app/ai/` |

### New files

| File | Responsibility |
|---|---|
| `clickhouse/users.d/ct-ai-user.xml` | Read-only `ct_ai` user, profile caps, hourly quota |
| `ct_api/app/models/ai_catalog.py` | `AiCatalogTable`, `AiCatalogColumn`, `AiGlossaryTerm`, `AiQueryExample` |
| `ct_api/app/models/ai_chat.py` | `ChatSession`, `ChatMessage` |
| `ct_api/app/schemas/ai.py` | Pydantic for catalog CRUD, chat session/history, the SSE event union |
| `ct_api/app/ai/__init__.py` | Re-exports `run_turn`, `TOOLS` |
| `ct_api/app/ai/config.py` | `AiSettings` — model, effort, limits, MCP tokens |
| `ct_api/app/ai/sql_guard.py` | **Pure.** `validate_sql(sql, catalog_tables) -> SafeSql`; raises `SqlNotAllowed` |
| `ct_api/app/ai/ch_ai.py` | `ch_ai_query(sql, params)` on the `ct_ai` user + `get_ch_ai_query` dependency |
| `ct_api/app/ai/search.py` | **Pure.** `rank_hits(query, rows) -> list[Hit]` — dialect-free term-overlap ranking |
| `ct_api/app/ai/prompt.py` | **Pure given rows.** `render_hot_catalog(...) -> str`, byte-stable; `render_board_context(...)` |
| `ct_api/app/ai/agent.py` | The provider-neutral loop; `run_turn(...)` async generator of SSE events |
| `ct_api/app/ai/providers/__init__.py` | `Provider` protocol, `Capabilities`, `ProviderEvent`, `get_provider(cfg)` |
| `ct_api/app/ai/providers/anthropic_p.py` | Anthropic implementation — caching, adaptive thinking, server fallbacks |
| `ct_api/app/ai/providers/schema.py` | **Pure.** Neutral tool schema -> each vendor's shape; JSON Schema validation for providers without `strict` |
| `ct_api/app/models/ai_provider.py` | `AiProvider` — runtime provider config (secrets stay in env) |
| `ct_api/tests/ai/test_providers.py` | Schema adaptation both ways; capability degradation; a fake transport per provider |
| `ct_api/app/ai/tools/__init__.py` | `TOOLS` registry: name -> (callable, schema, needs_write) |
| `ct_api/app/ai/tools/catalog.py` | `search_catalog`, `describe_table`, `sample_values`, `find_examples` |
| `ct_api/app/ai/tools/metrics.py` | `list_metrics`, `list_accumulators`, `create_accumulator`, `create_metric`, `preview_metric`, `bind_card`, `list_board_cards` |
| `ct_api/app/ai/tools/sql.py` | `run_sql`, `create_table_card` |
| `ct_api/app/ai/mcp.py` | FastMCP app over the same `TOOLS`; bearer-token auth |
| `ct_api/app/ai/seed/glossary.yaml` | CSnx vocabulary — PR, whse, cpy_cd, facl, assignment, section, wave, trader |
| `ct_api/app/ai/seed/examples.yaml` | 15–25 verified question -> SQL examples |
| `ct_api/app/api/routes/ai_catalog.py` | Catalog / glossary / examples CRUD for the Config UI |
| `ct_api/app/api/routes/atlas_assistant_stream.py` | `POST /assistant/stream` (SSE), session list/get/delete, `/assistant/suggestions` |
| `ct_api/alembic/versions/004_ai_catalog_and_chat.py` | Record of the new tables + `atlas_cards.query_binding` (`down_revision = "003"`) |
| `scripts/ai_catalog_bootstrap.py` | Build the catalog from `system.columns` + `batch_feeds` + `event_types` |
| `ct_api/tests/ai/conftest.py` | Fake Anthropic client that replays recorded tool sequences |
| `ct_api/tests/ai/test_sql_guard.py` | Accept/reject matrix, LIMIT injection, allowlist |
| `ct_api/tests/ai/test_search.py` | Ranking |
| `ct_api/tests/ai/test_prompt.py` | Byte-stability, budget ceiling |
| `ct_api/tests/ai/test_tools_catalog.py` | `describe_table`, `search_catalog` against seeded rows |
| `ct_api/tests/ai/test_tools_metrics.py` | `create_accumulator`/`create_metric` validation, `bind_card` |
| `ct_api/tests/ai/test_tools_sql.py` | `run_sql` limits, error passthrough, `create_table_card` |
| `ct_api/tests/ai/test_agent.py` | Turn envelope, SSE ordering, error kinds, append-only persistence |
| `ct_api/tests/ai/eval.yaml` | 25–40 evaluation questions with expected tables/values |
| `scripts/ai_eval.py` | Eval runner; scores and writes a report |
| `ct_ui/src/api/assistant.ts` | SSE client + session endpoints |
| `ct_ui/src/hooks/useChatSession.ts` | Session id per board, history load |
| `ct_ui/src/components/chat/Markdown.tsx` | Minimal markdown renderer (bold, code, lists, links, tables) |
| `ct_ui/src/components/chat/SqlDisclosure.tsx` | "Show query" block |
| `ct_ui/src/components/cards/TableCardLive.tsx` | Renders a `query_binding` card |
| `ct_ui/src/lib/queryCard.ts` | **Pure.** `queryResultToTable(rows, columns) -> TableData` |

### Modified files

| File | Change |
|---|---|
| `ct_api/requirements.txt` | `anthropic>=0.70`, `fastmcp>=2.0`, `pyyaml`, pin `clickhouse-connect==1.8.0` (see the CDC plan's pilot finding 1) |
| `ct_api/app/models/__init__.py` | Import the new models so `create_all` sees them |
| `ct_api/app/models/atlas.py` | `Card.query_binding: Mapped[dict \| None]` (JSON) |
| `ct_api/app/main.py` | Lifespan DDL for the new tables' Postgres-only indexes + `atlas_cards.query_binding`; register the new routers; mount `/mcp` |
| `ct_api/app/config.py` | Nothing — AI settings live in `app/ai/config.py` to keep the DB settings clean |
| `ct_api/app/schemas/atlas.py` | `QueryBinding`; `CardResponse.query_binding`; `AssistantRequest.session_id` |
| `ct_api/app/api/routes/atlas_assistant.py` | Call `agent.run_turn(stream=False)`; delete the `resolve_intent` import |
| `ct_api/app/api/routes/atlas_boards.py` | `PATCH /cards/{id}` accepts `query_binding`; new `GET /cards/{id}/query` |
| `ct_api/app/atlas/intent.py` | **Deleted** (its tests move to the agent's fake-client tests) |
| `ct_ui/src/types/chat.ts` | `ChatMessage` gains `sql`, `error`; SSE event types |
| `ct_ui/src/types/card.ts` | `QueryBinding`; `Card.query_binding` |
| `ct_ui/src/hooks/useAssistant.ts` | SSE, sessions, real steps, no timers |
| `ct_ui/src/components/chat/ChatPanel.tsx` | Markdown, live steps, Show query, typed errors, live chips |
| `ct_ui/src/components/cards/CardBody.tsx` | Route bound `table` cards to `TableCardLive` |
| `docker-compose.yml` | `ct-api`: `ANTHROPIC_API_KEY`, `AI_*`, `CLICKHOUSE_AI_USER/PASSWORD` |
| `docs/docker-services.md` | The AI env vars, the `ct_ai` user, `/mcp` |
| `CLAUDE.md` | `ct_api/app/ai/` in the directory table; an Important Note on the read-only user and the assistant's two paths |

---

## Phase 1 — Foundations

No model calls in this phase. Everything here is testable without an API key, and Task 5 is the prerequisite that makes the flagship metric work at all.

### Task 1: Read-only ClickHouse user `ct_ai`

**Files:** `clickhouse/users.d/ct-ai-user.xml`, `docker-compose.yml`

- [ ] **Step 1:** Create `clickhouse/users.d/ct-ai-user.xml`. The existing `ct-user.xml` is the shape to follow; this one adds a profile and a quota, and grants nothing beyond SELECT on three databases plus three system tables.
  ```xml
  <?xml version="1.0"?>
  <!-- Read-only ClickHouse user for the Beacon assistant. Second line of defence
       behind app/ai/sql_guard.py: even a validator bypass cannot write or read
       outside these databases. -->
  <clickhouse>
      <profiles>
          <ct_ai_profile>
              <readonly>1</readonly>
              <max_execution_time>15</max_execution_time>
              <max_result_rows>10000</max_result_rows>
              <result_overflow_mode>break</result_overflow_mode>
              <max_memory_usage>2000000000</max_memory_usage>
              <max_rows_to_read>500000000</max_rows_to_read>
              <max_bytes_to_read>20000000000</max_bytes_to_read>
              <max_concurrent_queries_for_user>4</max_concurrent_queries_for_user>
              <allow_ddl>0</allow_ddl>
          </ct_ai_profile>
      </profiles>
      <quotas>
          <ct_ai_quota>
              <interval>
                  <duration>3600</duration>
                  <queries>2000</queries>
                  <read_rows>2000000000</read_rows>
                  <execution_time>1800</execution_time>
              </interval>
          </ct_ai_quota>
      </quotas>
      <users>
          <ct_ai>
              <password>ct_ai_local_pw</password>
              <networks><ip>::/0</ip></networks>
              <profile>ct_ai_profile</profile>
              <quota>ct_ai_quota</quota>
              <access_management>0</access_management>
              <databases>
                  <ct/>
                  <ct_events/>
                  <ct_master/>
              </databases>
          </ct_ai>
      </users>
  </clickhouse>
  ```
  Note `readonly=1` (not `2`): it forbids both DDL and settings changes, which is what we want — the guard rejects `SETTINGS` anyway, and this makes a bypass inert. The `<databases>` allowlist is what keeps `public` and `system` out of reach; `describe_table` reads metadata through the **existing** `ct` user instead (Task 7, Step 3), so no `system` grant is needed here.
- [ ] **Step 2:** `docker-compose.yml`, the `ct-api` service environment block — add beside the existing hardcoded ClickHouse values:
  ```yaml
      CLICKHOUSE_AI_USER: ct_ai
      CLICKHOUSE_AI_PASSWORD: ct_ai_local_pw
  ```
- [ ] **Verify:** `docker compose restart clickhouse` then
  ```bash
  docker compose exec -T clickhouse clickhouse client --user ct_ai --password ct_ai_local_pw \
    --query "SELECT count() FROM ct_master.v_scwt_task"        # succeeds
  docker compose exec -T clickhouse clickhouse client --user ct_ai --password ct_ai_local_pw \
    --query "SELECT count() FROM public.item_master_current"   # must fail: access denied
  docker compose exec -T clickhouse clickhouse client --user ct_ai --password ct_ai_local_pw \
    --query "CREATE TABLE ct_events.x (a Int) ENGINE=Memory"   # must fail: readonly
  ```

### Task 2: The SQL guard (pure)

**Files:** `ct_api/app/ai/sql_guard.py`, `ct_api/tests/ai/test_sql_guard.py`

This is the security-critical unit. It is pure, has no database access, and is tested exhaustively before anything calls it.

- [ ] **Step 1:** Write `sql_guard.py`.
  ```python
  """Validate model-authored SQL before it reaches ClickHouse.

  Pure: no I/O. First line of defence; the readonly `ct_ai` user is the second.
  Rejects rather than sanitises — a query that looks wrong is refused, never rewritten,
  with the single exception of the LIMIT clamp (which only ever lowers the bound).
  """
  from __future__ import annotations
  import re
  from dataclasses import dataclass

  class SqlNotAllowed(ValueError):
      """Raised with a message written for the model to act on."""

  @dataclass(frozen=True)
  class SafeSql:
      sql: str                  # the statement actually to run (LIMIT applied)
      tables: tuple[str, ...]   # fully-qualified db.table referenced, lowercased

  _ALLOWED_SYSTEM = {"system.tables", "system.columns", "system.parts"}
  _BANNED_WORDS = (
      "insert", "alter", "drop", "create", "truncate", "rename", "attach", "detach",
      "optimize", "system", "kill", "grant", "revoke", "set", "use", "delete", "update",
  )
  _BANNED_PHRASES = ("into outfile", "format ", "settings ")
  _TABLE_FNS = ("url(", "file(", "s3(", "remote(", "remotesecure(", "mysql(",
                "postgresql(", "jdbc(", "odbc(", "hdfs(", "executable(", "cluster(")
  _MAX_LIMIT = 200
  ```
  `validate_sql(sql: str, known_tables: set[str], max_limit: int = _MAX_LIMIT) -> SafeSql` does, in order:
  1. **Strip comments before any check** — `--` to end of line and `/* */` blocks. A check that runs before stripping can be defeated by `SEL/**/ECT`; strip first, then normalise runs of whitespace to single spaces. Keep the stripped form for every subsequent test and for the returned `sql`.
  2. **Single statement.** Reject if a `;` appears anywhere other than as trailing whitespace-only suffix. Strip a trailing `;`.
  3. **Starts with `SELECT` or `WITH`** (case-insensitive, after the strip).
  4. **Banned words** — match with `\b<word>\b` on the lowercased text, but only outside string literals. Implement a tiny scanner that blanks `'...'` and `"..."` spans (handling `\\'` and `''`) into spaces first, and run *every* pattern check against the blanked text. Without this, `WHERE delay_comment = 'system outage'` is a false reject.
  5. **Banned phrases** and **table functions** against the same blanked text.
  6. **`system.` references** — every `system.<x>` found must be in `_ALLOWED_SYSTEM`.
  7. **Table extraction** — collect `(?:from|join)\s+([a-z_][a-z0-9_]*)\.([a-z_][a-z0-9_]*)` from the blanked text. Reject an unqualified `FROM <table>` (no database) with a message telling the model to qualify it. Every extracted `db.table` must be in `known_tables` (the catalog, `hidden=false`) or in `_ALLOWED_SYSTEM`; otherwise raise naming the offender and listing three near-matches.
  8. **LIMIT clamp** — find a trailing `limit\s+(\d+)` on the outermost query. If absent, append `\nLIMIT {max_limit}`. If present and greater than `max_limit`, rewrite that number down. Never raise the bound. A `LIMIT n BY expr` clause is *not* a row limit — detect `limit\s+\d+\s+by\b` and treat the statement as having no outer limit.
  9. Return `SafeSql(sql=..., tables=tuple(sorted(found)))`.
- [ ] **Step 2:** `tests/ai/test_sql_guard.py`. Parametrise a reject matrix, one case per rule, each asserting `SqlNotAllowed`:
  `"SELECT 1; DROP TABLE x"`, `"INSERT INTO ct.t VALUES (1)"`, `"SELECT * FROM url('http://x','CSV')"`,
  `"SELECT * FROM system.query_log"`, `"SELECT 1 INTO OUTFILE '/tmp/x'"`, `"SELECT 1 FORMAT JSON"`,
  `"SELECT 1 SETTINGS max_threads=1"`, `"SELECT * FROM scwt_task"` (unqualified),
  `"SELECT * FROM ct_events.nope_raw"` (unknown), `"SEL--\nECT 1"`, `"/*x*/ DROP TABLE t"`.
  Accept cases: a plain aggregate, a `WITH` CTE, a `FINAL` join across `ct_master` and `ct_events`, a `system.columns` read, **and `"SELECT delay FROM ct_master.v_scwt_booking_delay WHERE delay_comment = 'system failure — drop shipment'"`** (the false-positive guard for rule 4).
  LIMIT cases: absent -> appended; `LIMIT 5000` -> `LIMIT 200`; `LIMIT 10` -> unchanged; `LIMIT 1 BY task_id` -> outer `LIMIT 200` appended as well.
- [ ] **Verify:** `cd ct_api && python -m pytest tests/ai/test_sql_guard.py -q` green, and read the reject list once more against §9 of the spec.

### Task 3: Catalog and chat tables

**Files:** `ct_api/app/models/ai_catalog.py`, `ct_api/app/models/ai_chat.py`, `ct_api/app/models/__init__.py`, `ct_api/app/models/atlas.py`, `ct_api/app/main.py`, `ct_api/alembic/versions/004_ai_catalog_and_chat.py`

- [ ] **Step 1:** `models/ai_catalog.py`. Four models, **`JSON` for every list and `Text` for `search_text`** (conftest constraint):
  ```python
  class AiCatalogTable(Base, TimestampMixin):
      __tablename__ = "ai_catalog_tables"
      __table_args__ = (UniqueConstraint("database", "table_name", name="ai_catalog_tables_key"),)
      id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
      database: Mapped[str] = mapped_column(String(64), nullable=False)
      table_name: Mapped[str] = mapped_column(String(128), nullable=False)   # `table` is reserved
      kind: Mapped[str] = mapped_column(String(20), nullable=False)          # event_raw|event_current|master_raw|master_current|master_view|batch|other
      display_name: Mapped[str | None] = mapped_column(String(160))
      description: Mapped[str | None] = mapped_column(Text)
      business_process: Mapped[str | None] = mapped_column(Text)
      grain: Mapped[str | None] = mapped_column(Text)
      needs_final: Mapped[bool] = mapped_column(Boolean, default=False)
      preferred_view: Mapped[str | None] = mapped_column(String(160))
      entity_key: Mapped[list] = mapped_column(JSON, default=list)
      time_column: Mapped[str | None] = mapped_column(String(128))
      source_ref: Mapped[str | None] = mapped_column(String(120))            # event_type:<id> | batch_feed:<id>
      tags: Mapped[list] = mapped_column(JSON, default=list)
      hidden: Mapped[bool] = mapped_column(Boolean, default=False)
      row_count: Mapped[int | None] = mapped_column(BigInteger)
      verified: Mapped[bool] = mapped_column(Boolean, default=False)
      search_text: Mapped[str] = mapped_column(Text, default="")
      columns: Mapped[list["AiCatalogColumn"]] = relationship(
          back_populates="table", cascade="all, delete-orphan", order_by="AiCatalogColumn.ordinal")
  ```
  Add `domain: Mapped[str | None] = mapped_column(String(40))` (`inbound|outbound|inventory|master|labour|transport|finance|other`) — at 120+ tables this is what makes the prompt index and `search_catalog` usable, so it is not optional.

  `AiCatalogColumn`: `id`, `table_id` FK cascade, `name`, `ch_type`, `ordinal`, `description`, `unit`, `role` (`dimension|measure|key|time|meta`), `cast_hint`, `low_cardinality` bool, `sample_values` JSON, `valid_values_ref`, `fk_table_id`, `fk_column`, `verified`, `search_text`; unique `(table_id, name)`. **Expect ~10,000 rows here** — index `(table_id)` and keep every query either table-scoped or prefiltered.
  `AiGlossaryTerm`: `term` PK `String(60)`, `expansion`, `definition` Text, `see_also` JSON, `search_text`.
  `AiQueryExample`: `id`, `question` Text, `sql` Text, `card_type` nullable, `notes`, `verified` bool, `verified_at`, `verified_by`, `last_run_ok` bool nullable, `tags` JSON, `search_text`.
  **`search_text` is written by the app** on every create/update — `" ".join(...)` of the row's names, description and tags, lowercased. Ranking happens in Python (Task 4), so no `tsvector` and no dialect branch.
- [ ] **Step 2:** `models/ai_chat.py`.
  ```python
  class ChatSession(Base, TimestampMixin):
      __tablename__ = "atlas_chat_sessions"
      id: Mapped[str] = mapped_column(String(50), primary_key=True, default=gen_uuid)
      owner: Mapped[str] = mapped_column(String(120), nullable=False, default="maya")
      board_id: Mapped[str | None] = mapped_column(String(50))   # plain column, no FK: a board delete keeps the transcript
      title: Mapped[str | None] = mapped_column(String(200))
      last_activity_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

  class ChatMessage(Base):
      __tablename__ = "atlas_chat_messages"
      __table_args__ = (UniqueConstraint("session_id", "seq", name="atlas_chat_messages_seq_key"),)
      id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
      session_id: Mapped[str] = mapped_column(ForeignKey("atlas_chat_sessions.id", ondelete="CASCADE"), nullable=False)
      seq: Mapped[int] = mapped_column(Integer, nullable=False)
      role: Mapped[str] = mapped_column(String(20), nullable=False)     # user | assistant
      content: Mapped[list] = mapped_column(JSON, nullable=False)       # the exact Anthropic content-block array
      usage: Mapped[dict | None] = mapped_column(JSON)
      created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
  ```
  `content` stores content **blocks**, not text — thinking, `tool_use` and `tool_result` blocks are replayed verbatim on the next turn. The `UNIQUE(session_id, seq)` is what makes the log append-only under concurrent turns: a second writer at the same `seq` fails rather than interleaving.
- [ ] **Step 3:** `models/atlas.py` — add to `Card`:
  ```python
  query_binding: Mapped[dict | None] = mapped_column(JSON, nullable=True)
  ```
- [ ] **Step 4:** `models/ai_provider.py` — `AiProvider`: `id` (slug pk), `kind` (`anthropic|openai|gemini`), `display_name`, `model`, `base_url` (nullable; set for LM Studio/Ollama/vLLM), `api_key_env` (the **name** of an env var, never a secret), `effort`, `max_tool_rounds`, `capabilities_override` JSON, `enabled`, `is_default`. A partial unique index enforces one default. **No secret ever lands in this table** — add a test asserting the model has no column that could hold one, and a startup check that `api_key_env` resolves.
- [ ] **Step 5:** `models/__init__.py` — import all three new modules so `Base.metadata.create_all` sees them.
- [ ] **Step 5:** `ct_api/tests/conftest.py` — extend the `wanted` filter so the new tables are created for tests:
  ```python
  or name.startswith("ai_")
  ```
  (`atlas_chat_*` already matches the `atlas_` prefix.)
- [ ] **Step 6:** `app/main.py` lifespan — add, in the existing per-statement `try/except` style, after the `atlas_cards` block:
  ```sql
  ALTER TABLE atlas_cards ADD COLUMN IF NOT EXISTS query_binding JSON
  CREATE INDEX IF NOT EXISTS ai_catalog_tables_search_idx ON ai_catalog_tables USING gin (to_tsvector('english', search_text))
  CREATE INDEX IF NOT EXISTS ai_catalog_columns_search_idx ON ai_catalog_columns USING gin (to_tsvector('english', search_text))
  CREATE INDEX IF NOT EXISTS ai_query_examples_search_idx ON ai_query_examples USING gin (to_tsvector('english', search_text))
  CREATE INDEX IF NOT EXISTS atlas_chat_messages_session_idx ON atlas_chat_messages (session_id, seq)
  ```
  The GIN indexes are a Postgres-only accelerator for a future `tsvector` search; today's ranking is in Python, so they are optional and their failure is swallowed like the rest.
- [ ] **Step 7:** `alembic/versions/004_ai_catalog_and_chat.py`, `revision = "004"`, `down_revision = "003"` (the retire-entity-tracking revision), same statements in `upgrade()` and reverse in `downgrade()`. Recorded, not run. Note the versions directory carries duplicate leading numbers from older branches — follow the `revision`/`down_revision` chain, not the filenames.
- [ ] **Verify:** `docker compose up -d --build ct-api`; `docker compose logs ct-api | grep -i error` clean; `PG_HOST=localhost psql -U csnx -d ct_config -c '\dt ai_*'` and `'\d atlas_cards'` show the tables and the new column. `cd ct_api && python -m pytest -q` still green.

### Task 4: Search ranking (pure)

**Files:** `ct_api/app/ai/search.py`, `ct_api/tests/ai/test_search.py`

- [ ] **Step 1:** `rank_hits(query: str, rows: Sequence[Hit], limit: int) -> list[Hit]`. `Hit` is a small frozen dataclass `(kind, ref, label, context, search_text)`. Scoring, deliberately simple and dialect-free because the corpus is ~2,000 rows:
  - Tokenise the query on non-alphanumerics, lowercase, drop tokens shorter than 2 and a small stopword set (`the, a, of, in, for, by, show, me, what, how many`).
  - Per row: `+3` per token that is a whole-word match in `label`, `+2` whole-word in `search_text`, `+1` substring in `search_text`. `+2` bonus if *every* query token matched. `+1` if `kind == "term"` (glossary hits are cheap and orient the model).
  - Drop zero scores; sort by `(-score, label)` for a stable order; return `limit`.
- [ ] **Step 2:** The **caller** does the cheap SQL prefilter: `WHERE search_text LIKE ANY(...)` built from the tokens with `or_(...)` over `ilike`, which works on both Postgres and SQLite, then hands the rows to `rank_hits`. Cap the prefilter at 400 rows.
- [ ] **Step 3:** Tests — "picks by warehouse" ranks the pick event table above an unrelated booking table; a glossary hit for "PR" surfaces on the query "how many PRs arrived"; an empty query returns `[]`; ordering is stable for equal scores.
- [ ] **Verify:** `python -m pytest tests/ai/test_search.py -q`.

### Task 5: Retype the string-typed event fields (drop and recreate)

**Files:** config via the API; `ct_events` tables in ClickHouse

**Decided 2026-09-13:** change the fields to numeric/date and **drop and recreate** the affected tables. This is free — every table in `ct_events` currently holds **0 rows**, so there is no data to migrate and no backfill to run.

The full set of mistyped fields, not just `Pick Qty`:

| Event type | Field | Now | Should be |
|---|---|---|---|
| Perform a Pick | `Pick Qty` | string | number |
| Perform a Pick | `Picked Weight` | string | number |
| PR Arrived | `arrive_date_time` | string | date |
| PR Booked | `schd_date_time` | string | date |

(`Shipment Line`'s quantity fields are already typed correctly — checked, no change needed.)

- [ ] **Step 1:** Record the current failure so the fix is measured against a real error:
  ```bash
  docker compose exec -T clickhouse clickhouse client --user ct --password ct_local_pw \
    --query "SELECT sum(pick_qty) FROM ct_events.perform_a_pick_raw FINAL"
  ```
- [ ] **Step 2:** Re-confirm the tables are still empty before dropping anything — if events have started flowing since this plan was written, **stop and re-plan**, because drop-and-recreate is only free while the count is zero:
  ```bash
  docker compose exec -T clickhouse clickhouse client --user ct --password ct_local_pw \
    --query "SELECT name, total_rows FROM system.tables WHERE database='ct_events'"
  ```
- [ ] **Step 3:** Update the four fields via `PUT /api/v1/event-types/{id}` (or the Config UI). Verify the change came back in `GET /event-types`.
- [ ] **Step 4:** Drop the affected tables and let `ct-writer` rebuild them from the corrected config. `_current_mv` must go **before** its target table, and `v_pr_lifecycle` depends on the PR tables — drop it too and re-apply it afterwards with `scripts/ch_apply_views.sh`:
  ```sql
  DROP VIEW IF EXISTS ct_events.v_pr_lifecycle;
  DROP VIEW IF EXISTS ct_events.perform_a_pick_current_mv;
  DROP TABLE IF EXISTS ct_events.perform_a_pick_current;
  DROP TABLE IF EXISTS ct_events.perform_a_pick_raw;
  DROP TABLE IF EXISTS ct_events.pr_arrived_raw;
  DROP TABLE IF EXISTS ct_events.pr_booked_raw;
  ```
- [ ] **Step 5:** `docker compose restart ct-writer` and wait one reconcile interval. Confirm the tables came back with the right types:
  ```sql
  SELECT name, type FROM system.columns
  WHERE database='ct_events' AND name IN ('pick_qty','picked_weight','arrive_date_time','schd_date_time');
  ```
  `pick_qty` and `picked_weight` must be a numeric type, not `Nullable(String)`.
- [ ] **Step 6:** Re-apply the lifecycle views: `scripts/ch_apply_views.sh`.
- [ ] **Step 7:** Even with correct types, still set `cast_hint` in the catalog (Task 6) for any column that remains `Nullable(String)` — the rule protects the other 140-odd event columns and every future event type.
- [ ] **Verify:** `curl 'http://localhost:8001/api/v1/values?metric=smoke_picks&window=24h&bucket=1h'` returns 200; `SELECT sum(pick_qty) FROM ct_events.perform_a_pick_raw FINAL` returns a number (0 over an empty table) rather than an error; `SELECT count() FROM ct_events.v_pr_lifecycle` runs.

### Task 5b: Fix the nine `target_schema='public'` feeds, then drop the `public` database

**Files:** config via the API; ClickHouse

**Decided 2026-09-13:** drop `public`. **But it cannot be dropped first** — doing so would leave it to be recreated on the next scheduled run.

**Finding that makes this task necessary.** `ct_batch/sinks/clickhouse.py` resolves the target database from **`feed.target_schema`**, not from `target_config.database` (lines 216-388, `db = feed.target_schema`). Nine feeds carry `target_schema='public'` while their `target_config.database` says `ct_master` or `ct_warehouse`:

| Feed | `target_schema` | `target_config.database` | Target table |
|---|---|---|---|
| SCWT_EMPLOYEE, SCWT_TRADER, SCWT_VENDOR, SCWT_CUSTOMER, SCWT_ITEM_PICKSLOT, SCWT_ITEM_VENDOR, scwt_pallet_detail | `public` | `ct_master` | employee, trader, vendor, customer, pick_slot, item_vendor, snapshot_pallet_detail |
| SCCT_VALIDVALDSC, scwt_section | `public` | `ct_warehouse` | validvaldsc, section |

This is why `public` holds `item_master_*` at all: a feed wrote there. `ct_warehouse` does not exist in ClickHouse yet, so those two feeds have never landed — and `SCCT_VALIDVALDSC` is the valid-values source Phase 5 depends on.

- [ ] **Step 1:** For each of the nine, `PUT /api/v1/batch-feeds/{id}` setting `target_schema` to the database in its own `target_config.database`. Confirm no feed anywhere still has `target_schema='public'`:
  ```bash
  curl -s localhost:8001/api/v1/batch-feeds | python -c "import sys,json;print([f['name'] for f in json.load(sys.stdin) if f.get('target_schema')=='public'])"
  ```
- [ ] **Step 2:** Decide `ct_warehouse`: either create the database so those two feeds can land, or repoint them at `ct_master`. Prefer `ct_master` unless there is a reason for a third database — one fewer place for the assistant to have to know about. Record the choice here.
- [ ] **Step 3:** Confirm nothing reads `public`: no code reference exists (`grep -rn "public\." ct_api ct_batch ct_writer ct_replica_writer ct_ui clickhouse scripts` returns nothing), and the four tables are stale duplicates of `ct_master.item_master_*`. Compare counts first — both were 196,538 at the time of writing, so `public` carries nothing unique.
- [ ] **Step 4:** Drop it:
  ```sql
  DROP DATABASE IF EXISTS public;
  ```
- [ ] **Step 5:** Run the two repointed feeds once and confirm they land in the right database.
- [ ] **Verify:** `SHOW DATABASES` no longer lists `public`; the nine feeds report their corrected target; `ct_master.item_master_current` still answers.

### Task 6: Catalog bootstrap

**Files:** `scripts/ai_catalog_bootstrap.py`, `ct_api/app/ai/seed/glossary.yaml`

- [ ] **Step 1:** `glossary.yaml` — hand-written, this is human knowledge and nothing derives it. Start with, at minimum: `PR` (Planned Receipt), `whse`, `facl`, `cpy_cd`, `assignment`, `section`, `wave`, `letdown`, `trader` / `trader_type`, `owner` vs `customer`, `pallet_id`, `LPN`, `dock-to-stock`, `pick release`, `plan shipment`, `SLA`. Each entry: `term`, `expansion`, `definition`, `see_also`. Ask the domain owner to review before Task 12 — a wrong glossary is worse than none.
- [ ] **Step 2:** The script connects to Postgres (`PG_HOST=localhost`) and ClickHouse (user `ct`, which can read `system`), and is **idempotent and non-destructive**: it inserts new rows, updates derived fields (`ch_type`, `row_count`, `kind`, `needs_final`), and **never overwrites a `description` whose row has `verified=true`**.
  1. `SELECT database, name, engine, total_rows FROM system.tables WHERE database IN ('ct','ct_events','ct_master')` — `public` is gone as of Task 5b, so there is nothing to skip; keep `hidden` for anything a human later marks. Add `ct_warehouse` to the list if Task 5b Step 2 created it. Catalogue views (`v_*`, `vh_*`, `v_pr_lifecycle`) as well as tables — they are the *preferred* read path, so leaving them out would push the model onto raw tables and `FINAL`.
  2. `SELECT database, table, name, type, position FROM system.columns` for the same databases.
  3. Derive `kind` from the name and engine: `_raw` in `ct_events` -> `event_raw`; `_current` in `ct_events` -> `event_current`; `_raw`/`_current` in `ct_master` -> `master_raw`/`master_current`; `v_`/`vh_` -> `master_view`; anything in `ct` -> `batch`; else `other`.
  4. `needs_final = engine.startswith("Replacing")`. `preferred_view`: for a `ct_master` `_current` table, `ct_master.v_<base>` when that view exists; for `_raw`, `vh_<base>`.
  5. `time_column`: first present of `timestamp`, `_captured_at`, `maint_date`, `create_date`.
  6. Join `batch_feeds` by `target_table` for `description` and `entity_key` (`primary_key_columns`), and `event_types` by `slug(name)` for `description`, field list and `current_entity_key`. Set `source_ref` accordingly.
  7. `role` per column: in `entity_key` -> `key`; equals `time_column` or type starts `Date` -> `time`; name in `{event_id, data, ingested_at, _commitseq, _intentseq, is_deleted, _captured_at, version, source}` -> `meta`; numeric type or name matching `(qty|count|weight|cube|cost|price|time|seq)$` -> `measure`; else `dimension`.
  8. `cast_hint`: set `toFloat64OrNull(<col>)` for any column whose `role == "measure"` **and** whose `ch_type` contains `String`. This is the rule that saves the model from the `Nullable(String)` trap across all 142 event columns, not just `pick_qty`.
  9. Assign `domain` from a hand-maintained mapping in the seed directory (`domains.yaml`: table-name pattern -> domain), defaulting to `other`. A pattern file beats per-table guesswork and is reviewable in one screen.
  10. Sample low-cardinality values: for each `dimension` column on a table with `total_rows > 0`, `SELECT <col>, count() FROM <db>.<t> [FINAL] GROUP BY 1 ORDER BY 2 DESC LIMIT 21`; if ≤ 20 distinct, store them and set `low_cardinality=true`. Skip tables with `total_rows = 0`.
  **This is the step that does not scale naively** — 120 tables × ~20 dimension columns is ~2,400 queries. Three mitigations, all required: run as `ct_ai` so the profile caps bound every query; batch per table into **one** query using `uniqExact` across candidate columns first and only sample the ones under the threshold; and keep a per-table time budget (skip and log, never hang the run). Support `--only <db>` and `--since <days>` so a re-run refreshes just what changed.
  10. Compute `search_text` for every row.
  - `--dry-run` prints a diff and writes nothing. `--only <db>` limits the pass. `--skip-samples` skips step 10 for a fast structural refresh.
  - **Runtime target: under 10 minutes for a full 120-table pass.** If it exceeds that, the sampling budget is wrong, not the machine.
- [ ] **Step 3:** Model-drafted descriptions are **not** part of this task — they are Task 17, after the agent exists and the eval baseline is recorded. Bootstrap leaves `description` null and `verified=false`. At ~10,000 columns, drafting all of them up front would be both expensive and mostly wasted; Task 17 prioritises.
- [ ] **Verify:** `python scripts/ai_catalog_bootstrap.py --dry-run` then a real run; `SELECT kind, count(*) FROM ai_catalog_tables GROUP BY 1` matches what ClickHouse actually holds after Tasks 5 and 5b (re-census rather than trusting this plan's numbers, which predate both); no row has `database = 'public'`; spot-check that `ct_events.perform_a_pick_raw.pick_qty` has `role='measure'` and a `cast_hint`, and that `ct_master.scwt_task_current` has `needs_final=true` and `preferred_view='ct_master.v_scwt_task'`. Re-run the script and confirm nothing changes.

### Task 7: The evaluation set

**Files:** `ct_api/tests/ai/eval.yaml`, `scripts/ai_eval.py`

Written **before** the agent so the baseline is honest.

- [ ] **Step 1:** 25–40 questions against data that actually exists locally — `ct_master.scwt_task_current` (221,851 rows), `ct_master.item_master_current` (196,538), `ct_master.item_pack_current` (400,000), `ct_master.location_current` (71,191), `ct.scwt_plan_ship_lin` (168,657), `ct.scwt_plan_ship_cas` (13,966), `ct.scwt_plan_ship_hdr` (902). The `ct_events` tables are empty, so event questions assert *shape and SQL*, not values, until the simulator or DB2 feeds them.
  ```yaml
  - id: task_count_by_status
    question: How many tasks are there by task status?
    expect:
      kind: answer                 # answer | card
      tables: [ct_master.scwt_task_current]      # or v_scwt_task
      value_sql: "SELECT task_status, count() FROM ct_master.v_scwt_task GROUP BY 1 ORDER BY 2 DESC"
      tolerance: 0
  - id: open_demand_by_warehouse
    question: Show me remaining demand by warehouse as a bar chart
    expect:
      kind: card
      card_type: bar
      tables: [ct.scwt_plan_ship_lin]
      group_by: ship_whse
  ```
  Cover: a plain count, a group-by, a top-N, a date filter, a two-table join, a "latest state" question (must use `_current` or `v_`), a history question (must use `_raw` or `vh_`), a quantity sum (must cast), a glossary question ("how many PRs are booked for tomorrow"), each of the four card types, an ambiguous question that should return chips, and two that should be politely refused or clarified (a write request, a question about data we do not hold).
- [ ] **Step 1b: Schema-selection cases.** With 120+ tables, *picking the right table* is the dominant failure mode and needs its own cases: five questions whose answer table has a confusable sibling (`_raw` vs `_current`, `ct_master.scwt_customer` vs `ct.scwt_plan_ship_hdr`'s customer column, employee vs assignment). Score `tables_precision` on these separately and report it as its own headline number — an assistant that picks the wrong table writes confident, wrong SQL.
- [ ] **Step 2:** `scripts/ai_eval.py --out reports/ai-eval-<date>.md`. `--provider <id>` runs the suite against one configured provider so providers can be compared on the same questions; the report names the provider, model and effort in its header. For each case: run one turn against the real API, capture the tool calls, and score
  `tables_precision` (did it read only expected tables), `executed_ok`, `value_match` (run `value_sql` as ground truth and compare within `tolerance`), `card_type_match`, plus `turns`, `input/output/cache_read tokens`, `latency_ms`, `cost_usd`.
  Print a summary table and write a per-case markdown report. `--case <id>` runs one. **The runner spends real money** — it prints the estimated cost and requires `--yes` to proceed.
- [ ] **Verify:** `python scripts/ai_eval.py --list` prints the cases and the ground-truth SQL runs green against ClickHouse for every `value_sql`. No model calls yet.

---

## Phase 2 — Tools and a non-streaming agent

### Task 8: Settings, the Anthropic client, and the AI ClickHouse client

**Files:** `ct_api/app/ai/config.py`, `ct_api/app/ai/ch_ai.py`, `ct_api/requirements.txt`, `docker-compose.yml`

- [ ] **Step 1:** `requirements.txt` — add `anthropic>=0.70.0`, `fastmcp>=2.0.0`, `pyyaml>=6.0`, and **pin `clickhouse-connect==1.8.0`** (the CDC plan's pilot finding 1 recommends pinning it everywhere; `ct_api` currently floats at `>=0.8.0`).
- [ ] **Step 2:** `app/ai/config.py` — a `BaseSettings` class separate from the DB settings:
  `anthropic_api_key: str = ""`, `ai_model: str = "claude-opus-5"`, `ai_effort: str = "medium"`,
  `ai_max_tool_rounds: int = 12`, `ai_sql_row_limit: int = 200`, `ai_max_sql_retries: int = 3`,
  `ai_catalog_ttl_s: int = 300`, `ai_mcp_token_ro: str = ""`, `ai_mcp_token_rw: str = ""`,
  `ai_request_timeout_s: int = 180`.
- [ ] **Step 3:** `app/ai/ch_ai.py` — mirror `app/clickhouse.py` exactly, including the `lru_cache` client and the `get_ch_ai_query()` dependency, but read `CLICKHOUSE_AI_USER` / `CLICKHOUSE_AI_PASSWORD`. Two separate clients is deliberate: `/values` keeps its existing `ct` user, and the assistant can never borrow those rights.
- [ ] **Step 4:** `docker-compose.yml`, `ct-api` environment: `ANTHROPIC_API_KEY: ${ANTHROPIC_API_KEY}` plus `AI_MODEL`, `AI_EFFORT`, `AI_MCP_TOKEN_RO`, `AI_MCP_TOKEN_RW` with defaults. The two ClickHouse AI vars were added in Task 1.
- [ ] **Verify:** `docker compose up -d --build ct-api` healthy; a one-liner in the container confirms the key resolves:
  `docker compose exec ct-api python -c "import anthropic;print(bool(anthropic.Anthropic().api_key))"`.

### Task 8b: The provider layer

**Files:** `ct_api/app/ai/providers/*`, `ct_api/app/models/ai_provider.py`, `ct_api/tests/ai/test_providers.py`

Build this **before** the agent (Task 13) so the loop is written against the protocol from the first line rather than retrofitted.

- [ ] **Step 1:** `providers/__init__.py` — `Capabilities` TypedDict, `ProviderEvent` union (`text_delta`, `thinking_delta`, `tool_call`, `turn_end(stop_reason, usage)`), the `Provider` protocol with `stream_turn(...)`, and `get_provider(cfg: AiProvider) -> Provider` resolving `kind` to an implementation and reading the key from `os.environ[cfg.api_key_env]`.
- [ ] **Step 2:** `providers/schema.py` — **pure**, and the piece most worth testing. One neutral tool definition (`name`, `description`, `json_schema`, `strict`) converts to:
  - Anthropic: `{name, description, input_schema, strict}`
  - OpenAI: `{type:"function", function:{name, description, parameters, strict}}`
  - Gemini: a `FunctionDeclaration` — **down-convert**, because it rejects JSON Schema keywords the others accept (`$ref`, `oneOf`, `additionalProperties`, `format` on some types). The down-converter must inline refs, collapse unions to the first branch with a note in the description, and drop unsupported keywords rather than sending them.
  Also `validate_args(schema, args) -> list[str]`: used for providers without `strict` so a malformed tool call becomes a correctable `is_error` result instead of an exception.
- [ ] **Step 3:** `anthropic_p.py` — full capabilities. This is where every Anthropic-specific detail from Task 13 Step 2 lives: `cache_control` on the last tool and the system block, `thinking={"type":"adaptive","display":"summarized"}`, `output_config.effort`, `betas=["server-side-fallback-2026-07-01"]` + `fallbacks="default"`, `stop_reason == "refusal"` mapped to `turn_end(stop_reason="refusal")`, and all tool results returned in **one** user message.
- [ ] **Step 4:** Tests with a fake transport (**no network, no real keys, ever**): the neutral schema converts correctly to the Anthropic shape; a tool call round-trips to a `ProviderEvent`; `validate_args` catches a wrong type and a missing required field; capability degradation is honoured even though today only one provider exists (force `prompt_caching=False` via `capabilities_override` and assert no cache markers are sent; force `parallel_tools=False` and assert one call per round) — this is what proves the seam is real rather than decorative; `api_key_env` pointing at an unset variable fails loudly at startup, not on the first user message.
- [ ] **Verify:** `python -m pytest tests/ai/test_providers.py -q`. Then one manual "what tables do you have" turn — confirming the loop, not the answer quality.

> **Deferred to Phase 6** (`openai_p.py` covering OpenAI / LM Studio / Ollama / vLLM via `base_url`, and `gemini_p.py`). The differences they will need are recorded in spec §8d so the protocol keeps room for them: OpenAI wants one `role:"tool"` message per call rather than one combined message, and Gemini rejects JSON Schema keywords the others accept and so needs a down-converter.

### Task 9: The catalog tools

**Files:** `ct_api/app/ai/tools/catalog.py`, `ct_api/tests/ai/test_tools_catalog.py`

Every tool is an `async def` taking `(ctx: ToolContext, **args)` where `ToolContext` carries the `AsyncSession`, the ch query callables, the owner and the board id. Schemas are hand-written JSON Schema dicts (not decorator-generated) because the same dicts feed both the tool runner and FastMCP.

- [ ] **Step 1:** `search_catalog(query: str, kind: str | None = None, domain: str | None = None, limit: int = 10)`. Prefilter + `rank_hits` (Task 4) over tables, columns, glossary and examples. Returns a compact list — `kind`, `ref` (`ct_events.perform_a_pick_raw` or `…#pick_qty`), `label`, `context` (one line). No full column dumps.
  **At 120 tables / ~10,000 columns this is the primary entry point, so tune it accordingly:** raise the prefilter cap from 400 to 1,500 rows, add the optional `domain` filter, and boost an exact column-name match above a fuzzy description match — a user asking for `pallet_id` means that column. Add an eval case for every schema-selection question from Task 7 Step 1b.
- [ ] **Step 2:** `describe_table(database: str, table: str)`. Reads the catalog row plus its columns and returns: engine, `kind`, `needs_final`, `preferred_view`, `entity_key`, `time_column`, `row_count`, and per column `name / ch_type / role / description / cast_hint / sample_values`. Appends a one-line usage rule derived from the row — e.g. *"ReplacingMergeTree: read `ct_master.v_scwt_task` instead, or add FINAL."* Unknown or `hidden` table -> an error result naming the three nearest catalogued tables.
- [ ] **Step 3:** `describe_table` reads **only the catalog**, never `system.columns` at request time — the bootstrap owns freshness. This keeps the tool fast, cacheable and unable to leak an uncatalogued table. Add a `stale_since` line to the output when `updated_at` is older than 7 days so the model can say so.
- [ ] **Step 4:** `sample_values(database, table, column, limit=20)`. If the catalog already has `sample_values`, return them without a query. Otherwise build `SELECT <col>, count() ... GROUP BY 1 ORDER BY 2 DESC LIMIT n` **through `validate_sql`** like any other query, run it on `ct_ai`, and cache the result back onto the catalog row.
- [ ] **Step 5:** `find_examples(question: str, limit: int = 5)` — `rank_hits` over `ai_query_examples` where `verified=true`, returning question + SQL + notes.
- [ ] **Step 6:** Tests against seeded catalog rows in the SQLite fixture: search ranks the right table first; `describe_table` surfaces `cast_hint` and the FINAL rule; an unknown table returns the near-match error; `sample_values` prefers the cached values.
- [ ] **Verify:** `python -m pytest tests/ai/test_tools_catalog.py -q`.

### Task 10: The metric tools

**Files:** `ct_api/app/ai/tools/metrics.py`, `ct_api/tests/ai/test_tools_metrics.py`

These reuse the existing service code rather than reimplementing it — `app/metrics/formula.py` for validation, the `/values` internals for preview, `_card_from_spec` + `_next_position` for card creation.

- [ ] **Step 1:** `list_metrics()` / `list_accumulators()` — ids, display names, formulas, `event_sources`, `group_by`, units.
- [ ] **Step 2:** `create_accumulator(id, display_name, type, event_sources, group_by, filter="", description)`. Validate before writing: `type` in the supported set (**reject `RATE`** — `_agg_expr` in `app/metrics/sql.py` still raises for it); every `event_type` exists; every `field` exists on that type; for `SUM/AVG/MIN/MAX` the field must be numeric **or** have a `cast_hint` in the catalog, otherwise return an error naming the column to use instead; `filter`, when given, must pass `predicate.validate` against the fields shared by the event sources — return its `PredicateError` message verbatim so the model can correct the predicate. Leave `preaggregate` false (nothing acts on it yet). Duplicate id -> 409-style error result, not an exception.
- [ ] **Step 3:** `create_metric(id, display_name, formula, unit, description, good)`. Validate with `referenced_accumulator_ids` and check every referenced id exists. Reuse the route's `_validate_formula`. The grammar is arithmetic **plus `IF`, `CLAMP`, `MIN`, `MAX`, `ABS`** (comparisons only inside `IF`'s condition) — put those five in the tool description with one example each, or the model will write SQL-flavoured formulas the parser rejects.
- [ ] **Step 4:** `preview_metric(metric_id, window, bucket, group_by=None)`. Call the `/values` computation **directly as a function**, not over HTTP — extract the body of `get_values` into `app/metrics/service.py::compute_values(db, ch, metric, window, bucket, group_by)` and have both the route and this tool call it. Move `_filter_sql` with it and keep passing `filter_sql` through to all three builders; `PredicateError` must stay in the same `except` clause as `MetricSqlError` (a 500, not a 503) so a bad stored filter is not reported as ClickHouse being down. Return the payload plus a one-line verdict (`"all buckets zero"` / `"12 groups"`) so the model can judge before binding.
- [ ] **Step 5:** `bind_card(board_id, type, title, metric_binding, subtitle=None, span=None)`. `strict: true` on the schema. Type must be `kpi|line|bar|donut`; `group_by` required for `bar|donut` and rejected for `kpi|line`. Build the card from `seed.BLANK_DATA[type]` + `metric_binding`, using `_card_from_spec` and `_next_position` so it is indistinguishable from one made in the Connect dialog. Return the `CardResponse` dict.
- [ ] **Step 6:** `list_board_cards(board_id)` — id, title, type, binding. This is what makes "make that a bar chart" resolvable.
- [ ] **Step 7:** Tests: `create_accumulator` rejects a SUM over a String column with no `cast_hint`; rejects `RATE`; rejects a filter naming a field the sources do not share, and accepts one that they do; `create_metric` accepts `IF(a > 0, b / a, 0)` and rejects a formula naming a missing accumulator; `bind_card` rejects a donut with no `group_by` and creates a card at the right position on a board that already has gaps.
- [ ] **Verify:** `python -m pytest tests/ai/test_tools_metrics.py -q`; existing `test_values.py` still green after the `compute_values` extraction.

### Task 11: The SQL tools and the live table card

**Files:** `ct_api/app/ai/tools/sql.py`, `ct_api/app/schemas/atlas.py`, `ct_api/app/api/routes/atlas_boards.py`, `ct_ui/src/components/cards/TableCardLive.tsx`, `ct_ui/src/lib/queryCard.ts`, `ct_ui/src/components/cards/CardBody.tsx`, tests

- [ ] **Step 1:** `run_sql(sql: str, purpose: str)`. Load the non-hidden catalog table set (cached per turn), `validate_sql`, run on `ct_ai` via `asyncio.to_thread`, return `{columns, rows (≤ limit), row_count, elapsed_ms, sql}`. **A ClickHouse error is returned as a tool result with `is_error: true` carrying the server's message**, not raised — that is what lets the model fix and retry. Count retries per turn and refuse past `ai_max_sql_retries` with a message telling it to ask the user instead.
- [ ] **Step 2:** `QueryBinding` schema — `{sql: str, columns: list[TableCol], refresh_s: int = 300}` — and `CardResponse.query_binding`. Add `query_binding` to the `PATCH /cards/{id}` body so the binding round-trips like `metric_binding` does.
- [ ] **Step 3:** `create_table_card(board_id, title, sql, columns, subtitle=None)`. `strict: true`. Validate exactly as `run_sql`, execute once to prove it works and to seed `data`, then persist the card with `type="table"`, `span=2`, `key="ai_query"` and the `query_binding`. If the query returns zero rows, still create the card but say so in the reply.
- [ ] **Step 4:** `GET /api/v1/cards/{card_id}/query` — load the card, require a `query_binding`, re-validate (the catalog may have changed since), execute, return `TableData`. 404 with no binding, 503 on a ClickHouse failure, 422 if re-validation now fails.
- [ ] **Step 5:** UI — `lib/queryCard.ts` pure mapper `queryResultToTable(rows, columns) -> TableData`; `TableCardLive` mirroring `KpiCardLive` (TanStack Query against the new endpoint, `refetchInterval` from `refresh_s`, loading skeleton, error state); `CardBody` routes a bound `table` card to it, **replacing the `CardComingSoon` fallback** that dimensional-metrics slice 5 left in place.
- [ ] **Step 6:** Tests — `run_sql` clamps the limit and passes a ClickHouse error back as `is_error`; retry cap; `create_table_card` persists the binding and the seeded data; the endpoint 404s without a binding; `queryResultToTable` maps columns in order and tolerates a missing key.
- [ ] **Verify:** `python -m pytest tests/ai -q` and `cd ct_ui && npm run test && npm run typecheck`.

### Task 12: The prompt renderer

**Files:** `ct_api/app/ai/prompt.py`, `ct_api/app/ai/seed/examples.yaml`, `ct_api/tests/ai/test_prompt.py`

The cache prefix lives or dies here. Any instability costs a full re-read on every turn.

- [ ] **Step 1:** `render_hot_catalog(tables, metrics, accumulators, glossary, examples) -> str`. Sections in fixed order: conventions, glossary, event types, metrics and accumulators, the table index, verified examples.
  **The index is grouped by `domain`** with a heading per group and one terse line per table (`db.table — grain`). At 120+ tables a flat list is unreadable for the model and for you. Hidden tables are excluded. Drop the grain line for low-traffic domains before ever dropping tables from the index — knowing a table exists matters more than knowing its grain.
  **Byte-stability rules, all of them load-bearing:**
  - Sort every collection by a stable key before rendering. Never iterate a dict or a query result in natural order.
  - **No timestamps, no row counts that move.** Round `row_count` to 2 significant figures (`≈220k`) so a live table does not invalidate the cache on every insert.
  - No f-string of anything derived from `datetime.now()`.
  - The function takes already-fetched rows and is pure, so the test can assert `render(x) == render(x)` and that two calls with rows in a different order produce identical bytes.
- [ ] **Step 2:** Cache the rendered string in-process with a `ai_catalog_ttl_s` TTL keyed on nothing (there is one catalog). Re-render on the timer; if the bytes are unchanged, keep the same string object.
- [ ] **Step 3:** `render_board_context(board, cards) -> str` — board name, then one line per card (`id · type · title · bound metric/query`). This goes **after** the cache breakpoint, in the user turn, because it changes whenever a card is added.
- [ ] **Step 4:** `SYSTEM_RULES` constant — spec §8b verbatim, as a module-level string so it is part of the stable prefix.
- [ ] **Step 5:** `examples.yaml` — 15–25 question/SQL pairs written by hand against the tables that have data, each one actually executed before it is committed. These are the highest-leverage accuracy input in the whole plan; spend real time here.
- [ ] **Step 6:** Tests: rendering twice is byte-identical; shuffling the input rows changes nothing; a row-count change from 221,851 to 221,999 changes nothing; tables are grouped by domain and hidden ones are absent; **the rendered length is under a 16,000-token ceiling with 120 synthetic tables in the fixture** (`len(s) // 4` as the estimate, with a comment that `count_tokens` is the accurate check when a key is available). Build that 120-table fixture now rather than testing against today's 35 — the ceiling is the point of the test.
- [ ] **Verify:** `python -m pytest tests/ai/test_prompt.py -q`.

### Task 13: The agent loop

**Files:** `ct_api/app/ai/agent.py`, `ct_api/app/ai/tools/__init__.py`, `ct_api/app/api/routes/atlas_assistant.py`, `ct_api/tests/ai/conftest.py`, `ct_api/tests/ai/test_agent.py`; delete `ct_api/app/atlas/intent.py`

- [ ] **Step 1:** `tools/__init__.py` — `TOOLS: dict[str, ToolDef]` where `ToolDef` is `(name, description, input_schema, fn, needs_write, strict)`. One registry, consumed by the agent and by FastMCP. Build the Anthropic `tools` list from it in **sorted name order** so the tool block is byte-stable for the cache.
- [ ] **Step 2:** `run_turn(db, ch, ch_ai, provider, session, board, text, *, stream: bool) -> AsyncIterator[Event]`. Use a manual loop, not an SDK tool runner: the runner does not auto-resume `pause_turn`, keeps its own hidden copy of history, is Anthropic-only, and we need per-call SSE events plus our own retry accounting. **The loop calls `provider.stream_turn(...)` and never imports a vendor SDK** — the Anthropic-specific request below lives in `providers/anthropic_p.py` (Task 8b Step 3) and is shown here so the details are recorded in one place:
  ```python
  messages = load_history(session) + [{"role": "user", "content": board_ctx + "\n\n" + text}]
  for round_ in range(settings.ai_max_tool_rounds):
      async with client.beta.messages.stream(
          model=settings.ai_model,
          max_tokens=16000,
          system=[{"type": "text", "text": HOT_CATALOG + SYSTEM_RULES,
                   "cache_control": {"type": "ephemeral"}}],
          thinking={"type": "adaptive", "display": "summarized"},
          output_config={"effort": settings.ai_effort},
          betas=["server-side-fallback-2026-07-01"],
          fallbacks="default",
          tools=tool_blocks,          # last entry carries cache_control
          messages=messages,
      ) as s:
          async for ev in s:
              ...                      # emit text deltas / thinking summaries as SSE
          msg = await s.get_final_message()
      messages.append({"role": "assistant", "content": msg.content})
      if msg.stop_reason == "refusal":
          yield Event.error("refusal", msg.stop_details.explanation); return
      if msg.stop_reason != "tool_use":
          break
      results = await asyncio.gather(*[execute(b) for b in msg.content if b.type == "tool_use"])
      messages.append({"role": "user", "content": results})   # ALL results in ONE message
  ```
  Four things that are easy to get wrong and must be exactly as above: **all** tool results go back in a **single** user message on Anthropic (splitting them trains the model out of parallel calls — note OpenAI requires the opposite, one `role:"tool"` message per call, which is why this belongs in the provider); `msg.content` is appended whole, never just the text (thinking and `tool_use` blocks must survive); `stop_reason == "refusal"` is checked **before** reading content; and `display: "summarized"` is set explicitly because the default on Opus 5 is `omitted`, which would show the user a long silent pause.

  **Provider-neutral rules in the loop itself:** read `provider.capabilities` and adjust — without `strict_tools`, run `validate_args` before executing and return a correctable `is_error` result on a mismatch; without `parallel_tools`, cap at one call per round and raise `max_tool_rounds` from the provider's config; without `server_fallbacks`, a refusal ends the turn as `error.kind="refusal"` with no retry.
- [ ] **Step 3:** `execute(block)` looks the tool up in `TOOLS`, runs it, and wraps the return as a `tool_result` block. **Any exception becomes `{"type": "tool_result", "tool_use_id": ..., "content": str(e), "is_error": True}`** — never a 500. Emit a `step` SSE event on start and on completion with a human label built per tool (`"Looked up Perform a Pick"`, `"Ran query · 0.4 s · 312 rows"`, `"Created card Picks by warehouse"`).
- [ ] **Step 4:** Persistence. Append the user turn at `seq = max+1` before the loop; append the assistant blocks after. One transaction per turn. On an exception mid-turn, still persist what completed so the transcript is not lost.
- [ ] **Step 5:** Rewire `atlas_assistant.py` to consume `run_turn(stream=False)` and collapse the event stream into the existing `{trace, reply, card, chips}` envelope — `trace` from the `step` labels, `card` from the last `card` event. **The UI contract does not change in this task**, so the existing `test_atlas_assistant.py` keeps passing with its expectations updated for real traces. Delete `app/atlas/intent.py`.
- [ ] **Step 6:** `tests/ai/conftest.py` — a `FakeProvider` implementing the protocol that replays a scripted list of `ProviderEvent`s (text-only; one tool call; parallel tool calls; a refusal; a mid-turn pause). Inject it with `app.dependency_overrides` the way `get_ch_query` is injected. Because the fake sits at the protocol boundary, **every agent test is provider-agnostic** and the vendor specifics are tested once in Task 8b. **No test in this repo may call a real API.**
- [ ] **Step 7:** Tests: a text-only turn yields reply and empty trace; a `bind_card` turn persists a card and yields it once; parallel tool calls produce one user message with both results (assert on the recorded request); a refusal yields `error.kind == "refusal"` and no content read; the message log is append-only and `seq` is contiguous; exceeding `ai_max_tool_rounds` ends with a clear error rather than looping.
- [ ] **Verify:** `python -m pytest tests/ai -q` and the full `python -m pytest -q`. Then, with a real key, `python scripts/ai_eval.py --yes` and **record the baseline scores in this plan's notes section** — every later phase is measured against it.

---

## Phase 3 — Streaming UI

### Task 14: SSE endpoint and sessions

**Files:** `ct_api/app/api/routes/atlas_assistant_stream.py`, `ct_api/app/schemas/ai.py`, `ct_api/app/main.py`

- [ ] **Step 1:** `POST /api/v1/assistant/stream` returning `StreamingResponse(media_type="text/event-stream")` with `Cache-Control: no-cache` and `X-Accel-Buffering: no` (nginx serves `ct_ui`; without this header the proxy buffers the whole stream and the UI shows nothing until the end). Body `{session_id?, board_id, text}`. Create the session when absent and emit `session` first.
- [ ] **Step 2:** Event contract, one JSON object per `data:` line — `session`, `step`, `text`, `sql`, `card`, `chips`, `done`, `error`. Every event carries `type`. Emit a comment heartbeat (`: ping`) every 15 s so idle proxies do not drop the connection during a long tool round.
- [ ] **Step 3:** `GET /assistant/sessions?board_id=`, `GET /assistant/sessions/{id}` (rendered for the UI: role, text, steps, sql, card refs — not raw blocks), `DELETE /assistant/sessions/{id}`.
- [ ] **Step 4:** `GET /assistant/suggestions?board_id=` — four starter prompts built from live metrics and the catalog, replacing the hardcoded retail `STARTER` array. Pure function over the fetched rows so it is unit-testable.
- [ ] **Step 5:** Register the router in `main.py`.
- [ ] **Verify:** `curl -N -X POST localhost:8001/api/v1/assistant/stream -H 'content-type: application/json' -d '{"board_id":"…","text":"how many tasks by status"}'` streams events in order and ends with `done`.

### Task 15: The chat panel

**Files:** `ct_ui/src/api/assistant.ts`, `ct_ui/src/hooks/useAssistant.ts`, `ct_ui/src/hooks/useChatSession.ts`, `ct_ui/src/components/chat/ChatPanel.tsx`, `Markdown.tsx`, `SqlDisclosure.tsx`, `ct_ui/src/types/chat.ts`, tests

- [ ] **Step 1:** `api/assistant.ts` — `streamAssistant(body, handlers)` using `fetch` + `response.body.getReader()` and a small SSE line parser (`EventSource` cannot POST). Must handle a chunk boundary mid-event: buffer until `\n\n`. Return an `abort()` so the panel can cancel.
- [ ] **Step 2:** `useAssistant` rewrite. **Delete the `STEP_MS`/`BADGE_MS` timer choreography entirely** — steps arrive as events and the card lands the moment the `card` event does. Keep the one-time `_new` badge, driven by a short timeout after the card is applied rather than by the trace length.
- [ ] **Step 3:** `useChatSession(boardId)` — holds the session id per board (Zustand, mirrored server-side), loads history on open, exposes `newConversation()`.
- [ ] **Step 4:** `Markdown.tsx` — a small renderer for bold, italic, inline code, fenced code, links, bullet and numbered lists, and simple tables. No new dependency; ~120 lines. Escape everything; render links as plain text with the URL visible rather than anchors, since the model's output is untrusted.
- [ ] **Step 5:** `SqlDisclosure.tsx` — collapsed by default, monospace, horizontally scrollable, with a copy button and the row count and elapsed time.
- [ ] **Step 6:** Error rendering per `error.kind`, each with its own sentence: refusal, timeout, clickhouse_error, validation_error, rate_limited, plus a generic fallback. Replace the single "Sorry — I could not build that just now."
- [ ] **Step 7:** Starter chips from `/assistant/suggestions`.
- [ ] **Step 8:** Tests — the SSE parser handles split chunks and a heartbeat; `useAssistant` applies a card on the event without waiting; markdown renders and escapes; each error kind shows its own message.
- [ ] **Verify:** `cd ct_ui && npm run test && npm run typecheck && npm run build`; then in the browser: ask a question, watch steps appear as they happen, expand the query, reload the page and see the conversation still there.

---

## Phase 4 — MCP

### Task 16: Mount FastMCP

**Files:** `ct_api/app/ai/mcp.py`, `ct_api/app/main.py`, `docs/docker-services.md`, `CLAUDE.md`

- [ ] **Step 1:** `mcp.py` — build a FastMCP app by iterating `TOOLS` and registering each with its existing name, description and JSON Schema. No tool is reimplemented.
- [ ] **Step 2:** Auth. **Target: OAuth against Azure Entra ID** (decided 2026-09-13), matching where the rest of the stack is heading. Build it as a pluggable verifier from the start so the switch is a config change, not a rewrite:
  - `AI_MCP_AUTH=entra` — validate the incoming JWT against the tenant's JWKS (`https://login.microsoftonline.com/<tenant>/discovery/v2.0/keys`), checking `iss`, `aud` (the app registration's application ID URI), `exp` and signature. Cache the JWKS with a TTL and refresh on an unknown `kid`. Map the token's app role or group claim to the tier: a read role exposes `needs_write == False` tools, a write role exposes all. Env: `AI_MCP_ENTRA_TENANT_ID`, `AI_MCP_ENTRA_AUDIENCE`, `AI_MCP_ENTRA_ROLE_RO`, `AI_MCP_ENTRA_ROLE_RW`.
  - `AI_MCP_AUTH=token` — the static-bearer path (`AI_MCP_TOKEN_RO` / `AI_MCP_TOKEN_RW`), **local development only**. Log a warning on startup whenever it is active.
  - `AI_MCP_AUTH` unset, or the selected mode's config incomplete -> **`/mcp` is not mounted at all**. Never fall through to anonymous. Assert this in a test; it is the kind of default that goes wrong quietly.
  - Entra is the same identity provider the UI will use, so the eventual end-to-end story is one token from the browser through `ct-api` to `/mcp`. Do not invent a second identity system in the meantime.
- [ ] **Step 3:** Mount at `/mcp` in `main.py`. In compose, keep `ct-api`'s published port bound to `127.0.0.1` so `/mcp` is not reachable off-host.
- [ ] **Step 4:** Document the setup line in `docs/docker-services.md` and `CLAUDE.md`:
  ```bash
  claude mcp add --transport http ct-beacon http://localhost:8001/mcp \
    --header "Authorization: Bearer $AI_MCP_TOKEN_RO"
  ```
- [ ] **Verify:** From a Claude Code session, `search_catalog` and `describe_table` return the same payloads the chat gets; a read-tier credential cannot call `bind_card`; an absent or expired credential is refused; with `AI_MCP_AUTH` unset the route 404s rather than serving anonymously. Against Entra, additionally: a token for the wrong audience is rejected, and an expired token is rejected after the JWKS cache has been warmed.

---

## Phase 5 — Catalog quality

### Task 17: Drafted descriptions and valid values

**Files:** `scripts/ai_catalog_bootstrap.py` (`--draft-descriptions`), `ct_api/app/api/routes/ai_catalog.py`, Config UI pages

- [ ] **Step 1:** `--draft-descriptions` — one request per table, batched, with the DDL, the feed description, the event-type description and the glossary as input; writes `description` for the table and every column with `verified=false`. Skip any row already `verified=true`. Print the estimated cost and require `--yes`.
  **Prioritise rather than drafting all ~10,000 columns.** Order: (a) every table, always — 120 table-level descriptions are cheap and carry most of the value; (b) columns with `role in ('key','measure','dimension')`, skipping `meta`; (c) tables that appear in the eval set or in `system.query_log` as actually queried. Support `--tables <pattern>` and `--max-cost <usd>`. Measure the eval delta after (a) alone before paying for (b) — the table layer may be most of the win.
- [ ] **Step 2:** Valid values from the `SCCT_VALIDVALDSC` feed where it maps to a column, populating `valid_values_ref` and `sample_values` with real code meanings. This is what turns `task_status = 'C'` into something the model can explain.
- [ ] **Step 3:** `ai_catalog.py` routes + Config UI pages for reviewing tables, columns, glossary and examples, with a verify toggle. Decide the host app first (spec §17 open item).
- [ ] **Step 4:** An example-verification job: re-run every `ai_query_examples.sql`, set `last_run_ok`, and unverify anything that now fails.
- [ ] **Verify:** Re-run `python scripts/ai_eval.py --yes` and compare against the Phase 2 baseline. **Target: ≥ 85 % value match on the warehouse questions.** If descriptions did not move the number, say so in the notes rather than assuming they helped.

### Task 18: Tune and document

- [ ] **Step 1:** From the eval's recorded token usage, set `ai_effort` per route — `low` for catalog-only questions, `medium` default, and measure whether `high` earns its cost on card building. Judge cost per completed task, not per request.
- [ ] **Step 1b:** Record the Anthropic baseline in the notes: value match, schema-selection precision, turns, cost, latency. This is the number every future provider must beat to earn support in Phase 6.
- [ ] **Step 2:** Confirm prompt caching is working: `cache_read_input_tokens > 0` on the second turn of every session. A zero means a silent invalidator got into the prefix; the usual suspect is a timestamp or an unsorted collection in `render_hot_catalog`.
- [ ] **Step 3:** Redis, if it has earned its place by now: per-owner token bucket `ct.ai.rate:<owner>`, cancel flag `ct.ai.cancel:<session>` polled by the SSE handler, 60 s `describe_table` cache. Skip any of these that the measured usage does not justify.
- [ ] **Step 4:** Update `CLAUDE.md` (directory table, the two assistant paths, the `ct_ai` user) and `docs/docker-services.md` (AI env vars, `/mcp`). Add a line to `docs/ai-assistant-summary.html`'s meta block recording that it shipped, and change the spec's status from Draft.

---

## Phase 6 — Additional providers (deferred)

Not started until Phases 1-5 are done and the Anthropic baseline is recorded.

### Task 19: OpenAI-compatible provider
- [ ] `openai_p.py` against a configurable `base_url` (covers OpenAI, LM Studio, Ollama, vLLM in one implementation). Tool results are one `role:"tool"` message per call; `reasoning_effort` only where the model accepts it; no explicit cache control; refusals arrive as ordinary content. Capabilities: `prompt_caching=False`, `server_fallbacks=False`, `strict_tools` from the model, `parallel_tools=True` for OpenAI proper but **`False` by default for a local `base_url`** — local runtimes often claim support and then emit malformed parallel calls.

### Task 20: Gemini provider
- [ ] `gemini_p.py` with the down-converted tool schema (inline `$ref`, collapse `oneOf`, drop unsupported keywords), `functionResponse` parts, safety ratings mapped to a refusal.

### Task 21: Decide what is supported
- [ ] Run the eval per provider (`--provider <id>`) and publish the table. Supported versus merely configurable is decided from those numbers, not in advance.

---

## Out of scope for this plan (tracked for later)

- Form cards and any write-back to DB2 — needs auth, a confirmation gate, and an audit trail.
- Vector RAG / embeddings. The catalog rows carry `search_text` so this is additive when a prose corpus exists.
- Multi-user auth; the `owner` columns are present and defaulted.
- Assistant-generated alerts and scheduled digests (Managed Agents scheduled deployments are the natural fit).
- `RATE` measure semantics — still raises in `app/metrics/sql.py`; the assistant refuses to create one.
- Measure pre-aggregation (`accumulators.preaggregate` exists; nothing acts on it).

---

## Notes and findings

### Progress

| Task | State | Notes |
|---|---|---|
| 1 Read-only ClickHouse user | **done** | Not a `users.d` XML file in the end -- see finding 1 |
| 2 SQL guard | **done** | 44 tests |
| 3 Catalogue / chat / provider tables | **done** | 11 tests; verified against real Postgres |
| 4 Search ranking | **done** | 22 tests |
| 5 Retype mistyped event fields | **done** | See finding 3 |
| 5b Repoint `public` feeds, drop `public` | **done** | See finding 5 |
| 6 Catalogue bootstrap | **done** | 33 tables, 1,613 columns; see finding 6 |
| 7 Eval set | **done** | 30 cases, 18 ground-truth queries verified |
| 8 Settings + ch_ai client | **done** | |
| 8b Provider layer | **done** | Anthropic only; seam tested via capability overrides |
| 9 Catalogue tools | **done** | |
| 10 Measure/metric tools | **done** | `compute_values` extracted from the route |
| 11 SQL tools + table card | **done** | `TableCardLive` landed with phase 3 |
| 12 Prompt renderer | **done** | ~3.3k tokens at 120 tables, well inside budget |
| 13 Agent loop | **done** | Behind the unchanged endpoint; keyword matcher deleted |
| 14 SSE endpoint + sessions | **done** | |
| 15 Chat panel | **done** | Timer choreography removed |

Suites: `ct_api` **424 passing**, `ct_ui` **228 passing**. **Phases 1-3 complete.**

**Outstanding:** the eval baseline run, which needs an `ANTHROPIC_API_KEY` — none is configured on this machine, so no turn has ever reached a real model. Everything is tested against a fake provider at the protocol boundary.

Decisions taken since the spec was written: catalogue review pages live in the **Config UI**;
the two `ct_warehouse` feeds are **repointed** rather than a third database being created;
**Claude only** for now, with the provider protocol still built (plan header).

### Findings

1. **A `<databases>` allowlist inside a `users.d` user stops ClickHouse booting.** The first
   attempt at the `ct_ai` user followed the plan literally and put `<databases><ct/>...</databases>`
   in `clickhouse/users.d/ct-ai-user.xml`. That element is *row-policy* syntax, not an access
   list, and the server crash-looped -- `docker compose ps` alternated running/restarting with
   nothing conclusive in the log. Isolated by moving the file aside and restarting.
   **Resolution:** create the user in SQL instead (`clickhouse/access/ct_ai_user.sql`, applied by
   `scripts/ch_apply_access.sh`, mirroring `ch_apply_views.sh`). `GRANT SELECT ON <db>.*` gives
   the real per-database allowlist the XML could not express. Verified: reads work on the three
   granted databases; `public`, `system.query_log`, DDL, INSERT and SET are all denied.
   **Consequence for the runbook:** SQL-created access entities live in the `clickhouse-data`
   volume, not in the repo, so `scripts/ch_apply_access.sh` must be re-run after a volume rebuild.

2. **`BigInteger` primary keys do not autoincrement on SQLite.** `atlas_chat_messages.id` failed
   with `NOT NULL constraint failed` under the test fixture while being correct on Postgres.
   Fixed with `BigInteger().with_variant(Integer, "sqlite")`; confirmed as `BIGSERIAL` with a
   working sequence on Postgres via a live insert. Worth remembering for any future table here --
   the SQLite test path will not catch a missing sequence, it will *invent* one.

3. **Four event fields were mistyped, not one.** The spec flagged `Pick Qty`; the audit found
   `Picked Weight` as well (both `string` -> `number`) and two timestamps stored as text,
   `PR Arrived.arrive_date_time` and `PR Booked.schd_date_time` (`string` -> `date`).
   `Shipment Line`'s quantities were already correct. Before: `sum(pick_qty)` returned
   `Illegal type String of argument for aggregate function sum` -- which is why the `pick_qty`
   and `pick_qty_section` measures had never produced a number. After retyping and dropping
   the four tables, `ct-writer` rebuilt them within one reconcile with `Nullable(Float64)` /
   `Nullable(DateTime64(3))`, `perform_a_pick_current` and its MV returned automatically, and
   `sum(pick_qty)` returns NULL over the empty table rather than raising. Lifecycle views were
   re-applied with `scripts/ch_apply_views.sh` afterwards.
   **Note for when events start flowing:** this was free only because every `ct_events` table
   held 0 rows. The same change later needs a backfill.

5. **The nine `public` feeds were repointed before the drop, and `ct_warehouse` never existed.**
   All nine now target `ct_master`, including the two (`SCCT_VALIDVALDSC`, `scwt_section`) whose
   `target_config.database` named `ct_warehouse` -- a database that had never been created, so
   those feeds had never landed anywhere. `SCCT_VALIDVALDSC` is the valid-values source Phase 5
   needs, so this was blocking that too.
   Before dropping: every `public` table had a `ct_master` counterpart with an identical row
   count (196,538 both ways for `item_master_raw`/`_current`), no code referenced `public.`, and
   no feed targeted it. `DROP DATABASE public` done; `ct_master` and `/values` verified after.
   **Note:** `target_schema` and `target_config.database` are two fields that can disagree, and
   only the first one is read by the sink. Worth a validator so they cannot drift again.

6. **The column classifier had a bug that would have misled the model on every task query.**
   In CSnx a String `*_time` is a clock time -- `scwt_task.complete_time` is `'08:46:59'`
   beside `complete_date` -- while genuine durations (`total_act_time`) are `Decimal(18,4)`.
   Treating `_time` as a measure emitted `toFloat64OrNull(complete_time)`, which returns
   NULL on every row: worse than no hint, because the model would trust it and answer zero.
   Those columns are now classified `time` with a combining cast
   (`parseDateTimeBestEffortOrNull(concat(toString(x_date), ' ', x_time))`), verified
   against live data. The rules moved to `app/ai/catalog_rules.py` with 27 tests, because
   a wrong rule here is repeated confidently across ~10,000 columns rather than failing.

7. **Two catalogue refinements the plan did not call for**, both needed at 33 tables and
   more so at 120: views must inherit their base table's domain (`v_scwt_task` -> labour)
   or the *preferred* read path falls through to `other`; and `domains.yaml` needs a
   `hidden` list, because a legacy table like `ct_events.events` is worse than absent --
   the model cannot tell a superseded table from a live one.

8. **One eval case is a weak discriminator today.** `history_not_latest_state` expects
   `scwt_task_raw` to differ from the current view, but both hold 221,851 rows: the seed
   loaded one row per task and nothing has been updated since. Only the `tables` check
   discriminates until live CDC updates flow. Recorded in the case itself.

9. **The prompt is far smaller than budgeted.** Measured at a synthetic 120 tables: the
   table index is ~1,942 tokens and the whole prefix ~3,341, against a planned 8-14k.
   The headroom means column descriptions (phase 5) can be richer than assumed, and the
   plan's fallback of dropping grain lines for low-traffic domains is not needed.

10. **Two small model/schema gaps surfaced while wiring the tools.** Measure filters are
    validated against *slugged* names because that is what the compiled SQL emits, so a
    filter written with the display name ("Pick Qty" rather than `pick_qty`) was being
    rejected as unparseable. And making `table` a settable card type meant `BLANK_DATA`
    needed a table shape, or switching a card to it raised a KeyError.

11. **A stored query has to be re-validated on read, not just on write.** A table card
    outlives the catalogue state it was created against: hide a table and every card
    built on it must stop working. The endpoint re-runs the guard on every request, and
    there is a test for exactly that.

12. **Two SSE details decide whether the panel looks alive or hung.** `X-Accel-Buffering: no`,
    because nginx serves `ct_ui` and proxies the API, and without it the whole response is
    buffered until the turn ends. And a comment heartbeat, so an idle proxy does not drop
    the connection during a long tool round. The stream also has to terminate with `done`
    on every path including an unconfigured provider, or the panel waits forever.

13. **The chunk boundary is the SSE parser's only real problem.** A network chunk can
    split an event anywhere, including inside the `

` separator. The parser is exported
    separately from the transport so both cases have direct tests.

14. **No Node toolchain on this machine.** `npm`/`node` are not installed; the UI is
    typechecked, tested and built inside `node:20-alpine` against a bind mount, which is
    what the Dockerfile does anyway. Worth knowing before anyone tries `npm run test`.

4. **Search ranking needed two things the plan did not anticipate**, both now tested:
   tokenising must split `snake_case`/`camelCase` so `pick_qty` matches a question about "pick
   quantity", and naive singularisation is required because schemas are named in the singular
   while people ask in the plural -- "how many PRs arrived" scored zero against the `PR`
   glossary term until that was added.
