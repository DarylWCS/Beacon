# SCconnect UI Style Guide

This document defines the design system used in SCconnect. It serves as the authoritative reference for building new applications that share the same visual language.

---

## 1. Design Philosophy

SCconnect follows a clean, enterprise-grade aesthetic. The guiding principles are:

- **Minimal, purposeful color.** The UI is predominantly neutral. Color is reserved for accent/brand identity, status indicators, and interactive states.
- **Card-based layouts.** Content is organized into bordered cards with consistent padding and border-radius, creating clear visual hierarchy.
- **Consistent spacing.** A base unit of 4px is used throughout (4, 8, 12, 16, 20, 24, 32, 64).
- **Responsive sidebar navigation.** A collapsible sidebar provides primary navigation, leaving the main content area uncluttered.
- **Theme-aware.** Every color is defined as a CSS custom property, enabling light, dark, and smart themes with no component changes.

---

## 2. Typography

**Font Family:** Inter (loaded from Google Fonts), with system fallbacks:

```css
font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
```

**Base:** 14px, line-height 1.5, with `-webkit-font-smoothing: antialiased`.

### Size Scale

| Token / Usage          | Size   | Weight | Notes                          |
|------------------------|--------|--------|--------------------------------|
| Page title             | 22px   | 700    | `PageHeader` h1                |
| Stat values            | 20px   | 700    | Dashboard stat cards           |
| Section headers        | 16px   | 600    | Modal titles, empty state h3   |
| App name "SC"          | 17px   | 400    | Sidebar logo                   |
| App name "connect"     | 15px   | 700    | Sidebar logo, italic           |
| Nav items              | 13.5px | 400/600| 600 when active                |
| Body / table cells     | 13px   | 400    | Default content text           |
| Button (md)            | 13px   | 500    |                                |
| Descriptions           | 13px   | 400    | Muted color                    |
| Badges / small text    | 12px   | 500    |                                |
| Button (sm)            | 12px   | 500    |                                |
| Labels / table headers | 11px   | 500/600| Uppercase, letter-spacing 0.04-0.05em |

### Weight Scale

- **400** - Regular: body text, inactive nav items
- **500** - Medium: buttons, badges, labels, theme toggle
- **600** - Semibold: active nav items, section headers, table headers
- **700** - Bold: page titles, stat values, "connect" in logo

### Label Convention

Form labels and table column headers use a distinct treatment:

```css
font-size: 11px;
font-weight: 500;          /* 600 for table headers */
text-transform: uppercase;
letter-spacing: 0.04em;    /* 0.05em for table headers */
color: var(--c-text-muted); /* var(--c-text-label) for table headers */
```

---

## 3. Color System (CSS Variables)

All colors are defined as `--c-*` CSS custom properties on the root element, scoped by `[data-theme]`. This means every color reference in components uses `var(--c-*)`, never raw hex values (except for status colors like success/danger which are theme-independent).

### Naming Convention

| Prefix           | Purpose                                      |
|------------------|----------------------------------------------|
| `--c-bg-*`       | Background colors (page, card, sidebar, etc.) |
| `--c-text-*`     | Text colors (primary, secondary, muted, etc.) |
| `--c-border-*`   | Border colors                                 |
| `--c-accent-*`   | Brand/accent colors                           |
| `--c-scrollbar`  | Scrollbar thumb color                         |
| `--c-avatar-gradient` | User avatar gradient                     |

### Light Theme (default)

