# Design: ct_ui — Atlas Ops Manager Dashboard (First Slice)

**Date:** 2026-06-09
**Status:** Approved (brainstorm) — pending implementation plan
**Source design handoff:** `Managers UI/design_handoff_atlas_ops/` (README + CLAUDE.md + `01`–`07` + screenshots)

## 1. Overview

Atlas Ops is a **manager-facing operational UI** for Control Tower — a distinct product
from the existing `ct_config` admin tool. Managers compose **boards** (canvases) of
**cards** (KPIs, line/bar/donut charts, query tables, dynamic data-entry forms), either
by picking from a card library or by asking an **AI assistant** in plain language. A
navbar **alerts center** surfaces operational exceptions with drill-down detail and
recommended actions.

The design handoff is **high-fidelity**: exact color/type/spacing/shadow/motion tokens,
three switchable themes (Calm / Precise / Soft, default **Calm**), and reference
screenshots. The HTML/Babel prototype in `source/` is a **visual reference only** — its
in-browser-Babel and `window`-global module pattern must NOT be ported.

It is called `ct_ui` (not "dashboard") because it does more than display data — it has
data-entry forms, an assistant, and actionable alerts.

## 2. Scope

This spec covers the **first slice**. The goal is a faithful, reviewable rebuild of the
shell, cards, interactions, alerts, and a stubbed assistant — with real persistence of
board/card structure — while deferring live data, real LLM, and auth to later slices.

### In scope (first slice)
- New standalone `ct_ui` React app (own container, own token/theme layer, all 3 themes).
- New FastAPI routers inside the existing `ct_api`; new Alembic-managed tables in the
  `ct_config` Cloud SQL database.
- Boards/cards CRUD with **persisted layout** (order + span) across reload.
- All card types rendered from **seeded card values** (KPI numbers, chart series).
- Alerts center (bell + dropdown + drill-down drawer) with per-user read-state.
- AI assistant chat UI wired to a **server-side stub** endpoint that honors the full UX
  contract (reasoning trace → card lands on board → "AI" badge / fallback chips).
- Logistics/retail seed data, used **as-is** from the prototype (`data.jsx`).

### Explicitly deferred (later slices)
- Live CT-metric querying + data catalog / semantic layer (cards stay seeded).
- Real Claude LLM tool-calling (`create_card` / `create_form`) behind the same endpoint.
- Auth / multi-user (first slice uses a single hardcoded user, "Maya Okafor"; tables
  already carry an `owner`/`user` column so auth is additive later).
- Real alert-rules engine, sharing/permissions, mobile slide-over drawers, exhaustive
  accessibility pass (a11y basics are included).

## 3. Architecture

```
┌─────────────────┐     HTTP/JSON      ┌──────────────────────────┐
│  ct_ui (React)  │ ───────────────▶   │  ct_api (FastAPI)        │
│  Vite, :5174    │   TanStack Query   │  new routers:            │
│  100vh shell    │                    │   /boards /cards         │
│  3 themes       │ ◀───────────────   │   /alerts /assistant     │
└─────────────────┘                    │   /catalog (later)       │
                                       └───────────┬──────────────┘
                                                   │ async SQLAlchemy
                                                   ▼
                                       Cloud SQL  ct_config DB
                                       (new tables: boards, cards,
                                        alerts, alert_reads, user_prefs)
```

- **`ct_ui`**: React 19 + TS + Vite, own container, **port 5174** (avoids the `ct_config`
  5173 clash). Own `tokens.css` porting `02-design-tokens.md` verbatim — all 3 themes via
  `data-theme` on `<html>`, density via `data-density`, accent retinting via `--accent`
  (deriving `--accent-strong/-soft/-softer/-ring`). Reuses the dep set already in
  `ct_config`: TanStack Query, Zustand, react-hook-form, zod, lucide-react.
- **Backend**: new routers inside the existing `ct_api` (no new service). New tables in
  the `ct_config` DB via Alembic. Reuses async SQLAlchemy + asyncpg + Cloud SQL connector.
