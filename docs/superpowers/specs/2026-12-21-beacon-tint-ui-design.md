# Beacon Tint UI: build notes for Claude Code

Dec 21, 2026 · @Daryl

## What to build

Restyle Beacon (`ct_ui`) in the Tint look, let each user pick their own colour, and add two screens: Alerts and AI rules.

- The source design is the Tint row of the canvas [Beacon design directions](https://claude.ai/code/artifact/5a6b9ea3-c59f-491c-bfca-cc1b1297fc5c). It has six screens: board, AI rules, chat, alerts, chart types, icon options.
- Only `ct_ui` changes for the look. `ct_config` is a separate app and stays as it is.
- All numbers in the design are sample data. Keep the real data paths (`GET /values`, cards, reports, alerts, the assistant).
- Write “Beacon” in everything a user reads. Leave `atlas_*` names in code alone.
- The Night Watch and Block Print rows on the canvas were not chosen. Ignore them.

## Colour rules

The user’s colour styles the app. It never carries a data meaning.

- **User’s colour** is used for: the page background (a pale wash), the active menu item, main buttons, the user’s chat bubbles, AI tags, selection rings, the heatmap ramp, stacked bar segments, map shading and the radar fill.
- **Red, amber and green** keep one meaning: status against a threshold. They never change with the user’s colour.
- **Actual values** in charts are near-black (`--data`). Budget, plan and last year are grey or dashed. This is already the rule in `tokens.css` and in the chart guide.
- **Text on the user’s colour** switches between white and near-black from the colour’s brightness. See the function under “User colour”.
- **Preset colours** offered in the picker: `#5B5BD6` (default), `#0D827E`, `#C93C95`, `#E5700F`, `#2B7FFF`. A custom colour is allowed.
- Open point: a red or amber user colour makes the heatmap and map look like warnings. Decide whether the picker blocks those hues.

## Design values

These are the exact values used in the Tint screens. `--a` is the user’s colour. In ct\_ui the same value is the --accent token.

| Item | Value |
| --- | --- |
| Font | Plus Jakarta Sans, weights 400, 500, 600, 800 |
| Body text | 14px, line height 1.45 |
| Page title | 32px, weight 800, letter spacing -0.03em |
| Card title | 18px, weight 800 |
| Big number | 40 to 60px, weight 800, letter spacing -0.03em |
| Small label | 12px, weight 600, colour `#4F5063` |
| Text | `#1B1B25` |
| Soft text | `#4F5063` |
| Page background | `color-mix(in srgb, var(--a) 10%, #fff)` |
| Card background | `#fff` |
| Soft fill (secondary buttons, chips) | `color-mix(in srgb, var(--a) 14%, #fff)` |
| Grid lines | `#ECECF2` |
| Grey series (budget, last year) | `#6B6C80` dashed, `#B9BAC6` solid |
| Bullet bands, poor to good | `#DCDCE4`, `#E9E9EF`, `#F4F4F8` |
| Red | text `#A3211B`, pale fill `#FBE4E2`, bar `#D0362D` |
| Amber | text `#7A4B00`, pale fill `#FCEFD2`, bar `#D9930A` |
| Green | text `#1A5E36`, pale fill `#DDF3E4`, bar `#2E9E5B` |
| Card corner radius | 28px. Inner tiles 20 to 24px |
| Buttons, chips, inputs | Fully rounded (999px), at least 44px high |
| Borders and shadows | None on cards. A selected item gets `box-shadow: 0 0 0 2px var(--a)` |
| Page padding | 20px. Gap between cards 16 to 20px. Card padding 20 to 24px |

All text colours above pass 4.5:1 contrast on their backgrounds. Keep that when adding new ones.

## User colour

The colour is already stored per user. `Prefs.accent` in `ct_ui/src/types/board.ts` is still saved by the API but `applyTheme` in `ct_ui/src/lib/theme.ts` clears it.

1. In `applyTheme`, stop removing `--accent`. Set `--accent` on `<html>` from `prefs.accent`. Fall back to `#5B5BD6` when it is empty or not a 6-digit hex.
2. Set `--on-accent` on `<html>` with the function below.
3. In `tokens.css`, derive the other accent tokens from `--accent` with `color-mix`, so one value drives them all: `--accent-soft: color-mix(in srgb, var(--accent) 14%, #fff)`, `--bg: color-mix(in srgb, var(--accent) 10%, #fff)`, `--accent-ring: var(--accent)`.
4. Add a “Your colour” row to `SettingsPopover.tsx`: the five preset swatches plus a custom colour input. On pick, call `onChange({ accent })`. The existing `useUpdatePrefs` saves it.
5. Apply the colour as soon as prefs load, so the page does not flash the default.

```ts
export function onAccent(hex: string): string {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex ?? '')
  if (!m) return '#fff'
  const n = parseInt(m[1], 16)
  const f = (v: number) => { v /= 255; return v <= 0.03928 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4 }
  const L = 0.2126 * f(n >> 16) + 0.7152 * f((n >> 8) & 255) + 0.0722 * f(n & 255)
  return L > 0.22 ? '#1B1B25' : '#fff'
}
```

The `theme` and `dotgrid` preferences stay unused.

## Icon

The chosen icon is “Signal, dark” (icon 8 on the icon options screen). It is a white lighthouse with signal rings on a dark shade of the user’s colour.

1. Add a component `ct_ui/src/components/ui/BeaconMark.tsx` that returns the SVG below and takes a `size` prop.
2. Use it in place of `/beacon-ai.png` (the chat button in `TopNav.tsx`) and `/wcs-globe.png` (the brand mark in `TopNav.tsx`).
3. Use it as the avatar beside the assistant’s messages in chat.
4. Replace the browser tab icon with the same shape. A tab icon cannot read the user’s colour, so use the default `#5B5BD6` there.

```tsx
<svg viewBox="0 0 64 64" width={size} height={size} role="img" aria-label="Beacon">
  <rect x="1" y="1" width="62" height="62" rx="17"
    style={{ fill: 'color-mix(in srgb, var(--accent) 55%, #0A0A12)' }} />
  <path d="M21 10a15 15 0 000 20M43 10a15 15 0 010 20M15 5a23 23 0 000 30M49 5a23 23 0 010 30"
    style={{ fill: 'none', stroke: 'color-mix(in srgb, var(--accent) 55%, #fff)', strokeWidth: 3, strokeLinecap: 'round' }} />
  <path d="M25.5 16L32 9l6.5 7zM27 16h10v8H27zM24 24h16v3H24zM27 27h10l4 27H23zM19 54h26v3.5H19z" fill="#fff" />
  <circle cx="32" cy="20" r="2.4" style={{ fill: 'color-mix(in srgb, var(--accent) 55%, #fff)' }} />
</svg>
```

The lighthouse stays white for every colour. The dark background keeps it readable even when the user picks a light colour.

## Screens

Every screen has the same left menu: a white rounded panel about 210px wide with the icon, the name “Beacon”, and four items (Boards, Chat, Alerts, AI rules). The active item is a pill filled with the user’s colour. Alerts shows its unread count.

| Screen | Layout | Exists in `ct_ui` today |
| --- | --- | --- |
| Board | Menu, then cards in the middle, then a “Today” alert feed on the right. The first card is the headline number, filled with the user’s colour. | Yes: `Board.tsx`, card components. Restyle. |
| Chat | Menu, then a list of today’s chats, then the open chat. An answer can show a small chart, a “Checked against the rows” tag, “Show the queries”, and buttons: Pin to board, Make this a rule, Send to the shift lead. | Partly: `ChatPanel.tsx` is a docked panel. Add the full-page view. Keep the dock. |
| Alerts | Menu, then filter pills (All, Needs you, Red, Amber, From the AI), then the list. Items where the AI is asking come first with Yes and No buttons. The right panel shows the selected alert: number, trend, what the AI did, and three actions. | Partly: `AlertsBoard.tsx`, `AlertDetailDrawer.tsx`. Restyle and add the “Needs you” group. |
| AI rules | Menu, then a “New rule” box (type a rule in plain words, press Draft it), then three columns: Tell me, Ask me first, Do it. Each rule is a card with When, The AI may, and limit chips. Dragging a card to another column changes how far the AI may go. | No. New screen. No rules API was found in `ct_api`. |

Each screen must work at phone width: the menu stacks on top, cards go to one column, wide tables scroll sideways inside their card.

## Charts

The chart types and their rules are unchanged from Beacon Chart Guide v0.3 and `docs/beacon-charts.md`. Only the look changes. The “chart types” screen on the canvas shows each one.

| Chart | Tint treatment |
| --- | --- |
| KPI tile | Big number, a pale red, amber or green badge for the gap, near-black sparkline, dashed grey budget line. |
| KPI value | Number in its status colour. 12px rounded bar in the same colour on a `#ECECF2` track. Near-black tick at 100%. |
| Line | Actual 3.5px near-black. Budget 2px dashed `#6B6C80`. Last year 2px `#B9BAC6`. The point in progress is a hollow circle labelled “so far”. |
| Bullet | Three grey bands, a 12px bar, a 3px near-black tick at 100%. Only the bar turns red or amber. |
| Horizontal bar | Sorted. 22px bars with a rounded right end. Dashed grey target line. A breached bar is red. |
| Heatmap | One hue: the user’s colour, from 8% to 100% mixed with white. Striped cells mean no work. |
| Stacked bar | Bottom segment near-black. Next three are the user’s colour at 75%, 48% and 26%. “Other” is `#C9CAD3`. |
| Exception table | Plain table. Status as a pale pill. Footer says how many rows are hidden and offers to show them. |
| Table with sparklines | Plain table. Sparkline 2px near-black, 96 by 24px. |
| Waterfall | Steps in the user’s colour at 48%. The step that grew is amber. Total is near-black. Value above each bar. |
| Map (new) | Drawn as a warehouse floor plan. Each section is shaded from 8% to 100% of the user’s colour. A section over its limit gets a red ring. |
| Radar (new) | Day shift as a solid near-black outline with a fill of the user’s colour at 22%. Second series dashed grey. Outer ring is 100% of plan. Two or three shapes at most. |

Every chart title states the finding, not the measure name.

## Files to change and build order

All paths are under `ct_ui/src/` unless they start with another folder.

| File | Change |
| --- | --- |
| `styles/tokens.css` | New values from “Design values”. Derive accent tokens from `--accent`. Radius 28px for cards. Keep `--data` near-black. |
| `styles/globals.css`, `index.html` | Load Plus Jakarta Sans. Set it as the body font. |
| `lib/theme.ts` | Apply `--accent` and `--on-accent` from prefs. Add `onAccent`. |
| `components/shell/SettingsPopover.tsx` | Add the “Your colour” row. |
| `components/shell/LeftRail.tsx`, `shell.css` | Rebuild as the white rounded menu with four items. Boards and groups list sits under Boards. |
| `components/shell/TopNav.tsx` | Remove the top bar. Move search, settings and the avatar into the menu or the page header. Use `BeaconMark`. |
| `components/ui/BeaconMark.tsx` | New. The icon. |
| `components/cards/*`, `cards.css`, `board.css` | Card shape, type sizes, pills. Headline card filled with the user’s colour. |
| `components/charts/*` | Stroke widths, greys and ramps from “Charts”. Heatmap ramp from `--accent`. |
| `components/chat/*`, `shell/ChatDock.tsx` | Bubble shapes, action buttons, full-page chat view. |
| `components/alerts/*`, `alerts.css` | Filter pills, “Needs you” group, detail panel. |
| `components/rules/*` | New. The AI rules screen. |
| `docs/ui-style-guide.md`, `docs/beacon-charts.md` | Update to match. |

Build in this order. Each step can ship by itself.

1. Tokens, font and user colour (`tokens.css`, `theme.ts`, `SettingsPopover.tsx`). The app changes colour before any layout moves.
2. Icon (`BeaconMark.tsx`).
3. Left menu and removal of the top bar.
4. Board, cards and charts.
5. Chat full-page view.
6. Alerts screen.
7. Map and radar cards.
8. AI rules screen. This one needs a backend design first.

Run the existing tests after each step: `cd ct_ui && npm test`. `styles/tokens.test.ts` checks token values and will need its expected values updated in step 1.

## Open questions and checks

Ask Daryl before building the parts these affect.

- [ ] AI rules: where are rules stored, what triggers them, and which actions may the AI take? The design assumes three levels (Tell me, Ask me first, Do it) and limits per rule (times per shift, hours, “never change data”).
- [ ] “The AI is asking” alerts need an approve and a decline action. No such alert type was found.
- [ ] Map: is it a warehouse floor plan (as drawn) or a geographic map?
- [ ] Radar: what does it compare? The design assumes shifts against plan.
- [x] Should the colour picker block red and amber hues? No (Dec 21, 2026): any colour is allowed, and a custom red or amber shows a note in the picker.
- [ ] Is a dark version of Tint wanted?
- [x] Where do search and the user’s avatar go once the top bar is removed? The avatar and Settings go at the bottom of the menu; search goes in the page header (Dec 21, 2026).
- [ ] Waterfall: which step “grew”? The card’s data has no earlier period to compare with, so no step is amber yet.
- [ ] “Today” feed: alerts have a time label but no date, so it is headed “Latest alerts”. Should alerts carry a real date?
- [ ] Chat page: “Checked against the rows” is not shown, because chat answers are not checked (only AI question cards are). “Send to the shift lead” needs a recipient and a way to send. The small chart in an answer needs the rows, which the chat is not sent. “Make this a rule” waits for AI rules.
- [ ] Alert actions: the old buttons (“Notify planner”, “Expedite PO”) only showed a message, so they are now listed as suggested steps. “Mute for 1 hour” needs a mute in `ct_api`. “Open the rule” and “What the AI did” wait for AI rules. The red limit line on the trend needs the limit in the alert.

Checks before calling a step done:

1. Pick each of the five preset colours, plus one very light and one very dark custom colour. All text on the user’s colour must stay readable.
2. Red, amber and green look the same under every colour.
3. Tab through each screen with the keyboard. Every button and link is reachable and shows focus.
4. Narrow the window to 390px. Nothing is cut off and the page does not scroll sideways.
5. The colour survives a reload and shows without a flash of the default.
6. `npm test` passes in `ct_ui`.