```css
:root, [data-theme="light"] {
  --c-bg:           #f9fafb;   /* Page background - gray-50 */
  --c-bg-card:      #fff;      /* Card/panel background */
  --c-bg-sidebar:   #fff;      /* Sidebar background */
  --c-bg-header:    #fff;      /* Header background */
  --c-bg-hover:     #f9fafb;   /* Hover state background */
  --c-bg-active:    #eef2ff;   /* Active nav item background - indigo-50 */
  --c-bg-input:     #fff;      /* Input field background */
  --c-bg-subtle:    #f3f4f6;   /* Subtle background - gray-100 */
  --c-border:       #e5e7eb;   /* Default border - gray-200 */
  --c-border-light: #f3f4f6;   /* Light border (between table rows) - gray-100 */
  --c-text:         #111827;   /* Primary text - gray-900 */
  --c-text-secondary: #4b5563; /* Secondary text - gray-600 */
  --c-text-muted:   #6b7280;   /* Muted text - gray-500 */
  --c-text-label:   #9ca3af;   /* Labels, placeholders - gray-400 */
  --c-text-active:  #6366f1;   /* Active nav text - indigo-500 */
  --c-accent:       #6366f1;   /* Primary accent - indigo-500 */
  --c-accent-light: #eef2ff;   /* Accent background - indigo-50 */
  --c-accent-hover: #4f46e5;   /* Accent hover - indigo-600 */
  --c-scrollbar:    #d1d5db;   /* Scrollbar - gray-300 */
  --c-avatar-gradient: linear-gradient(135deg, #6366f1, #a78bfa);
}
```

### Dark Theme

```css
[data-theme="dark"] {
  --c-bg:           #0f172a;   /* Page background - slate-900 */
  --c-bg-card:      #1e293b;   /* Card background - slate-800 */
  --c-bg-sidebar:   #0f172a;   /* Sidebar background - slate-900 */
  --c-bg-header:    #1e293b;   /* Header background - slate-800 */
  --c-bg-hover:     #334155;   /* Hover - slate-700 */
  --c-bg-active:    #312e81;   /* Active nav - indigo-900 */
  --c-bg-input:     #1e293b;   /* Input background - slate-800 */
  --c-bg-subtle:    #334155;   /* Subtle background - slate-700 */
  --c-border:       #334155;   /* Default border - slate-700 */
  --c-border-light: #1e293b;   /* Light border - slate-800 */
  --c-text:         #f1f5f9;   /* Primary text - slate-100 */
  --c-text-secondary: #94a3b8; /* Secondary text - slate-400 */
  --c-text-muted:   #64748b;   /* Muted text - slate-500 */
  --c-text-label:   #64748b;   /* Labels - slate-500 */
  --c-text-active:  #818cf8;   /* Active nav - indigo-400 */
  --c-accent:       #818cf8;   /* Primary accent - indigo-400 */
  --c-accent-light: #312e81;   /* Accent background - indigo-900 */
  --c-accent-hover: #6366f1;   /* Accent hover - indigo-500 */
  --c-scrollbar:    #475569;   /* Scrollbar - slate-600 */
  --c-avatar-gradient: linear-gradient(135deg, #818cf8, #c4b5fd);
}
```

### Smart Theme

The smart theme uses a teal/green accent instead of indigo, giving a distinct identity while sharing the same structural tokens.

```css
[data-theme="smart"] {
  --c-bg:           #f8fafc;   /* Page background - slate-50 */
  --c-bg-card:      #fff;      /* Card background */
  --c-bg-sidebar:   #f1f5f9;   /* Sidebar background - slate-100 */
  --c-bg-header:    #fff;      /* Header background */
  --c-bg-hover:     #f1f5f9;   /* Hover - slate-100 */
  --c-bg-active:    #ccfbf1;   /* Active nav - teal-100 */
  --c-bg-input:     #fff;      /* Input background */
  --c-bg-subtle:    #f1f5f9;   /* Subtle background - slate-100 */
  --c-border:       #e2e8f0;   /* Default border - slate-200 */
  --c-border-light: #f1f5f9;   /* Light border - slate-100 */
  --c-text:         #1e293b;   /* Primary text - slate-800 */
  --c-text-secondary: #475569; /* Secondary text - slate-600 */
  --c-text-muted:   #64748b;   /* Muted text - slate-500 */
  --c-text-label:   #94a3b8;   /* Labels - slate-400 */
  --c-text-active:  #0d9488;   /* Active nav - teal-600 */
  --c-accent:       #0d9488;   /* Primary accent - teal-600 */
  --c-accent-light: #ccfbf1;   /* Accent background - teal-100 */
  --c-accent-hover: #0f766e;   /* Accent hover - teal-700 */
  --c-scrollbar:    #cbd5e1;   /* Scrollbar - slate-300 */
  --c-avatar-gradient: linear-gradient(135deg, #0d9488, #2dd4bf);
}
```

