# ct_ui App Shell + Prefs Implementation Plan (Plan 5 of 7)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Build the real Atlas Ops app shell — the 100vh three-region layout (top nav · left rail + board · collapsible chat dock), the left rail board switcher + "New board", and a Settings popover that persists theme/accent/density/chat-side/dot-grid to `/prefs` — wrapping the Plan 4 `Board` and replacing the temporary `<select>` host.

**Architecture:** Presentational shell components (`TopNav`, `LeftRail`, `SettingsPopover`, `ChatDock`) composed by `AppShell`, which takes the loaded boards + prefs + callbacks as props (so it's unit-testable without a live API). `App.tsx` becomes the thin data host: it wires the Plan 4 hooks and a single `setPref(patch)` that optimistically updates the prefs cache, re-applies the theme (`applyTheme`), and persists via `useUpdatePrefs`. Layout state (rail open, chat open, chat side, dot grid) is driven entirely by the persisted `Prefs`; only the active board id and the Settings-open flag are ephemeral. The alerts bell and the chat-dock body are composition slots — Plan 6 supplies the real `AlertsBell`, Plan 7 the real `ChatPanel`.

**Tech Stack:** React 19, TypeScript, TanStack Query 5 (optimistic `setQueryData`), Vitest + @testing-library/react. Builds on Plans 2-4 (ui primitives, `applyTheme`, `Board`, `useBoards`/`usePrefs`/`useCreateBoard`/`useUpdatePrefs`).

**Spec:** `docs/superpowers/specs/2026-06-09-ct-ui-atlas-ops-design.md` (§ layout `01`, tokens/themes `02`, state `06`). Plan 4 (data + Board) is merged. The prototype shell is `Managers UI/design_handoff_atlas_ops/source/app.jsx`; shell CSS is in `.../components.css`.

> **Source-of-fidelity:** `app.jsx` (shell/nav/rail structure + the prefs/theme effect), `components.css` (`.topnav`/`.brand`/`.cmd-bar`/`.chat-toggle`/`.avatar`/`.rail*`/`.chat-dock`/`.chat-collapse`/`.ai-orb`). The prototype's `tweaks-panel.jsx` is a design-tool host widget — NOT ported; we build a real Settings popover instead.

---

## Decisions

- **Prefs are the single source of layout truth.** `rail_open`, `chat_open`, `chat_side`, `dotgrid`, `theme`, `accent`, `density` all live in `/prefs`. Toggling the rail/assistant or changing a setting calls `setPref(patch)`, which: (1) `queryClient.setQueryData(['prefs'], merged)` for instant UI, (2) `applyTheme(...)` if theme/accent/density changed, (3) `useUpdatePrefs().mutate(patch)` to persist. This avoids refetch lag on layout toggles.
- **Shell data attributes** (`data-chat`/`data-chatside`/`data-dotgrid`) are rendered declaratively on the `.app-shell` div from prefs; `data-theme`/`data-density` + accent vars are set imperatively on `<html>` by `applyTheme` (Plan 2).
- **Composition slots:** `TopNav` takes an `alertsSlot` (Plan 5 passes a placeholder bell `IconButton`; Plan 6 passes `AlertsBell`). `AppShell` renders a `ChatDock` placeholder (Plan 7 replaces its body with the real `ChatPanel`). The command bar + assistant toggle already open/close the dock.
- **Inert-until-later:** the search icon and the placeholder bell render but do nothing yet (commented). The command bar opens the chat dock.
- **`App.tsx` stays the data host** (queries + mutations), now rendering `<AppShell>…<Board/></AppShell>` instead of the temp `<select>`.

## File Structure

**Create (under `ct_ui/src/`):**
- `components/shell/shell.css` — shell + rail + chat-dock + settings + responsive (ported)
- `components/shell/SettingsPopover.tsx` — theme/accent/density/chat-side/dot-grid controls
- `components/shell/TopNav.tsx` — top nav (owns the Settings popover)
- `components/shell/LeftRail.tsx` — board list + New board + pinned
- `components/shell/ChatDock.tsx` — collapsible dock placeholder (Plan 7 fills the body)
- `components/shell/AppShell.tsx` — composes the three regions
- Tests beside each.

**Modify:**
- `ct_ui/src/index.css` — `@import './components/shell/shell.css';`
- `ct_ui/src/App.tsx` — thin data host rendering `<AppShell>…<Board/></AppShell>` (remove the temp `<select>`)

---

## Task 1: Shell CSS

**Files:** create `ct_ui/src/components/shell/shell.css`; modify `ct_ui/src/index.css`.

- [ ] **Step 1: Create `ct_ui/src/components/shell/shell.css`** (ported verbatim from the prototype's components.css shell/rail/chat sections; the chat-dock body message/input rules are deferred to Plan 7 — only the dock shell is here; plus a new `.settings-pop`):
```css
/* ---------- shell ---------- */
.app-shell { display: flex; flex-direction: column; height: 100vh; overflow: hidden; }
.app-body { flex: 1; display: flex; min-height: 0; }
.main-area { flex: 1; min-width: 0; display: flex; }

.topnav {
  height: var(--nav-h); flex: none; display: flex; align-items: center; gap: 16px;
  padding: 0 14px; background: var(--surface); border-bottom: 1px solid var(--border); z-index: 30;
}
.brand { display: flex; align-items: center; gap: 9px; }
.brand-mark {
  width: 28px; height: 28px; border-radius: 8px; background: var(--gray-900); color: #fff;
  display: grid; place-items: center; font-weight: 800; font-size: 15px; letter-spacing: -.02em;
}
[data-theme="soft"] .brand-mark { background: var(--accent); }
.brand-name { font-size: 15px; font-weight: 700; letter-spacing: -.02em; white-space: nowrap; }

.cmd-bar {
  flex: 1; max-width: 540px; margin: 0 auto; display: flex; align-items: center; gap: 9px;
  height: 36px; padding: 0 12px; border-radius: 999px; border: 1px solid var(--border-strong);
  background: var(--surface-2); color: var(--text-faint); font-size: 13px; transition: border-color .14s, background .14s;
}
[data-theme="precise"] .cmd-bar { border-radius: var(--radius-sm); }
.cmd-bar:hover { border-color: var(--accent); background: var(--surface); }
.cmd-bar span:nth-child(2) { flex: 1; text-align: left; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }
.kbd { font-family: var(--font-mono); font-size: 10.5px; padding: 2px 6px; border-radius: 5px; background: var(--gray-100); color: var(--text-soft); border: 1px solid var(--border); }

.chat-toggle {
  display: inline-flex; align-items: center; gap: 7px; height: 34px; padding: 0 13px; border-radius: var(--radius-sm);
  border: 1px solid var(--border-strong); background: var(--surface); color: var(--text-soft); font-size: 13px; font-weight: 600;
  transition: all .14s;
}
.chat-toggle:hover { border-color: var(--accent); color: var(--accent-strong); }
.chat-toggle.on { background: var(--accent-soft); border-color: var(--accent-ring); color: var(--accent-strong); }
.avatar {
  width: 34px; height: 34px; border-radius: 999px; flex: none; display: grid; place-items: center; margin-left: 4px;
  background: linear-gradient(135deg, var(--accent), oklch(0.5 0.14 280)); color: #fff; font-size: 12.5px; font-weight: 700;
}

/* ---------- left rail ---------- */
.rail {
  width: var(--rail-w); flex: none; background: var(--surface); border-right: 1px solid var(--border);
  display: flex; flex-direction: column; padding: 14px 10px; transition: width .2s, padding .2s; overflow: hidden;
}
.rail[data-open="false"] { width: 0; padding: 14px 0; border-right-color: transparent; }
.rail-section { font-size: 10.5px; color: var(--text-faint); padding: 4px 10px 8px; }
.rail-list { display: flex; flex-direction: column; gap: 2px; overflow-y: auto; }
.rail-item {
  display: flex; align-items: center; gap: 10px; padding: 8px 10px; border-radius: var(--radius-sm);
  border: none; background: transparent; color: var(--text-soft); font-size: 13.5px; font-weight: 500; transition: background .12s, color .12s;
}
.rail-item:hover { background: var(--gray-100); color: var(--text); }
.rail-item.active { background: var(--accent-soft); color: var(--accent-strong); font-weight: 600; }
.rail-item.active svg { color: var(--accent); }
.rail-count { font-size: 11px; font-family: var(--font-mono); color: var(--text-faint); background: var(--gray-100); padding: 1px 6px; border-radius: 999px; }
.rail-item.active .rail-count { background: var(--surface); color: var(--accent-strong); }
.rail-add {
  display: flex; align-items: center; gap: 9px; padding: 8px 10px; margin-top: 4px; border-radius: var(--radius-sm);
  border: 1px dashed var(--border-strong); background: transparent; color: var(--text-faint); font-size: 13px; font-weight: 500; transition: all .12s;
}
.rail-add:hover { border-color: var(--accent); color: var(--accent-strong); background: var(--accent-softer); }
.rail-foot { margin-top: auto; padding-top: 12px; border-top: 1px solid var(--border); display: flex; flex-direction: column; gap: 2px; }

/* ---------- chat dock (shell only; the panel body is Plan 7) ---------- */
.chat-dock { flex: none; position: relative; display: flex; }
.app-shell[data-chatside="left"] .chat-dock { order: -1; }
.chat-panel {
  width: var(--chat-w); flex: none; height: 100%; display: flex; flex-direction: column;
  background: var(--surface); border-left: 1px solid var(--border);
}
.app-shell[data-chatside="left"] .chat-panel { border-left: none; border-right: 1px solid var(--border); }
.chat-head {
  flex: none; display: flex; align-items: center; justify-content: space-between;
  padding: 12px 14px; border-bottom: 1px solid var(--border);
}
.ai-orb {
  width: 30px; height: 30px; border-radius: 9px; flex: none; display: grid; place-items: center; color: #fff;
  background: linear-gradient(135deg, var(--accent), oklch(0.52 0.15 282));
  box-shadow: 0 2px 8px var(--accent-ring);
}
.ai-orb.lg { width: 52px; height: 52px; border-radius: 16px; }
.chat-collapse {
  position: absolute; left: -13px; top: 50%; transform: translateY(-50%); z-index: 5;
  width: 26px; height: 42px; border-radius: 8px; border: 1px solid var(--border); background: var(--surface);
  color: var(--text-soft); display: grid; place-items: center; box-shadow: var(--shadow-card);
}
.app-shell[data-chatside="left"] .chat-collapse { left: auto; right: -13px; }
.chat-collapse:hover { color: var(--accent); border-color: var(--accent); }

/* ---------- settings popover ---------- */
.settings-pop {
  position: absolute; right: 0; top: calc(100% + 8px); z-index: 45; width: 260px;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius);
  box-shadow: var(--shadow-pop); padding: 12px; display: flex; flex-direction: column; gap: 12px;
}
.set-row { display: flex; flex-direction: column; gap: 6px; }
.set-row-h { flex-direction: row; align-items: center; justify-content: space-between; }
.set-seg { display: flex; gap: 4px; }
.set-seg button {
  flex: 1; padding: 6px 8px; border-radius: var(--radius-sm); font-size: 12px; font-weight: 500; text-transform: capitalize;
  border: 1px solid var(--border-strong); background: var(--surface); color: var(--text-soft); transition: all .12s;
}
.set-seg button.on { border-color: var(--accent); background: var(--accent-soft); color: var(--accent-strong); }
.set-swatches { display: flex; gap: 7px; }
.set-swatch { width: 28px; height: 28px; border-radius: 8px; border: 2px solid transparent; cursor: pointer; padding: 0; }
.set-swatch.on { border-color: var(--text); box-shadow: 0 0 0 2px var(--surface) inset; }
.set-toggle { width: 34px; height: 20px; border-radius: 999px; border: none; background: var(--gray-300); position: relative; transition: background .14s; flex: none; }
.set-toggle.on { background: var(--accent); }
.set-toggle i { position: absolute; top: 2px; left: 2px; width: 16px; height: 16px; border-radius: 999px; background: #fff; transition: transform .14s; }
.set-toggle.on i { transform: translateX(14px); }

/* ---------- responsive ---------- */
@media (max-width: 1180px) { .cmd-bar { display: none; } }
@media (max-width: 720px) { .chat-toggle span { display: none; } }
```

- [ ] **Step 2: Add to `ct_ui/src/index.css`** (after the board.css import):
```css
@import './components/shell/shell.css';
```

- [ ] **Step 3: Verify it builds**

Run: `cd ct_ui && npm run build`
Expected: clean (CSS-only change; no JS yet).

- [ ] **Step 4: Commit**
```bash
git add ct_ui/src/components/shell/shell.css ct_ui/src/index.css
git commit -m "feat(ct_ui): shell + rail + chat-dock + settings styles"
```

---

## Task 2: SettingsPopover

**Files:** create `ct_ui/src/components/shell/SettingsPopover.tsx`, `ct_ui/src/components/shell/SettingsPopover.test.tsx`.

The 5 accent presets are the design tokens (`02-design-tokens.md`).

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/shell/SettingsPopover.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { SettingsPopover } from './SettingsPopover'
import type { Prefs } from '../../types/board'

const PREFS: Prefs = { theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }

describe('SettingsPopover', () => {
  it('marks the current theme/density/chat-side as active', () => {
    render(<SettingsPopover prefs={PREFS} onChange={vi.fn()} onClose={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'calm' })).toHaveClass('on')
    expect(screen.getByRole('button', { name: 'comfortable' })).toHaveClass('on')
    expect(screen.getByRole('button', { name: 'right' })).toHaveClass('on')
  })
  it('emits a patch when a theme option is chosen', async () => {
    const onChange = vi.fn()
    render(<SettingsPopover prefs={PREFS} onChange={onChange} onClose={vi.fn()} />)
    await userEvent.click(screen.getByRole('button', { name: 'precise' }))
    expect(onChange).toHaveBeenCalledWith({ theme: 'precise' })
  })
  it('emits accent + dot-grid patches', async () => {
    const onChange = vi.fn()
    render(<SettingsPopover prefs={PREFS} onChange={onChange} onClose={vi.fn()} />)
    const swatches = screen.getAllByLabelText(/accent/i)
    await userEvent.click(swatches[1])
    expect(onChange).toHaveBeenCalledWith({ accent: 'oklch(0.55 0.13 215)' })
    await userEvent.click(screen.getByRole('switch', { name: /dotted grid/i }))
    expect(onChange).toHaveBeenCalledWith({ dotgrid: true })
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/shell/SettingsPopover.test.tsx`
Expected: FAIL — cannot resolve `./SettingsPopover`.

- [ ] **Step 3: Implement `ct_ui/src/components/shell/SettingsPopover.tsx`:**
```tsx
import type { RefObject } from 'react'
import { Popover } from '../ui/Popover'
import type { Prefs, PrefsUpdate } from '../../types/board'

const ACCENTS = [
  'oklch(0.58 0.15 252)', 'oklch(0.55 0.13 215)', 'oklch(0.55 0.13 195)',
  'oklch(0.52 0.15 280)', 'oklch(0.5 0.05 250)',
]

function Seg<T extends string>({ value, options, onPick }: { value: T; options: T[]; onPick: (v: T) => void }) {
  // Segmented toggle buttons (aria-pressed). Kept as <button>s — not role="radio" —
  // so tests can query options by their button role and labels.
  return (
    <div className="set-seg">
      {options.map((o) => (
        <button key={o} type="button" aria-pressed={o === value}
          className={o === value ? 'on' : ''} onClick={() => onPick(o)}>{o}</button>
      ))}
    </div>
  )
}

export function SettingsPopover({ prefs, onChange, onClose, triggerRef }: {
  prefs: Prefs
  onChange: (patch: PrefsUpdate) => void
  onClose: () => void
  triggerRef?: RefObject<HTMLElement | null>
}) {
  return (
    <Popover onClose={onClose} triggerRef={triggerRef} role="dialog" className="settings-pop">
      <div className="set-row">
        <span className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>Theme</span>
        <Seg value={prefs.theme} options={['calm', 'precise', 'soft']} onPick={(theme) => onChange({ theme })} />
      </div>
      <div className="set-row">
        <span className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>Accent</span>
        <div className="set-swatches">
          {ACCENTS.map((a, i) => (
            <button key={a} type="button" aria-label={`Accent ${i + 1}`}
              className={'set-swatch' + (a === prefs.accent ? ' on' : '')}
              style={{ background: a }} onClick={() => onChange({ accent: a })} />
          ))}
        </div>
      </div>
      <div className="set-row">
        <span className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>Density</span>
        <Seg value={prefs.density} options={['comfortable', 'compact']} onPick={(density) => onChange({ density })} />
      </div>
      <div className="set-row">
        <span className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>Chat side</span>
        <Seg value={prefs.chat_side} options={['right', 'left']} onPick={(chat_side) => onChange({ chat_side })} />
      </div>
      <div className="set-row set-row-h">
        <span style={{ fontSize: 12, fontWeight: 600, color: 'var(--text-soft)' }}>Dotted grid</span>
        <button type="button" role="switch" aria-checked={prefs.dotgrid} aria-label="Dotted grid"
          className={'set-toggle' + (prefs.dotgrid ? ' on' : '')} onClick={() => onChange({ dotgrid: !prefs.dotgrid })}><i /></button>
      </div>
    </Popover>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/shell/SettingsPopover.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/shell/SettingsPopover.tsx ct_ui/src/components/shell/SettingsPopover.test.tsx
git commit -m "feat(ct_ui): SettingsPopover (theme/accent/density/chat-side/dot-grid)"
```

---

## Task 3: TopNav

**Files:** create `ct_ui/src/components/shell/TopNav.tsx`, `ct_ui/src/components/shell/TopNav.test.tsx`.

TopNav owns the Settings popover (positioned under the settings button).

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/shell/TopNav.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { TopNav } from './TopNav'
import type { Prefs } from '../../types/board'

const PREFS: Prefs = { theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }

function props(over = {}) {
  return { prefs: PREFS, onPrefChange: vi.fn(), onToggleRail: vi.fn(), onToggleChat: vi.fn(), onOpenChat: vi.fn(), chatOpen: true, ...over }
}

describe('TopNav', () => {
  it('renders the brand, command bar, and avatar', () => {
    render(<TopNav {...props()} />)
    expect(screen.getByText('Atlas')).toBeInTheDocument()
    expect(screen.getByText(/Ask Atlas/)).toBeInTheDocument()
    expect(screen.getByText('MO')).toBeInTheDocument()
  })
  it('toggles the rail and the assistant', async () => {
    const p = props()
    render(<TopNav {...p} />)
    await userEvent.click(screen.getByRole('button', { name: 'Toggle boards' }))
    expect(p.onToggleRail).toHaveBeenCalled()
    await userEvent.click(screen.getByRole('button', { name: /Assistant/ }))
    expect(p.onToggleChat).toHaveBeenCalled()
  })
  it('marks the assistant toggle on when chat is open', () => {
    render(<TopNav {...props({ chatOpen: true })} />)
    expect(screen.getByRole('button', { name: /Assistant/ })).toHaveClass('on')
  })
  it('opens the Settings popover from the settings button', async () => {
    render(<TopNav {...props()} />)
    expect(screen.queryByRole('switch', { name: /dotted grid/i })).not.toBeInTheDocument()
    await userEvent.click(screen.getByRole('button', { name: 'Settings' }))
    expect(screen.getByRole('switch', { name: /dotted grid/i })).toBeInTheDocument()
  })
  it('renders the alerts slot', () => {
    render(<TopNav {...props({ alertsSlot: <button>BELL</button> })} />)
    expect(screen.getByText('BELL')).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/shell/TopNav.test.tsx`
Expected: FAIL — cannot resolve `./TopNav`.

- [ ] **Step 3: Implement `ct_ui/src/components/shell/TopNav.tsx`:**
```tsx
import { useRef, useState, type ReactNode } from 'react'
import { Icon } from '../ui/Icon'
import { IconButton } from '../ui/IconButton'
import { SettingsPopover } from './SettingsPopover'
import type { Prefs, PrefsUpdate } from '../../types/board'

export function TopNav({
  prefs, onPrefChange, onToggleRail, onToggleChat, onOpenChat, chatOpen, alertsSlot,
}: {
  prefs: Prefs
  onPrefChange: (patch: PrefsUpdate) => void
  onToggleRail: () => void
  onToggleChat: () => void
  onOpenChat: () => void
  chatOpen: boolean
  alertsSlot?: ReactNode
}) {
  const [settingsOpen, setSettingsOpen] = useState(false)
  const settingsAnchor = useRef<HTMLDivElement>(null)
  return (
    <header className="topnav">
      <div style={{ display: 'flex', alignItems: 'center', gap: 12, minWidth: 0 }}>
        <IconButton name="layers" label="Toggle boards" onClick={onToggleRail} />
        <div className="brand">
          <span className="brand-mark">A</span>
          <span className="brand-name">Atlas<span style={{ color: 'var(--text-faint)', fontWeight: 500 }}> Ops</span></span>
        </div>
      </div>

      <button type="button" className="cmd-bar" onClick={onOpenChat}>
        <Icon name="sparkles" size={15} style={{ color: 'var(--accent)' }} />
        <span>Ask Atlas to build a card, or search…</span>
        <span className="kbd">⌘K</span>
      </button>

      <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
        {/* search is wired in a later slice */}
        <IconButton name="search" label="Search" />
        {alertsSlot /* Plan 6 supplies the AlertsBell */}
        <div ref={settingsAnchor} style={{ position: 'relative' }}>
          <IconButton name="settings" label="Settings" onClick={() => setSettingsOpen((o) => !o)} />
          {settingsOpen && (
            <SettingsPopover prefs={prefs} triggerRef={settingsAnchor}
              onChange={onPrefChange} onClose={() => setSettingsOpen(false)} />
          )}
        </div>
        <button type="button" className={'chat-toggle' + (chatOpen ? ' on' : '')} onClick={onToggleChat} title="Assistant" aria-label="Assistant">
          <Icon name="sparkles" size={15} stroke={2} />
          <span>Assistant</span>
        </button>
        <div className="avatar" title="Maya Okafor · Operations Manager">MO</div>
      </div>
    </header>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/shell/TopNav.test.tsx`
Expected: PASS (5 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/shell/TopNav.tsx ct_ui/src/components/shell/TopNav.test.tsx
git commit -m "feat(ct_ui): TopNav (brand, command bar, settings, assistant toggle)"
```

---

## Task 4: LeftRail

**Files:** create `ct_ui/src/components/shell/LeftRail.tsx`, `ct_ui/src/components/shell/LeftRail.test.tsx`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/shell/LeftRail.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { LeftRail } from './LeftRail'
import type { Board } from '../../types/board'

const BOARDS: Board[] = [
  { id: 'b1', name: 'Daily operations', icon: 'home', position: 0, cards: [{ id: 'c1' } as never, { id: 'c2' } as never] },
  { id: 'b2', name: 'Fulfillment', icon: 'truck', position: 1, cards: [] },
]

function props(over = {}) {
  return { boards: BOARDS, activeId: 'b1', open: true, onSelect: vi.fn(), onNewBoard: vi.fn(), ...over }
}

describe('LeftRail', () => {
  it('lists boards with their card counts and marks the active one', () => {
    render(<LeftRail {...props()} />)
    expect(screen.getByRole('button', { name: /Daily operations/ })).toHaveClass('active')
    expect(screen.getByRole('button', { name: /Daily operations/ })).toHaveTextContent('2')
    expect(screen.getByRole('button', { name: /Fulfillment/ })).not.toHaveClass('active')
  })
  it('selects a board and creates a new one', async () => {
    const p = props()
    render(<LeftRail {...p} />)
    await userEvent.click(screen.getByRole('button', { name: /Fulfillment/ }))
    expect(p.onSelect).toHaveBeenCalledWith('b2')
    await userEvent.click(screen.getByRole('button', { name: /New board/ }))
    expect(p.onNewBoard).toHaveBeenCalled()
  })
  it('reflects collapsed state via data-open', () => {
    const { container } = render(<LeftRail {...props({ open: false })} />)
    expect(container.querySelector('.rail')).toHaveAttribute('data-open', 'false')
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/shell/LeftRail.test.tsx`
Expected: FAIL — cannot resolve `./LeftRail`.

- [ ] **Step 3: Implement `ct_ui/src/components/shell/LeftRail.tsx`:**
```tsx
import { Icon, type IconName } from '../ui/Icon'
import type { Board } from '../../types/board'

export function LeftRail({ boards, activeId, open, onSelect, onNewBoard }: {
  boards: Board[]
  activeId: string
  open: boolean
  onSelect: (id: string) => void
  onNewBoard: () => void
}) {
  return (
    <nav className="rail" data-open={open}>
      <div className="rail-section eyebrow">Boards</div>
      <div className="rail-list scroll">
        {boards.map((b) => (
          <button key={b.id} type="button" className={'rail-item' + (b.id === activeId ? ' active' : '')} onClick={() => onSelect(b.id)}>
            <Icon name={b.icon as IconName} size={16} />
            <span style={{ flex: 1, textAlign: 'left', whiteSpace: 'nowrap', overflow: 'hidden', textOverflow: 'ellipsis' }}>{b.name}</span>
            <span className="rail-count">{b.cards.length}</span>
          </button>
        ))}
        <button type="button" className="rail-add" onClick={onNewBoard}><Icon name="plus" size={15} />New board</button>
      </div>
      <div className="rail-foot">
        <div className="rail-section eyebrow">Pinned</div>
        {/* decorative placeholders (per design 01) */}
        <button type="button" className="rail-item"><Icon name="star" size={16} />Exec summary</button>
        <button type="button" className="rail-item"><Icon name="inbox" size={16} />Shared with me</button>
      </div>
    </nav>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/shell/LeftRail.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/shell/LeftRail.tsx ct_ui/src/components/shell/LeftRail.test.tsx
git commit -m "feat(ct_ui): LeftRail (board list, switching, new board)"
```

---

## Task 5: ChatDock placeholder

**Files:** create `ct_ui/src/components/shell/ChatDock.tsx`, `ct_ui/src/components/shell/ChatDock.test.tsx`.

A collapsible dock with the assistant header + a placeholder body. Plan 7 replaces the body with the real `ChatPanel`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/shell/ChatDock.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { ChatDock } from './ChatDock'

describe('ChatDock', () => {
  it('renders the assistant header and a placeholder body', () => {
    render(<ChatDock side="right" onCollapse={vi.fn()} />)
    expect(screen.getByText('Atlas Assistant')).toBeInTheDocument()
    expect(screen.getByText(/later slice/i)).toBeInTheDocument()
  })
  it('collapses on the collapse button', async () => {
    const onCollapse = vi.fn()
    render(<ChatDock side="right" onCollapse={onCollapse} />)
    await userEvent.click(screen.getByRole('button', { name: 'Hide assistant' }))
    expect(onCollapse).toHaveBeenCalledOnce()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/shell/ChatDock.test.tsx`
Expected: FAIL — cannot resolve `./ChatDock`.

- [ ] **Step 3: Implement `ct_ui/src/components/shell/ChatDock.tsx`:**
```tsx
import { Icon } from '../ui/Icon'
import { IconButton } from '../ui/IconButton'

export function ChatDock({ side, onCollapse }: { side: 'right' | 'left'; onCollapse: () => void }) {
  return (
    <div className="chat-dock" style={{ animation: 'fade-in .2s ease' }}>
      <aside className="chat-panel">
        <div className="chat-head">
          <div style={{ display: 'flex', alignItems: 'center', gap: 9 }}>
            <span className="ai-orb"><Icon name="sparkles" size={15} stroke={2} /></span>
            <div>
              <div style={{ fontSize: 13.5, fontWeight: 600 }}>Atlas Assistant</div>
              <div style={{ fontSize: 11, color: 'var(--text-faint)' }}>Builds cards from plain language</div>
            </div>
          </div>
        </div>
        <div className="chat-scroll scroll" style={{ alignItems: 'center', justifyContent: 'center' }}>
          <div style={{ textAlign: 'center', color: 'var(--text-faint)', fontSize: 12.5, maxWidth: 220, margin: 'auto' }}>
            The assistant arrives in a later slice. For now, add cards from the board's “Add card” library.
          </div>
        </div>
      </aside>
      <button type="button" className="chat-collapse" onClick={onCollapse} aria-label="Hide assistant" title="Hide assistant">
        <Icon name={side === 'left' ? 'chevronLeft' : 'chevronRight'} size={16} />
      </button>
    </div>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/shell/ChatDock.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/shell/ChatDock.tsx ct_ui/src/components/shell/ChatDock.test.tsx
git commit -m "feat(ct_ui): ChatDock placeholder (collapsible)"
```

---

## Task 6: AppShell

**Files:** create `ct_ui/src/components/shell/AppShell.tsx`, `ct_ui/src/components/shell/AppShell.test.tsx`.

Composes the three regions; layout state is read from `prefs`, toggles call `onPrefChange`.

- [ ] **Step 1: Write the failing test** — `ct_ui/src/components/shell/AppShell.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { AppShell } from './AppShell'
import type { Board, Prefs } from '../../types/board'

const BOARDS: Board[] = [{ id: 'b1', name: 'Ops', icon: 'home', position: 0, cards: [] }]
const PREFS: Prefs = { theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable', chat_side: 'right', rail_open: true, chat_open: true, dotgrid: false }

function props(over = {}) {
  return { boards: BOARDS, activeId: 'b1', prefs: PREFS, onSelectBoard: vi.fn(), onNewBoard: vi.fn(), onPrefChange: vi.fn(), ...over }
}

describe('AppShell', () => {
  it('renders nav, rail, the board children, and the chat dock when chat_open', () => {
    const { container } = render(<AppShell {...props()}><div>BOARD-CONTENT</div></AppShell>)
    expect(screen.getByText('Atlas')).toBeInTheDocument()           // nav
    expect(screen.getByRole('button', { name: /Ops/ })).toBeInTheDocument() // rail board
    expect(screen.getByText('BOARD-CONTENT')).toBeInTheDocument()    // main slot
    expect(screen.getByText('Atlas Assistant')).toBeInTheDocument()  // chat dock
    expect(container.querySelector('.app-shell')).toHaveAttribute('data-chatside', 'right')
    expect(container.querySelector('.app-shell')).toHaveAttribute('data-dotgrid', 'false')
  })
  it('hides the chat dock when chat_open is false', () => {
    render(<AppShell {...props({ prefs: { ...PREFS, chat_open: false } })}><div /></AppShell>)
    expect(screen.queryByText('Atlas Assistant')).not.toBeInTheDocument()
  })
  it('toggling the assistant persists chat_open=false', async () => {
    const p = props()
    render(<AppShell {...p}><div /></AppShell>)
    await userEvent.click(screen.getByRole('button', { name: /Assistant/ }))
    expect(p.onPrefChange).toHaveBeenCalledWith({ chat_open: false })
  })
  it('toggling the rail persists rail_open=false', async () => {
    const p = props()
    render(<AppShell {...p}><div /></AppShell>)
    await userEvent.click(screen.getByRole('button', { name: 'Toggle boards' }))
    expect(p.onPrefChange).toHaveBeenCalledWith({ rail_open: false })
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/shell/AppShell.test.tsx`
Expected: FAIL — cannot resolve `./AppShell`.

- [ ] **Step 3: Implement `ct_ui/src/components/shell/AppShell.tsx`:**
```tsx
import type { ReactNode } from 'react'
import { TopNav } from './TopNav'
import { LeftRail } from './LeftRail'
import { ChatDock } from './ChatDock'
import type { Board, Prefs, PrefsUpdate } from '../../types/board'

export function AppShell({
  boards, activeId, prefs, onSelectBoard, onNewBoard, onPrefChange, alertsSlot, children,
}: {
  boards: Board[]
  activeId: string
  prefs: Prefs
  onSelectBoard: (id: string) => void
  onNewBoard: () => void
  onPrefChange: (patch: PrefsUpdate) => void
  alertsSlot?: ReactNode
  children: ReactNode
}) {
  return (
    <div className="app-shell" data-chat={prefs.chat_open ? 'open' : 'closed'}
      data-chatside={prefs.chat_side} data-dotgrid={String(prefs.dotgrid)}>
      <TopNav
        prefs={prefs} onPrefChange={onPrefChange} chatOpen={prefs.chat_open}
        onToggleRail={() => onPrefChange({ rail_open: !prefs.rail_open })}
        onToggleChat={() => onPrefChange({ chat_open: !prefs.chat_open })}
        onOpenChat={() => onPrefChange({ chat_open: true })}
        alertsSlot={alertsSlot}
      />
      <div className="app-body">
        <LeftRail boards={boards} activeId={activeId} open={prefs.rail_open} onSelect={onSelectBoard} onNewBoard={onNewBoard} />
        <main className="main-area">{children}</main>
        {prefs.chat_open && (
          <ChatDock side={prefs.chat_side} onCollapse={() => onPrefChange({ chat_open: false })} />
        )}
      </div>
    </div>
  )
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/shell/AppShell.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**
```bash
git add ct_ui/src/components/shell/AppShell.tsx ct_ui/src/components/shell/AppShell.test.tsx
git commit -m "feat(ct_ui): AppShell composing nav + rail + board + chat dock"
```

---

## Task 7: Wire App.tsx to the shell

**Files:** modify `ct_ui/src/App.tsx`.

Replace the temporary `<select>` host with `<AppShell>…<Board/></AppShell>`, add `setPref` (optimistic cache + applyTheme + persist), board creation, and a placeholder alerts bell.

- [ ] **Step 1: Replace `ct_ui/src/App.tsx`:**
```tsx
import { useEffect, useState } from 'react'
import { useQueryClient } from '@tanstack/react-query'
import { AppShell } from './components/shell/AppShell'
import { Board } from './components/board/Board'
import { ToastHost } from './components/ui/ToastHost'
import { IconButton } from './components/ui/IconButton'
import { applyTheme } from './lib/theme'
import {
  useBoards, useLibrary, useCreateBoard, useAddCard, useRemoveCard, useDuplicateCard, useRefreshCard, useReorderCards,
} from './hooks/useBoards'
import { usePrefs, useUpdatePrefs } from './hooks/usePrefs'
import { useToastStore } from './store/toast'
import type { Prefs, PrefsUpdate } from './types/board'

export default function App() {
  const qc = useQueryClient()
  const boardsQ = useBoards()
  const libraryQ = useLibrary()
  const prefsQ = usePrefs()
  const createBoard = useCreateBoard()
  const addCard = useAddCard()
  const removeCard = useRemoveCard()
  const duplicateCard = useDuplicateCard()
  const refreshCard = useRefreshCard()
  const reorder = useReorderCards()
  const updatePrefs = useUpdatePrefs()
  const push = useToastStore((s) => s.push)

  const [activeId, setActiveId] = useState<string | null>(null)
  const boards = boardsQ.data ?? []
  const active = boards.find((b) => b.id === activeId) ?? boards[0]
  const prefs = prefsQ.data

  // apply persisted theme on first load
  useEffect(() => {
    if (prefs) applyTheme({ theme: prefs.theme, accent: prefs.accent, density: prefs.density })
  }, [prefs])

  if (boardsQ.isLoading || libraryQ.isLoading || prefsQ.isLoading) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>Loading…</div>
  }
  if (boardsQ.isError) {
    return <div style={{ padding: 32, color: 'var(--neg)' }}>Failed to load boards: {(boardsQ.error as Error).message}</div>
  }
  if (!prefs || !active) {
    return <div style={{ padding: 32, color: 'var(--text-soft)' }}>No boards yet. Seed the backend (python -m app.seed_atlas).</div>
  }

  const mutErr = (e: unknown) => push((e as Error).message || 'Action failed', 'warn')

  const setPref = (patch: PrefsUpdate) => {
    const merged: Prefs = { ...prefs, ...patch }
    qc.setQueryData(['prefs'], merged)                       // optimistic — instant UI
    if (patch.theme || patch.accent || patch.density) {
      applyTheme({ theme: merged.theme, accent: merged.accent, density: merged.density })
    }
    updatePrefs.mutate(patch, { onError: mutErr })
  }

  const newBoard = () => createBoard.mutate('New board', {
    onSuccess: (b) => setActiveId(b.id),
    onError: mutErr,
  })

  return (
    <>
      <AppShell
        boards={boards} activeId={active.id} prefs={prefs}
        onSelectBoard={setActiveId} onNewBoard={newBoard} onPrefChange={setPref}
        alertsSlot={<IconButton name="bell" label="Alerts" /> /* Plan 6 supplies AlertsBell */}
      >
        <Board
          board={active}
          library={libraryQ.data ?? []}
          onAddCard={(key) => addCard.mutate({ boardId: active.id, key }, { onError: mutErr })}
          onRemoveCard={(id) => removeCard.mutate(id, { onError: mutErr })}
          onDuplicateCard={(id) => duplicateCard.mutate(id, { onError: mutErr })}
          onRefreshCard={(id) => refreshCard.mutate(id, { onError: mutErr })}
          onReorder={(items) => reorder.mutate({ boardId: active.id, items }, { onError: mutErr })}
        />
      </AppShell>
      <ToastHost />
    </>
  )
}
```

- [ ] **Step 2: Verify build + full suite + lint**

Run: `cd ct_ui && npm run build` — Expected: clean (the temp `<select>` is gone; `useCreateBoard`/`useUpdatePrefs`/`useQueryClient`/`IconButton`/`AppShell` are all used).
Run: `cd ct_ui && npm run test` — Expected: all pass (App has no unit test; the shell components are tested in Tasks 2-6).
Run: `cd ct_ui && npm run lint` — Expected: clean.

- [ ] **Step 3: Commit**
```bash
git add ct_ui/src/App.tsx
git commit -m "feat(ct_ui): mount the real app shell (rail switcher + prefs) around the board"
```

---

## Task 8: Full green — tests, build, lint

**Files:** none (verification only).

- [ ] **Step 1: Full Vitest suite**

Run: `cd ct_ui && npm run test`
Expected: ALL pass. New this plan: SettingsPopover (3), TopNav (5), LeftRail (3), ChatDock (2), AppShell (4) ≈ **17 new**, on top of Plan 4's 88 → ~105 total.

- [ ] **Step 2: Typecheck + build**

Run: `cd ct_ui && npm run build`
Expected: `tsc -b` + `vite build` succeed, no errors.

- [ ] **Step 3: Lint**

Run: `cd ct_ui && npm run lint`
Expected: no errors.

- [ ] **Step 4: Manual visual check (record result; needs the rebuilt+seeded backend)**

Run `cd ct_ui && npm run dev`, open http://localhost:5174 (with `ct-api` rebuilt + seeded). Confirm: the full shell renders (top nav with brand/command bar/search/alerts/settings/assistant/avatar, left rail with the seeded boards + counts, the board, and the chat dock on the right); the hamburger collapses/expands the rail; clicking a rail board switches the board; "New board" creates one and selects it; the Settings popover changes theme/accent/density/chat-side/dot-grid and the change persists across reload (prefs); the assistant toggle + chat-collapse hide/show the dock and that persists too. Stop the dev server. (If the backend is the stale pre-atlas image, this is blocked — rebuild `ct-api` + `python -m app.seed_atlas` first.)

- [ ] **Step 5: Commit (if any incidental fixes)**
```bash
git add -A
git commit -m "chore(ct_ui): app shell green (tests + build + lint)" || echo "nothing to commit"
```

---

## Self-Review (completed during planning)

**Spec coverage (layout `01`, state `06`):**
- Top nav (hamburger·brand·command bar·search·alerts·settings·assistant·avatar) → Task 3 (search/alerts are inert/slot per the deferral) ✅
- Left rail (board list + counts + active + New board + pinned) → Task 4 ✅
- Three-region 100vh shell, regions scroll internally, `data-chat`/`data-chatside`/`data-dotgrid` → Tasks 1, 6 ✅
- Board switching → Tasks 4, 6, 7 (`activeId`) ✅
- Collapsible chat dock (placeholder) → Task 5; toggle via assistant button + command bar + collapse chevron → Tasks 3, 6 ✅
- Theme/accent/density/chat-side/dot-grid prefs UI persisted to `/prefs` + applied (theme on `<html>`, layout attrs on `.app-shell`) → Tasks 2, 7 ✅
- Rail/chat open persisted to prefs → Tasks 6, 7 ✅

**Deferred (correctly out of scope):** the real alerts dropdown/drawer (Plan 6 — bell is a slot placeholder), the real chat panel + assistant orchestration (Plan 7 — dock body is a placeholder), board rename + Snapshot/Share (the Board toolbar from Plan 4 already omits these; later), command-bar `⌘K` keybinding + search.

**Placeholder scan:** none — all shell components, CSS, and tests written in full. (The inert search/bell and the chat-dock placeholder body are intentional, commented composition seams, not unfinished code.)

**Type consistency:** `Prefs`/`PrefsUpdate`/`Board` (Plan 4 `types/board.ts`) flow through SettingsPopover (2), TopNav (3), LeftRail (4), AppShell (6), App (7). `setPref(patch: PrefsUpdate)` is the single prefs mutator; `onPrefChange` threads it through AppShell → TopNav → SettingsPopover and the rail/chat toggles. `applyTheme` (Plan 2) consumed by App's boot effect + `setPref`. `useCreateBoard`/`useUpdatePrefs` (Plan 4) used by App. The `IconButton`/`Icon`/`Popover` primitives (Plan 2) used throughout. `Board` (Plan 4) is the AppShell child.

---

## Notes for Plan 6 (alerts) & Plan 7 (chat)

- **Alerts (Plan 6):** replace App's `alertsSlot={<IconButton name="bell" .../>}` with the real `<AlertsBell>` (bell + unread badge → `.alerts-pop` dropdown → `Drawer` detail). Data via `GET /api/v1/alerts` + `PATCH /alerts/:id/read` / `/alerts/read-all` (a `useAlerts` hook like `useBoards`). The `.alerts-pop` class is already in ui.css (Plan 2).
- **Chat (Plan 7):** replace `ChatDock`'s placeholder body with the real `ChatPanel` (message list + reasoning trace + composer), wired to `POST /api/v1/assistant/message`. When the assistant lands a card, set the board host's `justAddedId` (thread it App → Board → SortableCard `aiBadge`) and clear it after ~2.6s. The chat message/bubble/chip/input CSS (`.bubble-*`, `.chip`, `.chat-input`, `.send-btn`, `.dots`, `.chat-empty`, `.starter-chips`) is in the prototype's components.css — port it into a `chat.css` then.
- **Backend:** ct_ui needs the rebuilt+seeded `ct-api` (current running container is a stale pre-atlas image).
```
