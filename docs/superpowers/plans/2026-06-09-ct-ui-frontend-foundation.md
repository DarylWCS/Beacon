# ct_ui Frontend Foundation Implementation Plan (Plan 2 of 6)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Stand up the `ct_ui` React app (the Atlas Ops manager dashboard frontend) with the design's token/theme layer, the `Icon` registry, and the base `ui/` primitives (Button, IconButton, Pill, Popover, Drawer, Modal, Toast) — all token-driven, theme-switchable, and behavior-tested.

**Architecture:** A new standalone React 19 + TypeScript + Vite 6 app at `ct_ui/`, mirroring `ct_config`'s scaffolding. Design tokens are CSS custom properties ported verbatim from the prototype (`Manager Ops.html` `<style>`); the 3 themes + density toggle work by setting `data-theme`/`data-density` on `<html>`, and accent retinting derives `--accent-strong/-soft/-softer/-ring` at runtime. Component styles are plain CSS keyed off those vars (no Tailwind — the prototype's CSS is the fidelity source). Interactive primitives (Popover/Drawer/Modal/Toast) are behavior-tested with Vitest + React Testing Library; visual fidelity is verified by running a temporary primitives-gallery `App` (replaced by the real shell in Plan 4). Runs in Docker on port 5174 against the `ct_api` backend.

**Tech Stack:** React 19, TypeScript ~5.6, Vite 6, Zustand 5, TanStack Query 5, Vitest 2 + @testing-library/react 16 + jsdom, nginx (prod container).

**Spec:** `docs/superpowers/specs/2026-06-09-ct-ui-atlas-ops-design.md` (§3 architecture, §5 frontend structure, §7 conventions). Backend (Plan 1) is merged and live under `/api/v1`.

> **Source-of-fidelity files (read-only references in this repo):** `Managers UI/design_handoff_atlas_ops/source/Manager Ops.html` (token `<style>`), `.../source/components.css` (component styles), `.../source/icons.jsx` (icon paths), and the numbered design docs `02`/`07`. All token/CSS/icon values in this plan are transcribed from those files.

---

## Decisions