### Theme-Independent Status Colors

These are used directly (not via CSS variables) for status badges and error states:

| Color     | Hex       | Usage                     |
|-----------|-----------|---------------------------|
| Success   | `#059669` | Success badge text        |
| Success   | `#10b981` | Success dot, toast icon   |
| Success bg| `#ecfdf5` | Success badge background  |
| Danger    | `#dc2626` | Danger badge text         |
| Danger    | `#ef4444` | Danger dot, error borders, danger buttons |
| Danger bg | `#fef2f2` | Danger badge background   |
| Warning   | `#ca8a04` | Warning badge text        |
| Warning   | `#eab308` | Warning dot               |
| Warning bg| `#fefce8` | Warning badge background  |
| Info      | `#4f46e5` | Info badge text           |
| Info      | `#6366f1` | Info dot                  |
| Info bg   | `#eef2ff` | Info badge background     |
| Purple    | `#7c3aed` | Purple badge text         |
| Purple    | `#8b5cf6` | Purple dot                |
| Purple bg | `#f5f3ff` | Purple badge background   |

---

## 4. Layout

### AppShell Structure

```
+----------------------------------------------------------+
| Sidebar (240px / 64px)  |  Header (56px height)          |
|                          |-------------------------------|
|  Logo + App Name         |                               |
|  ─────────────────       |  Main Content                 |
|  Nav Items               |  (padding: 24px, scrollable)  |
|                          |                               |
|  ─────────────────       |                               |
|  Collapse Button         |                               |
+----------------------------------------------------------+
```

The top-level container is `flex h-screen overflow-hidden`.

### Sidebar

- **Expanded width:** 240px
- **Collapsed width:** 64px
- **Transition:** `width 0.25s cubic-bezier(.4,0,.2,1)`
- **Background:** `var(--c-bg-sidebar)`
- **Border right:** `1px solid var(--c-border)`
- **Logo area:** 56px height, 12px horizontal padding
- **Nav area:** 8px padding, 2px gap between items
- **Collapse button:** Bottom of sidebar, full-width, uses ChevronLeft icon that rotates 180deg when collapsed

### Header

- **Height:** 56px
- **Background:** `var(--c-bg-header)`
- **Border bottom:** `1px solid var(--c-border)`
- **Padding:** `0 24px`
- **Content:** Right-aligned actions (theme toggle, notifications bell, user avatar)
- **Theme toggle:** Bordered button with icon + label, cycles light/dark/smart
- **User avatar:** 32px circle with gradient background

### Main Content

- **Padding:** 24px
- **Overflow:** `overflow-y-auto` (scrollable)
- **Fills remaining space:** `flex-1`

### Cards

- **Border radius:** 12px
- **Border:** `1px solid var(--c-border)`
- **Background:** `var(--c-bg-card)`
- **Padding:** 20-24px (varies by context)
- **Empty state variant:** `2px dashed var(--c-border)` instead of solid

---

## 5. Components

All reusable components live in `src/components/common/`. They use inline styles with CSS variable references for theme compatibility.

### Button

**File:** `src/components/common/Button.tsx`

```tsx
interface ButtonProps {
  variant?: 'primary' | 'secondary' | 'danger' | 'ghost';
  size?: 'sm' | 'md' | 'lg';
  loading?: boolean;
}
```