- **Charts**: **port the dependency-free SVG primitives** from `source/charts.jsx`
  (Sparkline, LineChart, BarChart, Donut). They match the screenshots exactly, read colors
  from CSS vars (so theming/accent retinting "just work"), and add zero dependencies. Data
  shapes map cleanly to Recharts/visx if a swap is ever wanted.
- **Drag-reorder**: **dnd-kit** (the one new dependency) — keyboard + touch accessible.
  Preserve handle-only drag, dim-source (0.35 opacity), 2px accent drop indicator.
- **Icons**: port `source/icons.jsx` into a single `<Icon name=…>` stroke-icon registry
  (`currentColor`); lucide-react covers any gaps.

## 4. Backend data model & API

### Tables (Alembic migration, `ct_config` DB)

```
boards (id uuid pk, name, icon, position int, owner, created_at, updated_at)
cards  (id uuid pk, board_id fk → boards, key, type, title, subtitle,
        icon, span int, position int, data jsonb, created_at, updated_at)
alerts (id uuid pk, sev, icon, title, meta, time_label, detail jsonb)
alert_reads (alert_id fk → alerts, "user", read_at)   -- per-user unread state
user_prefs  ("user" pk, theme, accent, density, chat_side,
             rail_open, chat_open, dotgrid)
```

- `cards.data` is JSONB holding the type-specific payload (the envelope in `03`).
- `cards.type ∈ {kpi, line, bar, donut, table, form}`; `span ∈ {1,2}`.
- `alerts.detail` is JSONB matching the `detail` block in `05` (summary, stats, series,
  seriesLabel, actions).
- Ordering is explicit `position` integers on both boards and cards.

### API surface (Pydantic v2; mirrors `06`)

```
GET   /boards                  → Board[] (with cards)
POST  /boards                  → Board
GET   /boards/:id/cards        → Card[]
POST  /boards/:id/cards        → Card     (body: {key} from the library)
PATCH /boards/:id/cards        → reorder + membership (array of {id, position})
PATCH /cards/:id               → edit / "refresh" (re-seed data)
DELETE /cards/:id
GET   /alerts                  → Alert[] (+ unread flag per current user)
PATCH /alerts/:id/read
PATCH /alerts/read-all
GET   /prefs   ·  PATCH /prefs
POST  /assistant/message       → { trace[], card? | form? | reply+chips }
```

- **Shared card-instantiation logic lives server-side**: a library `key` → seeded card
  payload mapping (ported from `data.jsx` `instantiate`/`LIBRARY`/form templates) is the
  single source of truth, used by both `POST /boards/:id/cards` and `/assistant/message`.
- **`POST /assistant/message` (stub)**: deterministic phrase → library-key resolver
  server-side, returning the exact envelope a future LLM layer will return
  (`{trace[], card?|form?|reply+chips}`). The UI contract never changes when the real LLM
  replaces the resolver internals.

## 5. Frontend structure

```
ct_ui/src/
  app/          AppShell, providers (QueryClient, theme effect), toast host
  styles/       tokens.css (3 themes + density), globals.css, keyframes
  components/
    ui/         Button, IconButton, Pill, Popover, Drawer, Modal, Toast, Icon
    charts/     Sparkline, LineChart, BarChart, Donut  (ported SVG)
    cards/      CardShell, KpiCard, LineCard, BarCard, DonutCard, TableCard,
                FormCard, CardBody (the type switch)
    board/      Board, BoardGrid (dnd-kit), AddCardMenu, ExpandModal
    chat/       ChatPanel, MessageList, ReasoningTrace, Composer
    alerts/     AlertsBell, AlertsDropdown, AlertDetailDrawer
  lib/          api client, formatters, types
  store/        zustand slices: ui/prefs; server state via TanStack Query
  types/        Card, Board, Alert, Message
```