- **No Tailwind in `ct_ui`.** Tokens are CSS custom properties; primitives use plain CSS classes keyed off them. This matches the prototype's `components.css` 1:1 and keeps the 3-theme/accent system working by toggling attributes. (`ct_config` uses Tailwind; `ct_ui` deliberately does not.)
- **Testing:** Vitest + RTL for primitive *behavior* (open/close, escape, focus trap, auto-dismiss) and for `applyTheme` derivation. Token *values* are pinned by asserting on the CSS source text (jsdom doesn't compute linked-stylesheet custom properties). Pixel fidelity is a manual/visual check via the gallery `App`.
- **Port tokens verbatim** from `Manager Ops.html` (inlined in Task 2 — no drift).
- **Accent derivation** rounds to 4 decimals (cleans the prototype's float noise so runtime output equals the documented derived tokens in `02-design-tokens.md`).
- **Temporary `App`** is a primitives gallery + theme switcher for visual verification; Plan 4 replaces it with the real shell.

## File Structure

**Create (all under `ct_ui/`):**
- `package.json`, `package-lock.json` (generated), `.gitignore`, `.dockerignore`, `tsconfig.json`, `tsconfig.app.json`, `tsconfig.node.json`, `vite.config.ts`, `eslint.config.js`, `index.html`, `Dockerfile`, `nginx.conf`
- `src/vite-env.d.ts` — `/// <reference types="vite/client" />` (so TS resolves css/asset imports)
- `src/main.tsx` — providers (QueryClient) + mounts `App`, imports `index.css`
- `src/index.css` — `@import`s tokens + globals + ui css
- `src/App.tsx` — **temporary** primitives gallery (replaced in Plan 4)
- `src/styles/tokens.css` — `:root` vars + `[data-theme=*]` + `[data-density=*]` (ported)
- `src/styles/globals.css` — resets, scrollbars, `.mono`/`.tnum`/`.eyebrow`, focus, `@keyframes`, `.skeleton` (ported)
- `src/lib/theme.ts` — `applyTheme()` + `ThemeName`/`Density` types
- `src/lib/cx.ts` — tiny className joiner
- `src/components/ui/Icon.tsx` — `Icon` + `IconName` + `ICON_PATHS`
- `src/components/ui/Button.tsx`, `IconButton.tsx`, `Pill.tsx`, `Popover.tsx`, `Drawer.tsx`, `Modal.tsx`, `ToastHost.tsx`
- `src/components/ui/useDialog.ts` — shared Escape + focus-trap hook for Drawer/Modal
- `src/components/ui/ui.css` — primitive styles (ported `.btn-*`/`.icon-btn` + popover/drawer/modal/toast/lib rules; new `.pill-*`)
- `src/store/toast.ts` — Zustand toast store
- `src/test/setup.ts` — jest-dom matchers
- Tests: `src/lib/theme.test.ts`, `src/styles/tokens.test.ts`, and `*.test.tsx` beside each primitive

**Modify (repo root):**
- `docker-compose.yml` — add the `ct-ui` service (port 5174)

---

## Task 1: Scaffold the ct_ui project

**Files:** create the scaffolding listed below under `ct_ui/`.

- [ ] **Step 1: Create `ct_ui/package.json`**

```json
{
  "name": "ct-ui",
  "private": true,
  "version": "0.1.0",
  "type": "module",
  "scripts": {
    "dev": "vite",
    "build": "tsc -b && vite build",
    "lint": "eslint .",
    "preview": "vite preview",
    "typecheck": "tsc -b",
    "test": "vitest run",
    "test:watch": "vitest"
  },
  "dependencies": {
    "@tanstack/react-query": "^5.62.0",
    "react": "^19.0.0",
    "react-dom": "^19.0.0",
    "zustand": "^5.0.0"
  },
  "devDependencies": {
    "@eslint/js": "^9.15.0",
    "@testing-library/jest-dom": "^6.6.0",
    "@testing-library/react": "^16.1.0",
    "@testing-library/user-event": "^14.5.0",
    "@types/react": "^19.0.0",
    "@types/react-dom": "^19.0.0",
    "@vitejs/plugin-react": "^4.3.0",
    "eslint": "^9.15.0",
    "eslint-plugin-react-hooks": "^5.0.0",
    "eslint-plugin-react-refresh": "^0.4.14",
    "globals": "^15.12.0",
    "jsdom": "^25.0.0",
    "typescript": "~5.6.0",
    "typescript-eslint": "^8.15.0",
    "vite": "^6.0.0",
    "vitest": "^2.1.0"
  }
}
```

- [ ] **Step 2: Create the tsconfig files**

`ct_ui/tsconfig.json`:
```json
{
  "files": [],
  "references": [
    { "path": "./tsconfig.app.json" },
    { "path": "./tsconfig.node.json" }
  ]
}
```

`ct_ui/tsconfig.app.json` (mirrors `ct_config`, plus test globals):
```json
{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.app.tsBuildInfoFile",
    "target": "ES2020",
    "useDefineForClassFields": true,
    "lib": ["ES2020", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "isolatedModules": true,
    "moduleDetection": "force",
    "noEmit": true,
    "jsx": "react-jsx",
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true,
    "noUncheckedSideEffectImports": true,
    "types": ["vitest/globals"]
  },
  "include": ["src"]
}
```

`ct_ui/tsconfig.node.json`:
```json
{
  "compilerOptions": {
    "tsBuildInfoFile": "./node_modules/.tmp/tsconfig.node.tsBuildInfoFile",
    "target": "ES2022",
    "lib": ["ES2023"],
    "module": "ESNext",
    "skipLibCheck": true,
    "moduleResolution": "bundler",
    "allowImportingTsExtensions": true,
    "isolatedModules": true,
    "moduleDetection": "force",
    "noEmit": true,
    "strict": true,
    "noUnusedLocals": true,
    "noUnusedParameters": true,
    "noFallthroughCasesInSwitch": true,
    "noUncheckedSideEffectImports": true
  },
  "include": ["vite.config.ts"]
}
```

- [ ] **Step 3: Create `ct_ui/vite.config.ts`**

```ts
import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// Vitest 2.x bundles its own copy of Vite, so importing defineConfig from
// 'vitest/config' clashes with the project's Vite plugin types, and the
// 'vitest/config' triple-slash reference doesn't surface `test` on Vite's
// UserConfig. Keep Vite's defineConfig and suppress the single known error on
// the test block — Vitest reads it correctly at runtime.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    proxy: { '/api': 'http://localhost:8001' },
  },
  // @ts-expect-error Vitest augments Vite's UserConfig with `test` at runtime.
  test: {
    globals: true,
    environment: 'jsdom',
    setupFiles: './src/test/setup.ts',
  },
})
```

- [ ] **Step 4: Create supporting files**

`ct_ui/.gitignore`:
```
node_modules
dist
*.local
.vite
```

`ct_ui/.dockerignore`:
```
node_modules
dist
```

`ct_ui/index.html`:
```html
<!doctype html>
<html lang="en">
  <head>
    <meta charset="UTF-8" />
    <meta name="viewport" content="width=device-width, initial-scale=1.0" />
    <title>Atlas Ops</title>
  </head>
  <body>
    <div id="root"></div>
    <script type="module" src="/src/main.tsx"></script>
  </body>
</html>
```

`ct_ui/eslint.config.js`: copy `ct_config/eslint.config.js` verbatim (same React+TS flat config). Read it first and reproduce it exactly.

`ct_ui/src/vite-env.d.ts` (Vite scaffold boilerplate — lets TS resolve `.css`/asset imports in `.tsx`):
```ts
/// <reference types="vite/client" />
```

`ct_ui/src/test/setup.ts`:
```ts
import '@testing-library/jest-dom/vitest';
```

`ct_ui/src/index.css`:
```css
@import './styles/tokens.css';
@import './styles/globals.css';
@import './components/ui/ui.css';
```

`ct_ui/src/main.tsx`:
```tsx
import { StrictMode } from 'react'
import { createRoot } from 'react-dom/client'
import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import App from './App'
import './index.css'

const queryClient = new QueryClient({
  defaultOptions: { queries: { retry: 1, refetchOnWindowFocus: false } },
})

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <QueryClientProvider client={queryClient}>
      <App />
    </QueryClientProvider>
  </StrictMode>,
)
```

`ct_ui/src/App.tsx` (placeholder — replaced by the gallery in Task 11; minimal so the app builds now):
```tsx
export default function App() {
  return <div style={{ padding: 24 }}>ct_ui — foundation</div>
}
```

Empty stub CSS so `index.css` imports resolve before later tasks fill them (create the three files, empty for now):
- `ct_ui/src/styles/tokens.css` (empty)
- `ct_ui/src/styles/globals.css` (empty)
- `ct_ui/src/components/ui/ui.css` (empty)

- [ ] **Step 5: Install + smoke test**

Run: `cd ct_ui && npm install`
Expected: installs, generates `package-lock.json`.

Run: `cd ct_ui && npm run build`
Expected: `tsc -b` passes and `vite build` writes `dist/` with no errors.

- [ ] **Step 6: Commit**

```bash
git add ct_ui/package.json ct_ui/package-lock.json ct_ui/.gitignore ct_ui/.dockerignore ct_ui/tsconfig*.json ct_ui/vite.config.ts ct_ui/eslint.config.js ct_ui/index.html ct_ui/src
git commit -m "feat(ct_ui): scaffold React+TS+Vite app with vitest harness"
```

---

## Task 2: Token + globals CSS (ported verbatim)

**Files:** `ct_ui/src/styles/tokens.css`, `ct_ui/src/styles/globals.css`. Test: `ct_ui/src/styles/tokens.test.ts`.

- [ ] **Step 1: Write the failing test**

Create `ct_ui/src/styles/tokens.test.ts` (asserts the ports landed; CSS is imported as raw text):
```ts
import { describe, it, expect } from 'vitest'
import tokens from './tokens.css?raw'
import globals from './globals.css?raw'

describe('tokens.css', () => {
  it('defines the calm defaults', () => {
    expect(tokens).toContain('--accent: oklch(0.58 0.15 252)')
    expect(tokens).toContain('--radius: 12px')
    expect(tokens).toContain('--nav-h: 58px')
    expect(tokens).toContain('--gray-900: #161d27')
  })
  it('defines all three themes and the density override', () => {
    expect(tokens).toContain('[data-theme="precise"]')
    expect(tokens).toContain('[data-theme="soft"]')
    expect(tokens).toContain('[data-density="compact"]')
    expect(tokens).toContain('--radius: 5px')   // precise
    expect(tokens).toContain('--radius: 18px')  // soft
  })
})

describe('globals.css', () => {
  it('ports the keyframes and utility classes', () => {
    for (const kf of ['pop-in', 'fade-in', 'slide-in-right', 'card-land', 'pulse-ring', 'shimmer', 'dot-bounce']) {
      expect(globals).toContain(`@keyframes ${kf}`)
    }
    expect(globals).toContain('.eyebrow')
    expect(globals).toContain('.skeleton')
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/styles/tokens.test.ts`
Expected: FAIL (files are empty).

- [ ] **Step 3: Fill `tokens.css`** (verbatim from `Manager Ops.html` `<style>`, the `:root` + theme + density blocks):
```css
:root {
  /* cool neutral grays */
  --gray-0: #ffffff;
  --gray-25: #fbfcfd;
  --gray-50: #f6f8fa;
  --gray-100: #eef1f5;
  --gray-150: #e4e8ee;
  --gray-200: #d8dee7;
  --gray-300: #c3ccd8;
  --gray-400: #97a3b4;
  --gray-500: #6b7888;
  --gray-600: #4d5868;
  --gray-700: #36404e;
  --gray-800: #232c38;
  --gray-900: #161d27;

  /* accent — cool professional blue (oklch) */
  --accent: oklch(0.58 0.15 252);
  --accent-strong: oklch(0.50 0.16 252);
  --accent-soft: oklch(0.95 0.03 252);
  --accent-softer: oklch(0.975 0.018 252);
  --accent-ring: oklch(0.58 0.15 252 / 0.30);

  /* semantic */
  --pos: oklch(0.62 0.13 155);
  --pos-soft: oklch(0.95 0.04 155);
  --neg: oklch(0.60 0.17 25);
  --neg-soft: oklch(0.96 0.035 25);
  --warn: oklch(0.74 0.14 75);
  --warn-soft: oklch(0.96 0.05 75);

  /* surfaces */
  --bg: var(--gray-50);
  --surface: var(--gray-0);
  --surface-2: var(--gray-50);
  --border: var(--gray-150);
  --border-strong: var(--gray-200);
  --text: var(--gray-900);
  --text-soft: var(--gray-500);
  --text-faint: var(--gray-400);

  /* shape + motion (theme-controlled) */
  --radius: 12px;
  --radius-sm: 8px;
  --radius-lg: 16px;
  --shadow-card: 0 1px 2px rgba(22,29,39,0.04), 0 1px 3px rgba(22,29,39,0.06);
  --shadow-pop: 0 8px 24px -6px rgba(22,29,39,0.16), 0 2px 6px rgba(22,29,39,0.08);
  --shadow-drag: 0 18px 40px -8px rgba(22,29,39,0.26);
  --card-border-w: 1px;

  --font-ui: "Hanken Grotesk", system-ui, -apple-system, sans-serif;
  --font-mono: "IBM Plex Mono", ui-monospace, monospace;

  /* density */
  --space-unit: 1;
  --board-gap: 18px;
  --card-pad: 18px;

  --nav-h: 58px;
  --rail-w: 232px;
  --chat-w: 360px;

  --label-transform: none;
  --label-spacing: 0.01em;
  --label-font: var(--font-ui);
  --label-weight: 600;
}

/* ============ THEME: PRECISE (technical / grid-forward) ============ */
[data-theme="precise"] {
  --radius: 5px;
  --radius-sm: 4px;
  --radius-lg: 6px;
  --shadow-card: 0 0 0 1px rgba(22,29,39,0.015);
  --shadow-pop: 0 6px 18px -8px rgba(22,29,39,0.20);
  --border: var(--gray-200);
  --bg: var(--gray-100);
  --label-transform: uppercase;
  --label-spacing: 0.07em;
  --label-font: var(--font-mono);
  --label-weight: 500;
  --board-gap: 14px;
}
/* ============ THEME: SOFT (rounded friendly SaaS) ============ */
[data-theme="soft"] {
  --radius: 18px;
  --radius-sm: 12px;
  --radius-lg: 24px;
  --shadow-card: 0 2px 4px rgba(22,29,39,0.03), 0 6px 16px -6px rgba(22,29,39,0.10);
  --shadow-pop: 0 14px 40px -8px rgba(22,29,39,0.18);
  --bg: #f3f6fb;
  --board-gap: 20px;
  --card-pad: 20px;
}

[data-density="compact"] {
  --board-gap: 12px;
  --card-pad: 13px;
  --nav-h: 52px;
}
```

- [ ] **Step 4: Fill `globals.css`** (verbatim from the same `<style>`, the resets/utilities/keyframes; the `@import` of the Google fonts is added at top so Hanken Grotesk + IBM Plex Mono load):
```css
@import url('https://fonts.googleapis.com/css2?family=Hanken+Grotesk:wght@400;500;600;700;800&family=IBM+Plex+Mono:wght@400;500;600&display=swap');

* { box-sizing: border-box; }
html, body {
  margin: 0; padding: 0; height: 100%;
  font-family: var(--font-ui);
  color: var(--text);
  background: var(--bg);
  -webkit-font-smoothing: antialiased;
  text-rendering: optimizeLegibility;
}
#root { height: 100vh; }
button { font-family: inherit; cursor: pointer; }
::selection { background: var(--accent-soft); }

.scroll::-webkit-scrollbar { width: 10px; height: 10px; }
.scroll::-webkit-scrollbar-thumb { background: var(--gray-200); border-radius: 8px; border: 2px solid transparent; background-clip: padding-box; }
.scroll::-webkit-scrollbar-thumb:hover { background: var(--gray-300); }
.scroll::-webkit-scrollbar-track { background: transparent; }

.mono { font-family: var(--font-mono); font-feature-settings: "tnum" 1; }
.tnum { font-variant-numeric: tabular-nums; }

.eyebrow {
  font-family: var(--label-font);
  text-transform: var(--label-transform);
  letter-spacing: var(--label-spacing);
  font-weight: var(--label-weight);
}

:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }

@keyframes pop-in { from { opacity: 0; transform: translateY(8px) scale(0.98); } to { opacity: 1; transform: none; } }
@keyframes fade-in { from { opacity: 0; } to { opacity: 1; } }
@keyframes slide-in-right { from { opacity: 0; transform: translateX(12px); } to { opacity: 1; transform: none; } }
@keyframes card-land { 0% { opacity: 0; transform: scale(0.94) translateY(10px); } 60% { opacity: 1; } 100% { opacity: 1; transform: none; } }
@keyframes pulse-ring { 0% { box-shadow: 0 0 0 0 var(--accent-ring); } 70% { box-shadow: 0 0 0 8px transparent; } 100% { box-shadow: 0 0 0 0 transparent; } }
@keyframes shimmer { 0% { background-position: -400px 0; } 100% { background-position: 400px 0; } }
@keyframes dot-bounce { 0%, 80%, 100% { transform: scale(0.5); opacity: 0.4; } 40% { transform: scale(1); opacity: 1; } }

@media (prefers-reduced-motion: reduce) {
  *, *::before, *::after { animation-duration: .001ms !important; animation-iteration-count: 1 !important; transition-duration: .001ms !important; }
}

.skeleton {
  background: linear-gradient(90deg, var(--gray-100) 25%, var(--gray-150) 37%, var(--gray-100) 63%);
  background-size: 800px 100%;
  animation: shimmer 1.4s infinite linear;
}
```

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/styles/tokens.test.ts`
Expected: PASS.

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/styles/tokens.css ct_ui/src/styles/globals.css ct_ui/src/styles/tokens.test.ts
git commit -m "feat(ct_ui): port design tokens, themes, and global styles"
```

---

## Task 3: Theme runtime (`applyTheme`)

**Files:** `ct_ui/src/lib/theme.ts`. Test: `ct_ui/src/lib/theme.test.ts`.

- [ ] **Step 1: Write the failing test**

Create `ct_ui/src/lib/theme.test.ts`:
```ts
import { describe, it, expect, beforeEach } from 'vitest'
import { applyTheme } from './theme'

describe('applyTheme', () => {
  beforeEach(() => {
    document.documentElement.removeAttribute('data-theme')
    document.documentElement.removeAttribute('data-density')
    document.documentElement.style.cssText = ''
  })

  it('sets theme + density attributes and the accent var', () => {
    applyTheme({ theme: 'precise', accent: 'oklch(0.58 0.15 252)', density: 'compact' })
    const root = document.documentElement
    expect(root.getAttribute('data-theme')).toBe('precise')
    expect(root.getAttribute('data-density')).toBe('compact')
    expect(root.style.getPropertyValue('--accent')).toBe('oklch(0.58 0.15 252)')
  })

  it('derives the accent family from the default blue (matches design tokens)', () => {
    applyTheme({ theme: 'calm', accent: 'oklch(0.58 0.15 252)', density: 'comfortable' })
    const root = document.documentElement
    expect(root.style.getPropertyValue('--accent-strong')).toBe('oklch(0.5 0.15 252)')
    expect(root.style.getPropertyValue('--accent-soft')).toBe('oklch(0.95 0.03 252)')
    expect(root.style.getPropertyValue('--accent-softer')).toBe('oklch(0.975 0.018 252)')
    expect(root.style.getPropertyValue('--accent-ring')).toBe('oklch(0.58 0.15 252 / 0.3)')
  })

  it('clamps accent-strong lightness to a 0.4 floor', () => {
    applyTheme({ theme: 'calm', accent: 'oklch(0.42 0.1 250)', density: 'comfortable' })
    // 0.42 - 0.08 = 0.34, clamped up to 0.4
    expect(document.documentElement.style.getPropertyValue('--accent-strong')).toBe('oklch(0.4 0.1 250)')
  })

  it('ignores a non-oklch accent gracefully', () => {
    applyTheme({ theme: 'calm', accent: '#2f5fd0', density: 'comfortable' })
    expect(document.documentElement.style.getPropertyValue('--accent')).toBe('#2f5fd0')
    expect(document.documentElement.style.getPropertyValue('--accent-strong')).toBe('')
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/lib/theme.test.ts`
Expected: FAIL — cannot find `./theme`.

- [ ] **Step 3: Implement `theme.ts`** (ports the accent-derivation effect from `app.jsx`, rounding to 4 decimals so output matches the documented derived tokens):
```ts
export type ThemeName = 'calm' | 'precise' | 'soft'
export type Density = 'comfortable' | 'compact'

export interface ThemeOptions {
  theme: ThemeName
  accent: string // an oklch(L C H) string; the 5 presets live in the Tweaks panel (Plan 4)
  density: Density
}

const r4 = (n: number) => Math.round(n * 10000) / 10000

/** Apply theme + density attributes on <html> and derive the --accent-* family. */
export function applyTheme({ theme, accent, density }: ThemeOptions): void {
  const root = document.documentElement
  root.setAttribute('data-theme', theme)
  root.setAttribute('data-density', density)
  root.style.setProperty('--accent', accent)

  const m = /oklch\(([\d.]+) ([\d.]+) ([\d.]+)/.exec(accent)
  if (!m) return
  const L = parseFloat(m[1])
  const C = parseFloat(m[2])
  const H = m[3]
  root.style.setProperty('--accent-strong', `oklch(${r4(Math.max(0.4, L - 0.08))} ${C} ${H})`)
  root.style.setProperty('--accent-soft', `oklch(0.95 ${r4(Math.min(0.04, C * 0.2))} ${H})`)
  root.style.setProperty('--accent-softer', `oklch(0.975 ${r4(Math.min(0.02, C * 0.12))} ${H})`)
  root.style.setProperty('--accent-ring', `oklch(${L} ${C} ${H} / 0.3)`)
}
```

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/lib/theme.test.ts`
Expected: PASS (4 tests).

- [ ] **Step 5: Commit**

```bash
git add ct_ui/src/lib/theme.ts ct_ui/src/lib/theme.test.ts
git commit -m "feat(ct_ui): applyTheme runtime with accent derivation"
```

---

## Task 4: Icon registry

**Files:** `ct_ui/src/components/ui/Icon.tsx`. Test: `ct_ui/src/components/ui/Icon.test.tsx`.

- [ ] **Step 1: Write the failing test**

Create `ct_ui/src/components/ui/Icon.test.tsx`:
```tsx
import { describe, it, expect } from 'vitest'
import { render } from '@testing-library/react'
import { Icon, ICON_PATHS } from './Icon'

describe('Icon', () => {
  it('renders the svg path for a known name', () => {
    const { container } = render(<Icon name="truck" />)
    const path = container.querySelector('path')
    expect(path?.getAttribute('d')).toBe(ICON_PATHS.truck)
    expect(container.querySelector('svg')?.getAttribute('aria-hidden')).toBe('true')
  })
  it('honors size and stroke props', () => {
    const { container } = render(<Icon name="check" size={20} stroke={3} />)
    const svg = container.querySelector('svg')!
    expect(svg.getAttribute('width')).toBe('20')
    expect(svg.getAttribute('stroke-width')).toBe('3')
  })
  it('renders nothing breaking for an unknown name', () => {
    const { container } = render(<Icon name={'nope' as never} />)
    expect(container.querySelector('path')?.getAttribute('d')).toBeNull()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/ui/Icon.test.tsx`
Expected: FAIL — cannot find `./Icon`.

- [ ] **Step 3: Implement `Icon.tsx`** (paths ported verbatim from `icons.jsx`):
```tsx
import type { CSSProperties } from 'react'

export const ICON_PATHS = {
  search: 'M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16Zm10 2-4.35-4.35',
  bell: 'M18 8a6 6 0 1 0-12 0c0 7-3 9-3 9h18s-3-2-3-9M13.7 21a2 2 0 0 1-3.4 0',
  plus: 'M12 5v14M5 12h14',
  grid: 'M3 3h7v7H3zM14 3h7v7h-7zM14 14h7v7h-7zM3 14h7v7H3z',
  chevronDown: 'm6 9 6 6 6-6',
  chevronRight: 'm9 6 6 6-6 6',
  chevronLeft: 'm15 6-6 6 6 6',
  x: 'M18 6 6 18M6 6l12 12',
  more: 'M12 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM19 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM5 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z',
  send: 'm22 2-7 20-4-9-9-4Z',
  sparkles: 'M12 3l1.6 4.6L18 9.2l-4.4 1.6L12 15l-1.6-4.2L6 9.2l4.4-1.6zM19 14l.8 2.2L22 17l-2.2.8L19 20l-.8-2.2L16 17l2.2-.8zM5 15l.7 1.9L7.6 17.6 5.7 18.3 5 20l-.7-1.7L2.4 17.6 4.3 16.9z',
  trash: 'M3 6h18M8 6V4a1 1 0 0 1 1-1h6a1 1 0 0 1 1 1v2m2 0v14a1 1 0 0 1-1 1H6a1 1 0 0 1-1-1V6M10 11v6M14 11v6',
  drag: 'M9 5a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM9 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM9 21a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM15 5a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM15 13a1 1 0 1 0 0-2 1 1 0 0 0 0 2ZM15 21a1 1 0 1 0 0-2 1 1 0 0 0 0 2Z',
  duplicate: 'M8 8h12a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H8a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1ZM4 16a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1h11a1 1 0 0 1 1 1',
  expand: 'M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3M3 16v3a2 2 0 0 0 2 2h3m13-5v3a2 2 0 0 0-2 2h-3',
  refresh: 'M3 12a9 9 0 0 1 15-6.7L21 8M21 3v5h-5M21 12a9 9 0 0 1-15 6.7L3 16M3 21v-5h5',
  check: 'M20 6 9 17l-5-5',
  kpi: 'M3 3v18h18M7 14l3-3 3 3 5-6',
  line: 'M3 3v18h18M7 13l3-4 4 3 4-7',
  bar: 'M3 3v18h18M8 17v-5M13 17V8M18 17v-8',
  donut: 'M12 2a10 10 0 1 0 10 10h-10z M12 2v10',
  table: 'M3 4h18v16H3zM3 9h18M3 14h18M9 4v16M15 4v16',
  form: 'M5 3h14a1 1 0 0 1 1 1v16a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V4a1 1 0 0 1 1-1ZM8 8h8M8 12h8M8 16h4',
  map: 'M9 3 3 6v15l6-3 6 3 6-3V3l-6 3-6-3ZM9 3v15M15 6v15',
  feed: 'M4 6h16M4 12h16M4 18h10',
  health: 'M3 12h4l2-7 4 14 2-7h6',
  notes: 'M4 4h12l4 4v12a0 0 0 0 1 0 0H4a0 0 0 0 1 0 0V4M15 4v5h5',
  arrowUp: 'M12 19V5M5 12l7-7 7 7',
  arrowDown: 'M12 5v14M19 12l-7 7-7-7',
  arrowRight: 'M5 12h14M13 5l7 7-7 7',
  filter: 'M3 5h18l-7 8v6l-4-2v-4z',
  clock: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM12 7v5l3 2',
  alert: 'M12 9v4M12 17h.01M10.3 3.9 2 18a1.7 1.7 0 0 0 1.5 2.5h17A1.7 1.7 0 0 0 22 18L13.7 3.9a1.7 1.7 0 0 0-3 0Z',
  info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18ZM12 11v5M12 8h.01',
  truck: 'M1 4h14v11H1zM15 8h4l3 3v4h-7M5.5 18.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3ZM18.5 18.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3Z',
  box: 'M21 16V8a2 2 0 0 0-1-1.7l-7-4a2 2 0 0 0-2 0l-7 4A2 2 0 0 0 3 8v8a2 2 0 0 0 1 1.7l7 4a2 2 0 0 0 2 0l7-4A2 2 0 0 0 21 16ZM3.3 7 12 12l8.7-5M12 22V12',
  pin: 'M12 21s7-6.7 7-12a7 7 0 1 0-14 0c0 5.3 7 12 7 12ZM12 11a2 2 0 1 0 0-4 2 2 0 0 0 0 4Z',
  layers: 'm12 2 9 5-9 5-9-5 9-5ZM3 12l9 5 9-5M3 17l9 5 9-5',
  settings: 'M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6Z M19.4 15a1.6 1.6 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.6 1.6 0 0 0-2.7 1.1V21a2 2 0 0 1-4 0v-.1A1.6 1.6 0 0 0 7 19.4a1.6 1.6 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.6 1.6 0 0 0-1.1-2.7H1a2 2 0 0 1 0-4h.1A1.6 1.6 0 0 0 2.6 7a1.6 1.6 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.6 1.6 0 0 0 1.8.3H7a1.6 1.6 0 0 0 1-1.5V1a2 2 0 0 1 4 0v.1a1.6 1.6 0 0 0 2.7 1.1l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.6 1.6 0 0 0-.3 1.8V7a1.6 1.6 0 0 0 1.5 1H21a2 2 0 0 1 0 4h-.1a1.6 1.6 0 0 0-1.5 1Z',
  home: 'M3 10.5 12 3l9 7.5M5 9.5V21h14V9.5',
  star: 'M12 3l2.7 5.5 6 .9-4.3 4.2 1 6-5.4-2.8L6.6 19.6l1-6L3.3 9.4l6-.9z',
  command: 'M9 9V6a3 3 0 1 0-3 3h12a3 3 0 1 0-3-3v3m0 6v3a3 3 0 1 0 3-3H6a3 3 0 1 0 3 3v-3',
  inbox: 'M3 12h5l2 3h4l2-3h5M5 5h14a2 2 0 0 1 2 2v10a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V7a2 2 0 0 1 2-2Z',
  download: 'M12 3v12M7 11l5 5 5-5M5 21h14',
  share: 'M18 8a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM6 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM18 22a3 3 0 1 0 0-6 3 3 0 0 0 0 6ZM8.6 13.5l6.8 4M15.4 6.5l-6.8 4',
} as const

export type IconName = keyof typeof ICON_PATHS

export function Icon({
  name, size = 16, stroke = 1.75, fill = 'none', className = '', style = {},
}: {
  name: IconName
  size?: number
  stroke?: number
  fill?: string
  className?: string
  style?: CSSProperties
}) {
  const d = ICON_PATHS[name]
  return (
    <svg
      className={className} width={size} height={size} viewBox="0 0 24 24"
      fill={name === 'donut' && fill !== 'none' ? fill : 'none'}
      stroke="currentColor" strokeWidth={stroke} strokeLinecap="round" strokeLinejoin="round"
      style={{ flex: 'none', display: 'block', ...style }} aria-hidden="true"
    >
      <path d={d} />
    </svg>
  )
}
```

(For an unknown name `d` is `undefined`, so React omits the `d` attribute — an invisible, valid, crash-free `<path>`. The test asserts exactly this: `querySelector('path')?.getAttribute('d')` is `null`.)

- [ ] **Step 4: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/ui/Icon.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 5: Commit**

```bash
git add ct_ui/src/components/ui/Icon.tsx ct_ui/src/components/ui/Icon.test.tsx
git commit -m "feat(ct_ui): port Icon registry"
```

---

## Task 5: `cx` helper + Button + IconButton

**Files:** `ct_ui/src/lib/cx.ts`, `ct_ui/src/components/ui/Button.tsx`, `ct_ui/src/components/ui/IconButton.tsx`, append button rules to `ct_ui/src/components/ui/ui.css`. Test: `ct_ui/src/components/ui/Button.test.tsx`.

- [ ] **Step 1: Write the failing test**

Create `ct_ui/src/components/ui/Button.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { Button } from './Button'
import { IconButton } from './IconButton'

describe('Button', () => {
  it('defaults to the primary variant', () => {
    render(<Button>Add card</Button>)
    expect(screen.getByRole('button', { name: 'Add card' })).toHaveClass('btn-primary')
  })
  it('applies variant and size classes', () => {
    render(<Button variant="ghost" size="sm">x</Button>)
    const btn = screen.getByRole('button', { name: 'x' })
    expect(btn).toHaveClass('btn-ghost', 'sm')
  })
  it('fires onClick', async () => {
    const onClick = vi.fn()
    render(<Button onClick={onClick}>go</Button>)
    await userEvent.click(screen.getByRole('button', { name: 'go' }))
    expect(onClick).toHaveBeenCalledOnce()
  })
})

describe('IconButton', () => {
  it('exposes an accessible label and renders the icon', () => {
    const { container } = render(<IconButton name="settings" label="Settings" />)
    const btn = screen.getByRole('button', { name: 'Settings' })
    expect(btn).toHaveClass('icon-btn')
    expect(container.querySelector('svg')).toBeInTheDocument()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/ui/Button.test.tsx`
Expected: FAIL — cannot find `./Button`.

- [ ] **Step 3: Implement `cx.ts`**:
```ts
/** Join truthy class names. */
export function cx(...parts: Array<string | false | null | undefined>): string {
  return parts.filter(Boolean).join(' ')
}
```

Implement `Button.tsx`:
```tsx
import type { ButtonHTMLAttributes } from 'react'
import { cx } from '../../lib/cx'

type Variant = 'primary' | 'outline' | 'ghost'

export function Button({
  variant = 'primary', size = 'md', className, ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { variant?: Variant; size?: 'sm' | 'md' }) {
  // type="button" before {...rest} so it defaults to non-submitting but callers can override with type="submit".
  return <button type="button" {...rest} className={cx(`btn-${variant}`, size === 'sm' && 'sm', className)} />
}
```

Implement `IconButton.tsx`:
```tsx
import type { ButtonHTMLAttributes } from 'react'
import { cx } from '../../lib/cx'
import { Icon, type IconName } from './Icon'

export function IconButton({
  name, label, size = 18, className, ...rest
}: ButtonHTMLAttributes<HTMLButtonElement> & { name: IconName; label: string; size?: number }) {
  return (
    <button type="button" {...rest} className={cx('icon-btn', className)} aria-label={label} title={label}>
      <Icon name={name} size={size} />
    </button>
  )
}
```

- [ ] **Step 4: Append button styles to `ui.css`** (ported from `components.css`):
```css
/* ---------- buttons ---------- */
.btn-primary, .btn-outline, .btn-ghost {
  display: inline-flex; align-items: center; gap: 7px;
  font-size: 13px; font-weight: 600; border-radius: var(--radius-sm);
  padding: 8px 13px; border: 1px solid transparent; white-space: nowrap;
  transition: background .14s, border-color .14s, transform .06s, box-shadow .14s;
}
.btn-primary { background: var(--accent); color: #fff; box-shadow: 0 1px 2px rgba(22,29,39,.12); }
.btn-primary:hover { background: var(--accent-strong); }
.btn-primary:active { transform: translateY(.5px); }
.btn-outline { background: var(--surface); color: var(--text); border-color: var(--border-strong); }
.btn-outline:hover { border-color: var(--accent); color: var(--accent-strong); background: var(--accent-softer); }
.btn-ghost { background: transparent; color: var(--text-soft); padding: 7px 11px; }
.btn-ghost:hover { background: var(--gray-100); color: var(--text); }
.btn-ghost.sm, .btn-primary.sm { padding: 7px 11px; font-size: 12.5px; }
.btn-ghost.sm { color: var(--text-soft); }

.icon-btn {
  width: 34px; height: 34px; border-radius: var(--radius-sm); border: none; background: transparent;
  color: var(--text-soft); display: grid; place-items: center; transition: background .14s, color .14s;
}
.icon-btn:hover { background: var(--gray-100); color: var(--text); }
```

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/ui/Button.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/lib/cx.ts ct_ui/src/components/ui/Button.tsx ct_ui/src/components/ui/IconButton.tsx ct_ui/src/components/ui/ui.css ct_ui/src/components/ui/Button.test.tsx
git commit -m "feat(ct_ui): Button + IconButton primitives"
```

---

## Task 6: Pill

**Files:** `ct_ui/src/components/ui/Pill.tsx`, append to `ui.css`. Test: `ct_ui/src/components/ui/Pill.test.tsx`.

- [ ] **Step 1: Write the failing test**

Create `ct_ui/src/components/ui/Pill.test.tsx`:
```tsx
import { describe, it, expect } from 'vitest'
import { render, screen } from '@testing-library/react'
import { Pill } from './Pill'

describe('Pill', () => {
  it('defaults to the neutral tone', () => {
    render(<Pill>In stock</Pill>)
    expect(screen.getByText('In stock')).toHaveClass('pill', 'pill-neutral')
  })
  it('applies the requested tone', () => {
    render(<Pill tone="pos">Up</Pill>)
    expect(screen.getByText('Up')).toHaveClass('pill', 'pill-pos')
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/ui/Pill.test.tsx`
Expected: FAIL — cannot find `./Pill`.

- [ ] **Step 3: Implement `Pill.tsx`**:
```tsx
import type { ReactNode } from 'react'
import { cx } from '../../lib/cx'

export type PillTone = 'pos' | 'neg' | 'warn' | 'neutral' | 'accent'

export function Pill({ tone = 'neutral', className, children }: {
  tone?: PillTone
  className?: string
  children: ReactNode
}) {
  return <span className={cx('pill', `pill-${tone}`, className)}>{children}</span>
}
```

- [ ] **Step 4: Append pill styles to `ui.css`** (new, token-driven — the prototype inline-styles its pills; this is the reusable version):
```css
/* ---------- pill ---------- */
.pill {
  display: inline-flex; align-items: center; gap: 4px;
  font-size: 11px; font-weight: 600; line-height: 1; padding: 3px 8px; border-radius: 999px;
}
[data-theme="precise"] .pill { border-radius: var(--radius-sm); }
.pill-pos { background: var(--pos-soft); color: var(--pos); }
.pill-neg { background: var(--neg-soft); color: var(--neg); }
.pill-warn { background: var(--warn-soft); color: var(--warn); }
.pill-neutral { background: var(--gray-100); color: var(--text-soft); }
.pill-accent { background: var(--accent-soft); color: var(--accent-strong); }
```

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/ui/Pill.test.tsx`
Expected: PASS (2 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/components/ui/Pill.tsx ct_ui/src/components/ui/ui.css ct_ui/src/components/ui/Pill.test.tsx
git commit -m "feat(ct_ui): Pill primitive"
```

---

## Task 7: Popover

**Files:** `ct_ui/src/components/ui/Popover.tsx`, append to `ui.css`. Test: `ct_ui/src/components/ui/Popover.test.tsx`.

- [ ] **Step 1: Write the failing test**

Create `ct_ui/src/components/ui/Popover.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { Popover } from './Popover'

describe('Popover', () => {
  it('closes on outside mousedown', () => {
    const onClose = vi.fn()
    render(
      <div>
        <button data-testid="outside">outside</button>
        <Popover onClose={onClose} className="menu-pop"><button>item</button></Popover>
      </div>
    )
    fireEvent.mouseDown(screen.getByTestId('outside'))
    expect(onClose).toHaveBeenCalledOnce()
  })
  it('does NOT close on mousedown inside the panel', () => {
    const onClose = vi.fn()
    render(<Popover onClose={onClose}><button>item</button></Popover>)
    fireEvent.mouseDown(screen.getByText('item'))
    expect(onClose).not.toHaveBeenCalled()
  })
  it('closes on Escape', () => {
    const onClose = vi.fn()
    render(<Popover onClose={onClose}><button>item</button></Popover>)
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledOnce()
  })
  it('does NOT close on mousedown on the registered trigger', () => {
    const onClose = vi.fn()
    function Harness() {
      const triggerRef = useRef<HTMLButtonElement>(null)
      return (
        <div>
          <button ref={triggerRef} data-testid="trigger">toggle</button>
          <Popover onClose={onClose} triggerRef={triggerRef}><button>item</button></Popover>
        </div>
      )
    }
    render(<Harness />)
    fireEvent.mouseDown(screen.getByTestId('trigger'))
    expect(onClose).not.toHaveBeenCalled()
  })
})
```

(The test file imports `useRef` from `react` alongside the testing-library imports.)

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/ui/Popover.test.tsx`
Expected: FAIL — cannot find `./Popover`.

- [ ] **Step 3: Implement `Popover.tsx`** (the consumer renders the trigger and toggles `open`; this primitive only renders the panel + handles outside-click/Escape):
```tsx
import { useEffect, useRef, type ReactNode, type RefObject } from 'react'

export function Popover({ onClose, triggerRef, className = '', role = 'menu', children }: {
  onClose: () => void
  /** The element that toggles the popover. Mousedowns on it are ignored so the
   *  trigger's own click handler can close it, instead of this closing it and
   *  the trigger immediately re-opening it. */
  triggerRef?: RefObject<HTMLElement | null>
  className?: string
  role?: string
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useEffect(() => {
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node
      if (ref.current?.contains(target)) return
      if (triggerRef?.current?.contains(target)) return
      onClose()
    }
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onClose() }
    // capture phase so it runs before React's bubbling handlers
    document.addEventListener('mousedown', onDown, true)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown, true)
      document.removeEventListener('keydown', onKey)
    }
  }, [onClose, triggerRef])

  return (
    <div ref={ref} role={role} className={className} style={{ animation: 'pop-in .14s ease' }}>
      {children}
    </div>
  )
}
```

Consumers that render a toggle trigger should pass its ref as `triggerRef` so clicking the trigger while open cleanly closes (rather than close-then-reopen). The gallery (Task 11) and Plan 3/4/5 consumers (CardShell menu, AddCardMenu, AlertsDropdown) use this.

- [ ] **Step 4: Append popover styles to `ui.css`** (ported `.menu-pop` + `.lib-pop` + `.alerts-pop` — used by Plan 3/4/5 consumers):
```css
/* ---------- popovers ---------- */
.menu-pop {
  position: absolute; right: 0; top: calc(100% + 6px); z-index: 40; min-width: 180px;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius-sm);
  box-shadow: var(--shadow-pop); padding: 5px; display: flex; flex-direction: column; gap: 1px;
}
.menu-pop button {
  display: flex; align-items: center; gap: 10px; padding: 8px 9px; border: none; background: transparent;
  color: var(--text); font-size: 13px; border-radius: 6px; text-align: left; transition: background .1s;
}
.menu-pop button:hover { background: var(--gray-100); }
.menu-pop button.danger { color: var(--neg); }
.menu-pop button.danger:hover { background: var(--neg-soft); }
.menu-pop button svg { color: var(--text-faint); }
.menu-pop button.danger svg { color: var(--neg); }
.lib-pop {
  position: absolute; right: 0; top: calc(100% + 8px); z-index: 45; width: 320px;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow-pop); overflow: hidden;
}
.alerts-pop {
  position: absolute; right: 0; top: calc(100% + 10px); z-index: 50; width: 380px; max-width: 90vw;
  background: var(--surface); border: 1px solid var(--border); border-radius: var(--radius); box-shadow: var(--shadow-pop); overflow: hidden;
}
```

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/ui/Popover.test.tsx`
Expected: PASS (3 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/components/ui/Popover.tsx ct_ui/src/components/ui/ui.css ct_ui/src/components/ui/Popover.test.tsx
git commit -m "feat(ct_ui): Popover primitive (outside-click + escape)"
```

---

## Task 8: useDialog hook + Drawer

**Files:** `ct_ui/src/components/ui/useDialog.ts`, `ct_ui/src/components/ui/Drawer.tsx`, append to `ui.css`. Test: `ct_ui/src/components/ui/Drawer.test.tsx`.

- [ ] **Step 1: Write the failing test**

Create `ct_ui/src/components/ui/Drawer.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { Drawer } from './Drawer'

function open(onClose = vi.fn()) {
  render(
    <Drawer open onClose={onClose} title="Alert detail">
      <button>first</button>
      <button>last</button>
    </Drawer>
  )
  return onClose
}

describe('Drawer', () => {
  it('renders nothing when closed', () => {
    const { container } = render(<Drawer open={false} onClose={() => {}} title="x">body</Drawer>)
    expect(container).toBeEmptyDOMElement()
  })
  it('is a labelled modal dialog and moves focus inside on open', () => {
    open()
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(dialog).toHaveAccessibleName('Alert detail')
    expect(dialog.contains(document.activeElement)).toBe(true)
  })
  it('closes on Escape', () => {
    const onClose = open()
    fireEvent.keyDown(document, { key: 'Escape' })
    expect(onClose).toHaveBeenCalledOnce()
  })
  it('closes on scrim click', () => {
    const onClose = vi.fn()
    const { container } = render(<Drawer open onClose={onClose} title="x">body</Drawer>)
    fireEvent.click(container.querySelector('.drawer-scrim')!)
    expect(onClose).toHaveBeenCalledOnce()
  })
  it('traps Tab from the last focusable back to the first (the Close button)', () => {
    open()
    // Close is the first focusable in DOM order (drawer head), then the two
    // content buttons — so Tab off the last wraps back to Close.
    const close = screen.getByRole('button', { name: 'Close' })
    const last = screen.getByRole('button', { name: 'last' })
    last.focus()
    fireEvent.keyDown(document, { key: 'Tab' })
    expect(document.activeElement).toBe(close)
  })
  it('traps Shift+Tab from the first focusable to the last', () => {
    open()
    const close = screen.getByRole('button', { name: 'Close' })
    const last = screen.getByRole('button', { name: 'last' })
    close.focus()
    fireEvent.keyDown(document, { key: 'Tab', shiftKey: true })
    expect(document.activeElement).toBe(last)
  })
})
```

> The Close button lives INSIDE the drawer (in `drawer-head`) and is the first focusable, so it's part of the focus-trap cycle — do NOT move it outside the trapped `<aside>`.

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/ui/Drawer.test.tsx`
Expected: FAIL — cannot find `./Drawer`.

- [ ] **Step 3: Implement `useDialog.ts`** (Escape + focus-in-on-open + Tab trap; restores focus on close):
```ts
import { useEffect, type RefObject } from 'react'

const FOCUSABLE = 'button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'

export function useDialog(ref: RefObject<HTMLElement | null>, opts: { open: boolean; onClose: () => void }) {
  const { open, onClose } = opts
  useEffect(() => {
    if (!open) return
    const el = ref.current
    const prevFocus = document.activeElement as HTMLElement | null
    const focusables = () =>
      Array.from(el?.querySelectorAll<HTMLElement>(FOCUSABLE) ?? []).filter((n) => !n.hasAttribute('disabled'))
    ;(focusables()[0] ?? el)?.focus()

    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'Escape') { onClose(); return }
      if (e.key === 'Tab') {
        const items = focusables()
        if (items.length === 0) { e.preventDefault(); return }
        const first = items[0]
        const last = items[items.length - 1]
        if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus() }
        else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus() }
      }
    }
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('keydown', onKey)
      prevFocus?.focus?.()
    }
  }, [open, onClose, ref])
}
```

Implement `Drawer.tsx`:
```tsx
import { useRef, type ReactNode } from 'react'
import { useDialog } from './useDialog'
import { IconButton } from './IconButton'

export function Drawer({ open, onClose, title, children, footer }: {
  open: boolean
  onClose: () => void
  title?: string
  children: ReactNode
  footer?: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useDialog(ref, { open, onClose })
  if (!open) return null
  return (
    <>
      <div className="drawer-scrim" style={{ animation: 'fade-in .16s ease' }} onClick={onClose} />
      <aside
        ref={ref} className="drawer" role="dialog" aria-modal="true" aria-label={title}
        tabIndex={-1} style={{ animation: 'slide-in-right .26s cubic-bezier(.2,.8,.2,1)' }}
      >
        <div className="drawer-head">
          <div className="eyebrow" style={{ fontSize: 10.5, color: 'var(--text-faint)' }}>{title}</div>
          <IconButton name="x" label="Close" onClick={onClose} />
        </div>
        <div className="drawer-body scroll">{children}</div>
        {footer && <div className="drawer-foot">{footer}</div>}
      </aside>
    </>
  )
}
```

- [ ] **Step 4: Append drawer styles to `ui.css`** (ported):
```css
/* ---------- drawer ---------- */
.drawer-scrim { position: fixed; inset: 0; background: rgba(22,29,39,.32); z-index: 60; }
.drawer {
  position: fixed; top: 0; right: 0; bottom: 0; width: 440px; max-width: 92vw; z-index: 61;
  background: var(--surface); border-left: 1px solid var(--border); box-shadow: var(--shadow-pop);
  display: flex; flex-direction: column;
}
.drawer:focus-visible { outline: none; }
.drawer-head { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 10px; padding: 12px 14px; border-bottom: 1px solid var(--border); }
.drawer-body { flex: 1; overflow-y: auto; padding: 22px; }
.drawer-foot { flex: none; padding: 16px 22px; border-top: 1px solid var(--border); background: var(--surface-2); }
```

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/ui/Drawer.test.tsx`
Expected: PASS (5 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/components/ui/useDialog.ts ct_ui/src/components/ui/Drawer.tsx ct_ui/src/components/ui/ui.css ct_ui/src/components/ui/Drawer.test.tsx
git commit -m "feat(ct_ui): Drawer primitive + useDialog (escape, scrim, focus trap)"
```

---

## Task 9: Modal

**Files:** `ct_ui/src/components/ui/Modal.tsx`, append to `ui.css`. Test: `ct_ui/src/components/ui/Modal.test.tsx`.

- [ ] **Step 1: Write the failing test**

Create `ct_ui/src/components/ui/Modal.test.tsx`:
```tsx
import { describe, it, expect, vi } from 'vitest'
import { render, screen, fireEvent } from '@testing-library/react'
import { Modal } from './Modal'

describe('Modal', () => {
  it('renders nothing when closed', () => {
    const { container } = render(<Modal open={false} onClose={() => {}} title="x">body</Modal>)
    expect(container).toBeEmptyDOMElement()
  })
  it('is a labelled modal dialog when open', () => {
    render(<Modal open onClose={() => {}} title="On-time delivery"><div>body</div></Modal>)
    const dialog = screen.getByRole('dialog')
    expect(dialog).toHaveAttribute('aria-modal', 'true')
    expect(dialog).toHaveAccessibleName('On-time delivery')
  })
  it('closes on Escape and on scrim click', () => {
    const onClose = vi.fn()
    const { container } = render(<Modal open onClose={onClose} title="x">body</Modal>)
    fireEvent.keyDown(document, { key: 'Escape' })
    fireEvent.click(container.querySelector('.modal-scrim')!)
    expect(onClose).toHaveBeenCalledTimes(2)
  })
  it('does not close when the card itself is clicked', () => {
    const onClose = vi.fn()
    render(<Modal open onClose={onClose} title="x"><div>inner</div></Modal>)
    fireEvent.click(screen.getByText('inner'))
    expect(onClose).not.toHaveBeenCalled()
  })
})
```

- [ ] **Step 2: Run to verify it fails**

Run: `cd ct_ui && npx vitest run src/components/ui/Modal.test.tsx`
Expected: FAIL — cannot find `./Modal`.

- [ ] **Step 3: Implement `Modal.tsx`** (scrim click closes only when the scrim itself — not a child — is the target):
```tsx
import { useRef, type ReactNode, type MouseEvent } from 'react'
import { useDialog } from './useDialog'
import { IconButton } from './IconButton'

export function Modal({ open, onClose, title, subtitle, children }: {
  open: boolean
  onClose: () => void
  title?: string
  subtitle?: string
  children: ReactNode
}) {
  const ref = useRef<HTMLDivElement>(null)
  useDialog(ref, { open, onClose })
  if (!open) return null
  const onScrim = (e: MouseEvent) => { if (e.target === e.currentTarget) onClose() }
  return (
    <div className="modal-scrim" style={{ animation: 'fade-in .16s ease' }} onClick={onScrim}>
      <div
        ref={ref} className="modal-card" role="dialog" aria-modal="true" aria-label={title}
        tabIndex={-1} style={{ animation: 'pop-in .18s ease' }}
      >
        <div className="modal-head">
          <div style={{ minWidth: 0 }}>
            <div style={{ fontSize: 17, fontWeight: 700, letterSpacing: '-0.015em' }}>{title}</div>
            {subtitle && <div style={{ fontSize: 12, color: 'var(--text-soft)' }}>{subtitle}</div>}
          </div>
          <IconButton name="x" label="Close" onClick={onClose} />
        </div>
        <div className="modal-body scroll">{children}</div>
      </div>
    </div>
  )
}
```

- [ ] **Step 4: Append modal styles to `ui.css`** (ported `.modal-scrim`/`.modal-card` + head/body):
```css
/* ---------- modal ---------- */
.modal-scrim { position: fixed; inset: 0; background: rgba(22,29,39,.4); z-index: 70; display: grid; place-items: center; padding: 5vh 4vw; }
.modal-card { background: var(--surface); border-radius: var(--radius-lg); box-shadow: var(--shadow-pop); width: min(880px, 100%); max-height: 90vh; display: flex; flex-direction: column; overflow: hidden; }
.modal-card:focus-visible { outline: none; }
.modal-head { flex: none; display: flex; align-items: center; justify-content: space-between; gap: 12px; padding: 16px 18px; border-bottom: 1px solid var(--border); }
.modal-body { flex: 1; overflow-y: auto; padding: 18px; }
```

- [ ] **Step 5: Run to verify it passes**

Run: `cd ct_ui && npx vitest run src/components/ui/Modal.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/components/ui/Modal.tsx ct_ui/src/components/ui/ui.css ct_ui/src/components/ui/Modal.test.tsx
git commit -m "feat(ct_ui): Modal primitive"
```

---

## Task 10: Toast store + ToastHost

**Files:** `ct_ui/src/store/toast.ts`, `ct_ui/src/components/ui/ToastHost.tsx`, append to `ui.css`. Tests: `ct_ui/src/store/toast.test.ts`, `ct_ui/src/components/ui/ToastHost.test.tsx`.

- [ ] **Step 1: Write the failing tests**

Create `ct_ui/src/store/toast.test.ts`:
```ts
import { describe, it, expect, beforeEach, vi, afterEach } from 'vitest'
import { useToastStore } from './toast'

describe('toast store', () => {
  beforeEach(() => { useToastStore.setState({ toasts: [] }); vi.useFakeTimers() })
  afterEach(() => { vi.useRealTimers() })

  it('push adds a toast with an id and default kind', () => {
    useToastStore.getState().push('Saved')
    const toasts = useToastStore.getState().toasts
    expect(toasts).toHaveLength(1)
    expect(toasts[0]).toMatchObject({ msg: 'Saved', kind: 'ok' })
    expect(typeof toasts[0].id).toBe('number')
  })
  it('auto-dismisses after 2600ms', () => {
    useToastStore.getState().push('Bye', 'warn')
    expect(useToastStore.getState().toasts).toHaveLength(1)
    vi.advanceTimersByTime(2600)
    expect(useToastStore.getState().toasts).toHaveLength(0)
  })
  it('dismiss removes a specific toast', () => {
    useToastStore.getState().push('a')
    const id = useToastStore.getState().toasts[0].id
    useToastStore.getState().dismiss(id)
    expect(useToastStore.getState().toasts).toHaveLength(0)
  })
})
```

Create `ct_ui/src/components/ui/ToastHost.test.tsx`:
```tsx
import { describe, it, expect, beforeEach } from 'vitest'
import { render, screen, act } from '@testing-library/react'
import { ToastHost } from './ToastHost'
import { useToastStore } from '../../store/toast'

describe('ToastHost', () => {
  beforeEach(() => { useToastStore.setState({ toasts: [] }) })
  it('renders pushed toasts in an aria-live region', () => {
    render(<ToastHost />)
    act(() => { useToastStore.setState({ toasts: [{ id: 1, msg: 'Card added', kind: 'ok' }] }) })
    const msg = screen.getByText('Card added')
    expect(msg).toBeInTheDocument()
    expect(msg.closest('.toast-stack')).toHaveAttribute('aria-live', 'polite')
  })
})
```

- [ ] **Step 2: Run to verify they fail**

Run: `cd ct_ui && npx vitest run src/store/toast.test.ts src/components/ui/ToastHost.test.tsx`
Expected: FAIL — cannot find modules.

- [ ] **Step 3: Implement `store/toast.ts`**:
```ts
import { create } from 'zustand'

export type ToastKind = 'ok' | 'warn' | 'neutral'
export interface Toast { id: number; msg: string; kind: ToastKind }

interface ToastState {
  toasts: Toast[]
  push: (msg: string, kind?: ToastKind) => void
  dismiss: (id: number) => void
}

let _id = 0

export const useToastStore = create<ToastState>((set) => ({
  toasts: [],
  push: (msg, kind = 'ok') => {
    const id = ++_id
    set((s) => ({ toasts: [...s.toasts, { id, msg, kind }] }))
    setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), 2600)
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}))
```

Implement `components/ui/ToastHost.tsx`:
```tsx
import { useToastStore, type ToastKind } from '../../store/toast'
import { Icon } from './Icon'

const DOT: Record<ToastKind, string> = {
  ok: 'var(--pos)', warn: 'var(--warn)', neutral: 'var(--text-faint)',
}

export function ToastHost() {
  const toasts = useToastStore((s) => s.toasts)
  return (
    <div className="toast-stack" aria-live="polite">
      {toasts.map((t) => (
        <div key={t.id} className="toast" style={{ animation: 'pop-in .16s ease' }}>
          <span style={{
            width: 16, height: 16, borderRadius: 999, flex: 'none',
            background: DOT[t.kind], display: 'grid', placeItems: 'center',
          }}>
            <Icon name={t.kind === 'warn' ? 'alert' : 'check'} size={10} stroke={3} style={{ color: '#fff' }} />
          </span>
          <span>{t.msg}</span>
        </div>
      ))}
    </div>
  )
}
```

- [ ] **Step 4: Append toast styles to `ui.css`** (ported):
```css
/* ---------- toasts ---------- */
.toast-stack { position: fixed; bottom: 20px; left: 50%; transform: translateX(-50%); z-index: 90; display: flex; flex-direction: column; gap: 8px; align-items: center; }
.toast { display: flex; align-items: center; gap: 9px; background: var(--gray-900); color: #fff; padding: 9px 14px 9px 11px; border-radius: 999px; font-size: 13px; font-weight: 500; box-shadow: var(--shadow-pop); }
```

- [ ] **Step 5: Run to verify they pass**

Run: `cd ct_ui && npx vitest run src/store/toast.test.ts src/components/ui/ToastHost.test.tsx`
Expected: PASS (4 tests).

- [ ] **Step 6: Commit**

```bash
git add ct_ui/src/store/toast.ts ct_ui/src/components/ui/ToastHost.tsx ct_ui/src/components/ui/ui.css ct_ui/src/store/toast.test.ts ct_ui/src/components/ui/ToastHost.test.tsx
git commit -m "feat(ct_ui): Toast store + ToastHost"
```

---

## Task 11: Primitives gallery App + Docker + compose

**Files:** rewrite `ct_ui/src/App.tsx`; create `ct_ui/Dockerfile`, `ct_ui/nginx.conf`; modify root `docker-compose.yml`. (No unit test — verified by build + manual visual check.)

- [ ] **Step 1: Replace `ct_ui/src/App.tsx`** with a temporary gallery that exercises every primitive and the theme system:
```tsx
import { useEffect, useRef, useState } from 'react'
import { applyTheme, type ThemeName, type Density } from './lib/theme'
import { Button } from './components/ui/Button'
import { IconButton } from './components/ui/IconButton'
import { Pill } from './components/ui/Pill'
import { Popover } from './components/ui/Popover'
import { Drawer } from './components/ui/Drawer'
import { Modal } from './components/ui/Modal'
import { ToastHost } from './components/ui/ToastHost'
import { Icon } from './components/ui/Icon'
import { useToastStore } from './store/toast'

const ACCENT = 'oklch(0.58 0.15 252)'

export default function App() {
  const [theme, setTheme] = useState<ThemeName>('calm')
  const [density, setDensity] = useState<Density>('comfortable')
  const [menuOpen, setMenuOpen] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const [modalOpen, setModalOpen] = useState(false)
  const menuAnchor = useRef<HTMLDivElement>(null)
  const push = useToastStore((s) => s.push)

  useEffect(() => { applyTheme({ theme, accent: ACCENT, density }) }, [theme, density])

  return (
    <div style={{ padding: 32, display: 'flex', flexDirection: 'column', gap: 24, maxWidth: 760, margin: '0 auto' }}>
      <h1 style={{ fontSize: 22, fontWeight: 800, letterSpacing: '-0.02em', margin: 0 }}>ct_ui primitives</h1>

      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap' }}>
        {(['calm', 'precise', 'soft'] as ThemeName[]).map((t) => (
          <Button key={t} variant={theme === t ? 'primary' : 'outline'} size="sm" onClick={() => setTheme(t)}>{t}</Button>
        ))}
        <Button variant="ghost" size="sm" onClick={() => setDensity((d) => (d === 'compact' ? 'comfortable' : 'compact'))}>
          density: {density}
        </Button>
      </div>

      <section style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <Button>Primary</Button>
        <Button variant="outline">Outline</Button>
        <Button variant="ghost">Ghost</Button>
        <IconButton name="settings" label="Settings" />
        <Pill tone="pos">In stock</Pill>
        <Pill tone="warn">Low</Pill>
        <Pill tone="neg">Backorder</Pill>
        <Pill tone="accent">AI</Pill>
      </section>

      <section style={{ display: 'flex', gap: 10, alignItems: 'center', flexWrap: 'wrap' }}>
        <div ref={menuAnchor} style={{ position: 'relative' }}>
          <Button variant="outline" size="sm" onClick={() => setMenuOpen((o) => !o)}>Menu ▾</Button>
          {menuOpen && (
            <Popover onClose={() => setMenuOpen(false)} triggerRef={menuAnchor} className="menu-pop">
              <button onClick={() => { push('Refreshed'); setMenuOpen(false) }}><Icon name="refresh" size={15} /> Refresh</button>
              <button onClick={() => setMenuOpen(false)}><Icon name="duplicate" size={15} /> Duplicate</button>
              <button className="danger" onClick={() => setMenuOpen(false)}><Icon name="trash" size={15} /> Remove</button>
            </Popover>
          )}
        </div>
        <Button variant="outline" size="sm" onClick={() => setDrawerOpen(true)}>Open drawer</Button>
        <Button variant="outline" size="sm" onClick={() => setModalOpen(true)}>Open modal</Button>
        <Button variant="ghost" size="sm" onClick={() => push('Saved successfully', 'ok')}>Toast ok</Button>
        <Button variant="ghost" size="sm" onClick={() => push('Fill required fields', 'warn')}>Toast warn</Button>
      </section>

      <Drawer open={drawerOpen} onClose={() => setDrawerOpen(false)} title="Alert detail"
        footer={<Button onClick={() => setDrawerOpen(false)}>Acknowledge</Button>}>
        <p style={{ fontSize: 13.5, lineHeight: 1.6, color: 'var(--text-soft)' }}>
          A right-side drawer with a focus trap, scrim, and slide-in animation.
        </p>
      </Drawer>

      <Modal open={modalOpen} onClose={() => setModalOpen(false)} title="On-time delivery" subtitle="Last 14 days">
        <div style={{ height: 200, display: 'grid', placeItems: 'center', color: 'var(--text-faint)' }}>
          Fullscreen card body goes here (Plan 3).
        </div>
      </Modal>

      <ToastHost />
    </div>
  )
}
```

- [ ] **Step 2: Verify it builds and typechecks**

Run: `cd ct_ui && npm run build`
Expected: `tsc -b` + `vite build` succeed (this confirms every primitive's types line up and the gallery compiles).

- [ ] **Step 3: Create `ct_ui/Dockerfile`** (mirrors `ct_config`, port 5174):
```dockerfile
FROM node:20-alpine AS build

WORKDIR /app

COPY package.json package-lock.json ./
RUN npm ci

COPY . .
RUN npm run build

FROM nginx:alpine

COPY --from=build /app/dist /usr/share/nginx/html
COPY nginx.conf /etc/nginx/conf.d/default.conf

EXPOSE 5174
```

- [ ] **Step 4: Create `ct_ui/nginx.conf`** (listens 5174, proxies `/api/` to `ct-api`):
```nginx
server {
    listen 5174;
    root /usr/share/nginx/html;
    index index.html;

    location /api/ {
        proxy_pass http://ct-api:8001;
        proxy_set_header Host $host;
        proxy_set_header X-Real-IP $remote_addr;
    }

    location / {
        try_files $uri $uri/ /index.html;
    }
}
```

- [ ] **Step 5: Add the `ct-ui` service to root `docker-compose.yml`**

Insert this service right after the existing `ct-config` service block (match the surrounding indentation — two spaces):
```yaml
  ct-ui:
    build:
      context: ./ct_ui
      dockerfile: Dockerfile
    ports:
      - "5174:5174"
    depends_on:
      ct-api:
        condition: service_healthy
    restart: unless-stopped
```

- [ ] **Step 6: Verify the compose file parses**

Run: `docker compose config >/dev/null && echo "compose ok"`
Expected: prints `compose ok` (no YAML/schema errors).

- [ ] **Step 7: Commit**

```bash
git add ct_ui/src/App.tsx ct_ui/Dockerfile ct_ui/nginx.conf docker-compose.yml
git commit -m "feat(ct_ui): primitives gallery app + docker service on 5174"
```

---

## Task 12: Full green — typecheck, tests, lint, build

**Files:** none (verification only).

- [ ] **Step 1: Run the whole Vitest suite**

Run: `cd ct_ui && npm run test`
Expected: ALL pass (theme: 4, tokens: 2, Icon: 3, Button/IconButton: 4, Pill: 2, Popover: 3, Drawer: 5, Modal: 4, toast store: 3, ToastHost: 1 ≈ **31 tests**), no failures.

- [ ] **Step 2: Typecheck + build**

Run: `cd ct_ui && npm run build`
Expected: `tsc -b` and `vite build` succeed with no errors.

- [ ] **Step 3: Lint**

Run: `cd ct_ui && npm run lint`
Expected: no errors. (Fix any lint errors the scaffolding surfaces; warnings are acceptable.)

- [ ] **Step 4: Manual visual check (record result)**

Run: `cd ct_ui && npm run dev` and open http://localhost:5174. Confirm: the gallery renders in Hanken Grotesk; switching **calm/precise/soft** visibly changes radii/shadows/eyebrows; the density toggle changes spacing; the menu popover opens and closes on outside-click/Escape; the drawer slides in from the right with a scrim and traps focus; the modal centers over a scrim; toasts appear bottom-center and auto-dismiss. Stop the dev server when done.

- [ ] **Step 5: Commit (if any incidental fixes)**

```bash
git add -A
git commit -m "chore(ct_ui): foundation green (tests + build + lint)" || echo "nothing to commit"
```

---

## Self-Review (completed during planning)

**Spec coverage (§3, §5, §7):**
- Standalone `ct_ui` React+TS+Vite app, port 5174, own token layer → Tasks 1, 11 ✅
- `tokens.css` ported verbatim, 3 themes + density via attributes, accent retinting → Tasks 2, 3 ✅
- Fonts (Hanken Grotesk + IBM Plex Mono) → Task 2 (`globals.css` @import) ✅
- `Icon` registry (`currentColor`, stroke) → Task 4 ✅
- `ui/` primitives: Button, IconButton, Pill, Popover, Drawer, Modal, Toast → Tasks 5–10 ✅
- A11y basics: `aria-label` on icon buttons, focus trap + `role="dialog"`/`aria-modal` on Drawer/Modal, `aria-live` on toasts, `prefers-reduced-motion` gate → Tasks 8, 9, 10, 2 ✅
- Motion: named keyframes + standard easing reused → Tasks 2, 8 ✅
- Z-index ladder honored (menu 40, lib 45, alerts 50, drawer 60/61, modal 70, toasts 90) → ported CSS ✅
- Runs in Docker against `ct_api` → Task 11 ✅

**Deferred to later plans (correctly out of scope):** charts + card renderers (Plan 3); app shell, nav, rail, board grid, dnd-kit, AddCardMenu, ExpandModal, Tweaks panel, prefs persistence via `/prefs`, API client (Plan 4); alerts UI (Plan 5); chat panel (Plan 6). The temporary gallery `App` is replaced by the real shell in Plan 4.

**Placeholder scan:** none — all token CSS, icon paths, component code, CSS, and tests are written out in full.

**Type consistency:** `IconName` (Task 4) is consumed by `IconButton` (Task 5), `Drawer`/`Modal` close buttons (Tasks 8/9), and `ToastHost` (Task 10). `ToastKind` (Task 10 store) is reused by `ToastHost`'s `DOT` map. `ThemeName`/`Density` (Task 3) are consumed by the gallery (Task 11). `cx` (Task 5) is used by Button/IconButton/Pill. `useDialog` (Task 8) is shared by Drawer and Modal (Task 9).

**Test-count note:** the per-task expecteds above sum to ~31; the only non-behavioral guard is the CSS-source assertion in Task 2 (jsdom can't compute linked-stylesheet custom properties — fidelity is otherwise a visual check).

---

## Notes for Plan 3 (charts + cards) and beyond

- **Primitives available to import:** `components/ui/{Icon, Button, IconButton, Pill, Popover, Drawer, Modal, ToastHost}`, `store/toast` (`useToastStore().push`), `lib/theme` (`applyTheme`), `lib/cx`.
- **yfmt tokens** (from the backend seed): a chart formatter registry must map `usdK → \`$${v}K\``, `divK1 → \`${(v/1000).toFixed(1)}K\``, `plainK → \`${v}K\``.
- **CardShell's ⋯ menu** uses the `Popover` + `.menu-pop` class already ported here. The **AddCardMenu** uses `.lib-pop`; the **AlertsDropdown** uses `.alerts-pop`; the **ExpandModal** uses `Modal`; the **AlertDetailDrawer** uses `Drawer`.
- **API client** (Plan 4) targets `/api/v1` (proxied to `ct-api` in dev via Vite, in prod via nginx). Form cards arrive from `/assistant/message` in the `card` field with `type:"form"`.