| Variant   | Background            | Color                       | Border                         |
|-----------|-----------------------|-----------------------------|--------------------------------|
| primary   | `var(--c-accent)`     | `#fff`                      | none                           |
| secondary | `var(--c-bg-card)`    | `var(--c-text-secondary)`   | `1px solid var(--c-border)`    |
| danger    | `#ef4444`             | `#fff`                      | none                           |
| ghost     | transparent           | `var(--c-text-secondary)`   | none                           |

| Size | Padding      | Font Size |
|------|-------------|-----------|
| sm   | 5px 10px    | 12px      |
| md   | 7px 14px    | 13px      |
| lg   | 9px 18px    | 14px      |

- Border radius: 8px
- Font weight: 500
- Disabled/loading state: opacity 0.6
- Loading state shows a spinning `Loader2` icon
- Transition: `all 0.15s`

### Input

**File:** `src/components/common/Input.tsx`

```tsx
interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: string;
  error?: string;
}
```

- Padding: `8px 12px` (extra right padding for password fields: `8px 36px 8px 12px`)
- Border: `1.5px solid var(--c-border)` (or `#ef4444` on error)
- Border radius: 8px
- Font size: 13px
- Focus: border color changes to `var(--c-accent)`
- Password type: renders an eye/eye-off toggle button
- Error: red border + error message below (12px, `#ef4444`)
- Label: uses the standard label convention (11px, uppercase, 500 weight)

### TextArea

**File:** `src/components/common/TextArea.tsx`

Same styling as Input but with `resize: vertical` and default `rows={3}`.

### Select

**File:** `src/components/common/Select.tsx`

```tsx
interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label?: string;
  error?: string;
  options: { value: string; label: string }[];
  placeholder?: string;
}
```

Same border/focus/error treatment as Input. Renders native `<select>` with optional placeholder as first option.

### Badge

**File:** `src/components/common/Badge.tsx`

```tsx
interface BadgeProps {
  variant?: 'default' | 'success' | 'danger' | 'warning' | 'info' | 'purple';
  children: ReactNode;
}
```

- Shape: pill (`border-radius: 9999px`)
- Padding: `3px 10px`
- Font: 12px, weight 500
- Includes a 6px colored dot before the text
- Each variant has a background, text color, and dot color (see Status Colors table above)
- Default variant uses theme-aware colors (`var(--c-bg-subtle)`, `var(--c-text-secondary)`)

### DataTable

**File:** `src/components/common/DataTable.tsx`

```tsx
interface Column<T> {
  key: string;
  header: string;
  render: (item: T) => React.ReactNode;
  className?: string;
}

interface DataTableProps<T> {
  columns: Column<T>[];
  data: T[];
  onRowClick?: (item: T) => void;
  loading?: boolean;
  emptyTitle?: string;
  emptyDescription?: string;
  emptyAction?: React.ReactNode;
  keyExtractor: (item: T) => string;
}
```

- Wrapped in a card container (12px radius, 1px border)
- Header row: 11px uppercase text, 600 weight, `var(--c-text-label)`, bottom border
- Body rows: 13px text, `var(--c-text)`, separated by `var(--c-border-light)`
- Clickable rows: pointer cursor, hover background `var(--c-bg-hover)`
- Loading state: shows centered `LoadingSpinner` (lg)
- Empty state: shows `EmptyState` component

### Modal

**File:** `src/components/common/Modal.tsx`

```tsx
interface ModalProps {
  open: boolean;
  onClose: () => void;
  title: string;
  children: ReactNode;
}
```

- Rendered via `createPortal` to `document.body`
- Overlay: `rgba(0,0,0,0.5)`, fade-in animation (0.12s)
- Dialog: max-width 512px, 12px border-radius, card background
- Title bar: 16px/600 weight, `16px 24px` padding, bottom border
- Close button: X icon in top-right corner
- Content area: `16px 24px` padding
- Closes on Escape key or overlay click
- Locks body scroll when open