### State split
- **Server data** (boards, cards, alerts) → **TanStack Query**, with optimistic updates on
  reorder / add / remove / duplicate.
- **Ephemeral UI state** → **Zustand**: open alert drawer id, chat open/closed, theme &
  prefs, the one-time "AI badge" card id, toasts.

### Card contract
Every card conforms to the `03` envelope: `{ id, key, type, title, subtitle?, icon?,
span, data, _new? }`. A new card type = new `type` value + renderer in `cards/` + a
`CardBody` switch case. Card definitions persist as structure + seeded `data`; "Refresh"
re-seeds for now and becomes a live re-query later.

## 6. Build order

Each step is independently reviewable:

1. Token layer + `Icon` + `ui/` primitives (Button, Pill, Popover, Drawer, Modal, Toast).
2. Chart primitives → card renderers → `CardShell` (header, hover drag handle, ⋯ menu).
3. `Board` + `BoardGrid` + dnd-kit reorder + `AddCardMenu` library popover + `ExpandModal`.
4. App shell: top nav, left rail, board switching, toasts, theme/prefs persistence.
5. Alerts: bell + dropdown + detail drawer + read-state.
6. Chat panel UI + reasoning-trace animation, wired to the stub `/assistant/message`.
7. Backend: Alembic tables, routers, seed script (boards/cards/alerts from `data.jsx`),
   stub resolver.

(Backend steps may begin in parallel once the API shape is fixed; the frontend can develop
against the documented contract.)

## 7. Conventions (from the handoff CLAUDE.md)

- **Tokens are law** — no hard-coded hex in components; everything from `tokens.css`.
  Numbers use `tabular-nums`.
- **Theme switching** = `document.documentElement.dataset.theme`; density via
  `data-density`. Accent change derives the `--accent-*` family.
- **Fonts**: Hanken Grotesk (UI) + IBM Plex Mono (numbers/meta/eyebrows), self-hosted.
- **Motion**: reuse the named keyframes (`card-land`, `slide-in-right`, `pop-in`,
  `fade-in`, `dot-bounce`, `shimmer`) + easing `cubic-bezier(.2,.8,.2,1)`; hovers
  120–160ms. Gate on `prefers-reduced-motion`.
- **Accessibility basics**: `aria-label` on icon buttons, focus traps in Drawer/Modal,
  `aria-live` on toasts + reasoning trace, keyboard DnD via dnd-kit.
- **Z-index ladder**: nav 30 · card menu 40 · library popover 45 · alerts dropdown 50 ·
  drawer scrim/drawer 60/61 · modal 70 · toasts 90.

## 8. Definition of Done (first slice)

Calm theme, matched to the prototype:
- A board renders KPI + line + bar + donut + table cards.
- Add (from library), remove, reorder (drag), duplicate, and fullscreen cards all work,
  and the layout (order + span) **persists across reload**.
- The bell opens a working alerts drawer with per-user read-state.
- The chat plays a reasoning trace and lands a card on the board with the one-time
  "AI" badge (driven by the stub endpoint).
- All 3 themes + accent retinting toggle correctly.

## 9. Decisions confirmed during brainstorm

| Decision | Choice |
|----------|--------|
| Placement | New standalone `ct_ui` app + new routers in existing `ct_api` |
| First-slice persistence | Postgres-backed structure, **seeded** card values |
| Assistant | Server-side stub honoring the UX contract (no LLM yet) |
| Seed domain | Keep the handoff's logistics/retail seed as-is |
| Charts | Port the dependency-free SVG primitives (no Recharts) |
| DB | New tables in the existing `ct_config` DB |
| ct_ui port | 5174 |

## 10. Open items for later stakeholder confirmation

- Production theme (default **Calm**) and whether end-users may switch themes.
- LLM provider + how the data catalog / semantic layer is exposed to it.
- Sharing/permissions model (personal vs team boards; "Shared with me").
- Mobile strategy (rail + chat likely become slide-over drawers).