### ConfirmDialog

**File:** `src/components/common/ConfirmDialog.tsx`

Built on top of Modal. Shows a message and two buttons (Cancel + Confirm).

```tsx
interface ConfirmDialogProps {
  open: boolean;
  onClose: () => void;
  onConfirm: () => void;
  title: string;
  message: string;
  confirmLabel?: string;  // default: "Confirm"
  cancelLabel?: string;   // default: "Cancel"
  variant?: 'danger' | 'primary';  // default: "danger"
  loading?: boolean;
}
```

### PageHeader

**File:** `src/components/common/PageHeader.tsx`

```tsx
interface PageHeaderProps {
  title: string;
  description?: string;
  actions?: ReactNode;
}
```

- Title: 22px, weight 700
- Description: 13px, `var(--c-text-muted)`, 4px top margin
- Actions: right-aligned, 8px gap between action elements
- Bottom margin: 20px

### Toast / ToastContainer

**File:** `src/components/common/Toast.tsx`

- Fixed position: bottom-right (24px from edges)
- Width: 380px
- Each toast: card background, 10px border-radius, `10px 20px` padding
- Font: 13px, weight 500
- Shadow: `0 8px 24px rgba(0,0,0,0.25)`
- Animation: slideUp (0.25s)
- Success variant: green circle with checkmark icon
- Dismiss: X button on right side
- Auto-dismiss managed by the notification store

### LoadingSpinner

**File:** `src/components/common/LoadingSpinner.tsx`

Uses `Loader2` from Lucide with `animate-spin`. Three sizes:

| Size | Dimensions |
|------|-----------|
| sm   | 16x16     |
| md   | 24x24     |
| lg   | 40x40     |

Color: `#6366f1` (indigo-500, hardcoded).

### EmptyState

**File:** `src/components/common/EmptyState.tsx`

```tsx
interface EmptyStateProps {
  icon?: ReactNode;
  title: string;
  description: string;
  action?: ReactNode;
}
```

- Container: dashed border (`2px dashed var(--c-border)`), card background, 12px radius
- Padding: `64px 24px`
- Default icon: `Inbox` from Lucide (48x48), `var(--c-text-label)` color
- Title: 16px, weight 600
- Description: 13px, muted, max-width 320px
- Action slot: rendered below description with 24px top margin

---

## 6. Form Patterns

### Validation Stack

Forms use **react-hook-form** for state management and **Zod** for schema validation. Schemas are defined separately and passed to `useForm` via `zodResolver`.

### Layout

- Forms are wrapped in **card containers** (card background, 12px radius, 1px border, 20-24px padding).
- **Section headers** (16px, weight 600) separate logical groups within a form.
- **Grid layouts** use CSS grid with 2 columns for parameter fields (e.g., connection params), with `gap: 12px`.
- **Full-width fields** (like textareas or JSON editors) span the full width.

### Sticky Submit

For long forms, the submit button area is made sticky at the bottom:

```css
position: sticky;
bottom: 0;
background: var(--c-bg-card);
padding-top: 16px;
border-top: 1px solid var(--c-border);
```

### Config JSON

Config textareas support multiline JSON input. They use the `TextArea` component with increased rows and a monospace hint in the placeholder.

### Error Display

- Field-level errors appear directly below the input (12px, `#ef4444`)
- The input border turns red (`1.5px solid #ef4444`) on error
- Focus on an errored field keeps the red border

---

## 7. Navigation Patterns

### Sidebar Navigation

Navigation items are defined as a static array of `{ name, to, icon }` objects. Each item renders as a `NavLink` from React Router.

**Navigation items:** Dashboard, Status, Connections, Sources, Mappings, Lookup Tables, Targets, Integrations, Groups.

**Icons:** All from `lucide-react` -- LayoutDashboard, Activity, Cable, Database, GitBranch, BookOpen, Target, Play, Layers.

### States

| State    | Background            | Text Color              | Font Weight |
|----------|-----------------------|-------------------------|-------------|
| Default  | transparent           | `var(--c-text-secondary)` | 400         |
| Hover    | `var(--c-bg-hover)`   | `var(--c-text-secondary)` | 400         |
| Active   | `var(--c-bg-active)`  | `var(--c-text-active)`    | 600         |

- Item padding: `8px 12px`
- Item border-radius: 8px
- Icon size: 18x18
- Gap between icon and label: 10px
- Transition: `all 0.15s`

### Collapsible Sidebar

- Toggle button at the bottom of sidebar
- Uses `ChevronLeft` icon
- Icon rotates 180deg when collapsed
- When collapsed, only icons are visible (text hidden via overflow)
- Transition is smooth via CSS width transition

---

## 8. Data Display Patterns

### List Pages (DataTable)

Every entity list page follows the same pattern:
1. `PageHeader` with title, description, and "Create" button
2. `DataTable` with columns, row click handler (navigates to detail/edit page)
3. Loading state shows spinner, empty state shows `EmptyState` with create action

### Dashboard Stat Cards

Stat cards display key metrics in a grid layout:
- Card background with border
- Large value (20px, weight 700)
- Label below (12px, muted, uppercase)

### Detail / Edit Pages

Detail pages use a tabbed layout:
- Tab bar with horizontal tabs
- Active tab: accent color bottom border
- Content area below tabs with card-wrapped sections

### Status Badges

Used throughout for displaying entity states (running, stopped, error, etc.). See the Badge component variants.

### Pipeline Visualization

Integration detail pages include a visual pipeline representation showing the flow from source through mappings to target.

---

## 9. Theme Support

### Three Themes

1. **Light** -- White backgrounds, gray borders, indigo accent. Default theme.
2. **Dark** -- Slate backgrounds, muted borders, lighter indigo accent (indigo-400).
3. **Smart** -- Light slate backgrounds, teal/green accent. Distinct feel while maintaining structure.

### Implementation

Themes are managed via a **Zustand store** (`src/store/theme.ts`) with localStorage persistence:

- `theme` state: `'light' | 'dark' | 'smart'`
- `setTheme(theme)`: sets theme directly
- `cycleTheme()`: cycles light -> dark -> smart -> light

Theme is applied by setting `data-theme` attribute on `document.documentElement`. CSS custom properties respond to the `[data-theme]` selector.

### Theme Toggle

Located in the Header. Displays the current theme name and an icon:
- Light mode: shows Moon icon (clicking goes to dark)
- Dark mode: shows Sun icon (clicking goes to smart)
- Smart mode: shows Palette icon (clicking goes to light)

---

## 10. Tech Stack

| Technology        | Version  | Purpose                                     |
|-------------------|----------|---------------------------------------------|
| React             | 19       | UI framework                                |
| TypeScript        | --       | Type safety                                 |
| Vite              | --       | Build tool and dev server                   |
| Tailwind CSS      | v4       | Utility classes (used alongside inline styles) |
| TanStack Query    | --       | Server state management (data fetching/caching) |
| Zustand           | --       | Client state management (theme, notifications) |
| react-hook-form   | --       | Form state management                      |
| Zod               | --       | Schema validation                           |
| Lucide React      | --       | Icon library                                |
| SheetJS (xlsx)    | --       | Excel import/export for mappings            |
| React Router      | --       | Client-side routing                         |
| clsx              | --       | Conditional class name composition          |

### Styling Approach

SCconnect uses a hybrid styling approach:
- **Tailwind CSS v4** utility classes for layout (flex, grid, positioning, spacing shortcuts)
- **Inline styles** with CSS variables for themed properties (colors, borders, backgrounds)
- **No CSS modules or styled-components** -- all styling is co-located with components

This approach ensures theme compatibility (inline styles can reference CSS variables) while keeping layout utilities concise via Tailwind.
