# Beacon Daily briefing UI design

Dec 31, 2026 · @Daryl

## What to build

Restyle Beacon (`ct_ui`) in the Daily briefing look and add one new page, Briefing, as the home page. These are build notes for Claude Code.

- The source design is the canvas [Beacon UI: four blue directions](https://claude.ai/artifact/BEjQcoUjRAsyDzrNxGeaAa). Use artboard “4 · Daily briefing” and the four artboards under “Daily briefing: the other screens” (Boards, Chat, Alerts, AI rules).
- Options 1, 2 and 3 on the canvas were not chosen. Ignore them.
- The design system is [Beacon Briefing](https://claude.ai/artifact/WNxQ7f2uX54UPC8y2Vyt4d). Its tokens are the same values as the tables below.
- Only `ct_ui` changes for the look. `ct_config` is a separate app and stays as it is.
- All numbers in the design are sample data from `ct_api/app/atlas/seed.py`. Keep the real data paths (`GET /values`, cards, reports, alerts, the assistant).
- Write “Beacon” in everything a user reads. Leave `atlas_*` names in code alone.
- This replaces the Tint look from `docs/superpowers/specs/2026-12-21-beacon-tint-ui-design.md`. The Tint work in the working tree is the starting point, not something to revert.

The idea of the design: every page leads with what the user should do. Findings are written as sentences with the key figures in bold. Each finding has its next-step buttons directly under it.

## What changes from the Tint look

| Item | Tint (now) | Daily briefing |
| --- | --- | --- |
| Home page | The last open board | A new Briefing page |
| Page background | Pale wash of the user’s colour | White. The wash is used only for side panels and highlighted rows |
| Menu | 210px white rail with icons and a board list | 104px rail filled with the user’s colour, text labels only |
| Board list | In the rail, with groups | A row of board names at the top of the Boards page |
| Cards | White, no border, 28px corners | White, 1px border `#CFD6E6`, 20px corners |
| Fonts | Plus Jakarta Sans | Space Grotesk for headings, numbers and statements. Inter for everything else |
| Default user colour | `#5B5BD6` | `#1D4ED8` |
| Headings | Page name | A small coloured label line, then a large heading |
| Alerts and AI answers | Title plus summary | One sentence with bold figures, then buttons |
| Chat dock on boards | Docked panel | Removed. “Ask about this board” opens the Chat page |

These stay the same: the user picks their own colour, red, amber and green mean status only, buttons are fully rounded and at least 44px high, all card types and chart types, board variables, and every API.

## Design values

Change `ct_ui/src/styles/tokens.css` to these values. `--accent` is the user’s colour, set on `<html>` by `lib/theme.ts` as it is today.

### Colour

| Token | Value | Used for |
| --- | --- | --- |
| `--accent` | `#1D4ED8` default | Menu rail, main buttons, label lines, step numbers, links |
| `--on-accent` | From `onAccent()` in `lib/theme.ts` | Text on the user’s colour |
| `--bg` | `#FFFFFF` | Page background |
| `--wash` (new) | `color-mix(in srgb, var(--accent) 7%, #fff)` | Side panels, selected row, AI answer cards, suggested rules |
| `--text` | `#0C1A3D` | Text, dark buttons, the 2px rule under a page heading |
| `--text-body` (new) | `#2A3757` | Long body text |
| `--text-soft` and `--text-faint` | `#4A5676` | Meta lines, labels, units |
| `--border` | `#CFD6E6` | Card borders, rules between list rows |
| `--border-soft` (new) | `#E4E9F3` | Table row lines, chart grid lines, the neutral pill fill |
| `--border-strong` | `#B9C3DA` | Input, select and filter-chip borders |
| `--plan` | `#6B7691` | Target, plan and last-year lines (dashed) |
| `--pos`, `--neg`, `--warn` and their `-soft` and `-bar` tokens | Keep the current values in `tokens.css` | Status only |

The canvas uses slightly different reds, ambers and greens. Use the current `tokens.css` status values. They are already contrast-checked.

### Type

Load Space Grotesk (500, 600, 700) and Inter (400, 500, 600). Set `--font-display: "Space Grotesk", system-ui, sans-serif` and `--font-ui: Inter, system-ui, sans-serif`.

| Style | Font | Size and weight | Used for |
| --- | --- | --- | --- |
| Label line | Inter | 13px, 600, uppercase, letter spacing 0.08em | Line above a page heading, side panel headings |
| Page heading | Space Grotesk | 40px, 600, line height 1.1, letter spacing -0.02em. 46px on Briefing, 32px on Chat | One per page |
| Statement | Space Grotesk | 21 to 23px, 500, line height 1.35. Figures in 700 | Briefing items, AI answers, rules |
| Panel heading | Space Grotesk | 26px, 600 | Alert detail, New rule |
| Card title | Space Grotesk | 18px, 600 | Cards, alert rows |
| KPI number | Space Grotesk | 36px, 600 | KPI cards |
| Big number | Space Grotesk | 60px, 700 | Lead figure in an alert |
| Side figure | Space Grotesk | 22 to 24px, 600 | “On track” list, alert stats |
| Body | Inter | 15px, line height 1.6 | Summaries |
| Control text | Inter | 14px, 600 | Buttons, chips, menu |
| Meta | Inter | 13px | Times, sources, units |

### Shape and spacing

| Item | Value |
| --- | --- |
| Buttons, chips, inputs, composer | Fully rounded (999px). Buttons 44px high, the main button in a side panel 48px, the composer 52px |
| Cards | 20px corners, 1px `--border`, no shadow, padding 18 to 22px |
| Inner tiles and chat list items | 14 to 16px corners |
| Menu items | 48px high, 12px corners |
| Menu rail | 104px wide, padding 20px 10px |
| Page padding | 40px top, 56px right, 48px bottom, 64px left |
| Side panel | 380 to 520px wide, padding 40px 36px, filled with `--wash` |
| Gaps | 8px between buttons, 16px between cards, 24px between page blocks |
| Rules | 2px `--text` under the page heading block. 1px `--border` between rows |

Set `--radius` and `--radius-lg` to 20px, `--radius-tile` to 14px, `--card-border-w` to 1px, `--rail-w` to 104px.

## Menu and page frame

Files: `components/shell/AppShell.tsx`, `LeftRail.tsx`, `shell.css`, `ChatDock.tsx`, `lib/constants.ts`, `App.tsx`.

1. Make the rail 104px wide and fill it with `--accent`. Text and the icon use `--on-accent`.
2. Put the Beacon mark at the top, 40px, with no background square. Draw the lighthouse and rings in `--on-accent`, rings at 60% opacity. Add a `bare` option to `BeaconMark.tsx` for this.
3. Show five items in this order: Briefing, Boards, Chat, Alerts, AI rules. Text only, centred, 13px. No icons.
4. Style the active item as a `--on-accent` fill with `--accent` text, weight 600. Other items have no fill, weight 500.
5. Show the unread count in the label: “Alerts · 3”. Keep the `aria-label` “Alerts, 3 unread”.
6. Put the user’s initials at the bottom in a 40px circle. Clicking it opens the existing `SettingsPopover` (colour and density).
7. Remove the board list, groups, flyout and the “New board”, “New group”, “Chart examples” and “Question examples” buttons from the rail. They move to the Boards page.
8. Add `BRIEFING_PAGE_ID = '__briefing__'` and `RULES_PAGE_ID = '__rules__'` to `lib/constants.ts`. In `App.tsx`, start with `page` set to `BRIEFING_PAGE_ID` unless the link names a board.
9. Stop rendering `ChatDock` on boards. Keep `ChatPanel`, which the Chat page uses.

Every page uses the same heading block: a label line in `--accent`, then the page heading, with the page’s buttons on the right. Make this one component, `PageHead`, and use it on all five pages.

## Briefing page (new)

New files: `components/briefing/BriefingPage.tsx`, `briefing.css`, `BriefingPage.test.tsx`. Artboard: “4 · Daily briefing”.

The page needs no new API. It reads what the app already loads.

### Main column

1. Label line: the date and “Morning briefing”, “Afternoon briefing” or “Evening briefing” from the browser’s clock.
2. Heading, 46px, at most 760px wide: “Good morning. Three decisions are waiting.” Write the count as a word up to ten. With one item write “One decision is waiting.” With none write “Nothing needs a decision.”
3. The list: alerts from `useAlerts()` with `sev` of `high` or `med`, in the order the API returns them, at most five. If there are more, add a link “See all alerts” that opens the Alerts page.
4. Each list item has:
   - A step number in `--accent`, Space Grotesk 40px, weight 700, in a 44px column.
   - A statement: the alert `title`, in the Statement style.
   - A meta line: the alert `meta`, then `detail.summary`.
   - Buttons from `detail.actions`, leaving out “Acknowledge” and “Dismiss” as `AlertDetail.tsx` does today. The first is the main button (filled `--accent`). The rest are outline buttons (1.5px `--text` border).
5. Put a 2px `--text` rule above the first item and a 1px `--border` rule between items and after the last. Item padding is 24px top and bottom.
6. Under the list, a follow-up box: a 52px rounded input with a dark “Ask Beacon” button. Sending calls `assistant.send(text, true)` and opens the Chat page, the same as `askAbout` in `App.tsx`.
7. Opening an item (click on the statement) opens the Alerts page with that alert selected and marks it read.

### Side panel

Filled with `--wash`, 300 to 380px wide.

1. **On track**: the KPI cards on the board the user last opened whose `rag` is green or not set. One row each: title, the change, the value in the Side figure style. At most four rows.
2. **Watch**: the KPI cards on that board whose `rag` is red or amber. Same row, with the card’s sparkline under it, drawn in `--data`.
3. **Done by AI rules**: a white card listing what rules did today, with a “Review rules” button that opens the AI rules page. Hide this card until the rules API exists.

Read KPI values with the same hooks `KpiCardLive.tsx` uses, so the figures match the board.

### Empty and error states

- Alerts still loading: show the heading block with “Loading…” in place of the list.
- Alerts failed to load: “Alerts are unavailable. Try again in a moment.”
- No KPI cards on the board: hide the On track and Watch blocks.

## Boards page

Files: `components/board/Board.tsx`, `BoardVariablesBar.tsx`, `board.css`, `components/cards/*.tsx`, `cards.css`. Artboard: “Daily briefing · Boards”.

1. Heading block: label line “Boards · 6 cards · 1 off target” (the card count and the count of cards whose `rag` is red or amber), then the board name as the page heading. Buttons on the right: “Ask about this board” (outline) and “Add card” (filled).
2. Under the heading, one bar with a 2px `--text` rule above and a 1px `--border` rule below:
   - Left: the board names as chips. The open board is a dark chip (`--text` fill, white text). The others are plain text chips. Then “New board” in `--accent`.
   - Right: the board variables as bordered chips, “Date **Today**”, “Facility **All**”. This is the existing `BoardVariablesBar`, moved into this bar.
   - With more than six boards, show the first five and a “More” chip that opens a menu with the rest, grouped by board group. Put rename, move, delete, “New group”, “Chart examples” and “Question examples” in that menu and in a “⋯” menu on the open board’s chip.
3. “Ask about this board” opens the Chat page with a new chat on this board and focuses the composer.
4. Cards: 20px corners, 1px `--border`, white, no shadow. Keep the 4-column grid, spans, drag to reorder and the card menu.
5. KPI card: title 14px `--text-soft`, number in the KPI number style, then one line with the change in the status colour and the footer in `--text-soft`. A card whose `rag` is amber or red gets its `-soft` status colour as background and its number in the status text colour.
6. AI question card (`InsightCard.tsx`): fill with `--wash`, no border. Label line “AI question · checked 2 min ago” in `--accent`. The question in 14px `--text-soft`. The `headline` in the Statement style. Buttons at the bottom: “Show evidence” (opens `InsightEvidenceDrawer`) and “Open in chat”. The design also shows an action button (“Assign cycle count”). The answer has no actions field yet, so leave it out. See the open questions.
7. Table card: header row 13px `--text-soft`, rows separated by 1px `--border-soft`, status as pills. A table may have an action column whose cells are 44px rounded buttons.
8. Chart cards: card title in the Card title style with the subtitle beside it in 13px `--text-soft`. Chart colours do not change. See the open question on chart colour.

## Chat page

Files: `components/chat/ChatPage.tsx`, `ChatPanel.tsx`, `StepList.tsx`, `SqlDisclosure.tsx`, `Markdown.tsx`, the chat rules in `shell.css`. Artboard: “Daily briefing · Chat”.

1. Chat list on the left: 280 to 320px wide, filled with `--wash`. Label line “Chat”, then a full-width 48px “New chat” button in `--accent`. Keep the “Today” and “Earlier” groups. The open chat is a white tile with 14px corners. Each item shows the title (14px, 600 when open) and a meta line (time · board).
2. Conversation heading: the chat title at 32px, then chips for the board and each set variable (“Board **Daily operations**”, “Date **Today**”). A 2px `--text` rule under the block.
3. Limit the conversation and the composer to 800px wide.
4. User message: right-aligned, `--text` fill, white text, 15px, corners 20px with 4px on the bottom right.
5. Beacon answer, top to bottom:
   - A meta line: “Beacon · ran 2 measures and 1 query · 3.1 s”. This is the collapsed `StepList`. Clicking it opens the steps.
   - The first paragraph of the answer in the Statement style, 22px. Bold text in it is weight 700.
   - The rest of the answer in the Body style, colour `--text-body`.
   - Any chart or table the answer made, in a bordered card with 20px corners.
   - A button row: “Add as card” (outline), “Make this a rule” (outline, hidden until the rules API exists), “Show the SQL” (text button in `--accent`, opens `SqlDisclosure`).
6. Composer: a 52px rounded input with a 1.5px `--text` border and a dark “Send” button. Keep the existing id `chat-composer` and the Stop behaviour.
7. Do not change `useAssistant`, the streaming code or the session list API.

## Alerts page

Files: `components/alerts/AlertsBoard.tsx`, `AlertDetail.tsx`, `AlertFeed.tsx`, `alerts.css`, `severity.ts`. Artboard: “Daily briefing · Alerts”.

1. Heading block: label line “Alerts · 5 alerts · 3 unread”. Heading: “Three alerts need a decision.” The count is the unread alerts with `sev` of `high` or `med`. With none: “No alerts need a decision.”
2. Filter chips All, High, Medium, Low. The chosen one is a dark chip. The others have a 1px `--border-strong` border. “Mark all read” is a text button in `--accent` on the right.
3. The list: one row per alert with a 2px `--text` rule above the first and 1px `--border` rules between. Row padding 18px 16px. Each row has a severity pill in a 76px column, the title in the Card title style (600 when unread, 500 when read), a meta line (`time` · `meta`), and “New” in `--accent` when unread.
4. The selected row is filled with `--wash`.
5. Severity pills: High uses `--neg` on `--neg-soft`. Medium uses `--warn` on `--warn-soft`. Low uses `--text-body` on `--border-soft`.
6. Detail panel on the right, 400 to 520px wide, filled with `--wash`. Top to bottom:
   - The pill and the meta line.
   - The title in the Panel heading style.
   - The lead figure: `stats[0]` value in the Big number style, in the severity’s text colour, with its label beside it. Keep today’s rule: show it only when the alert has a trend.
   - `detail.summary` in the Body style.
   - The trend in a white card with 20px corners, with `seriesLabel` under it.
   - The other stats in three columns: label 13px `--text-soft`, value in the Side figure style.
   - A 1px rule, then the label line “Choose a next step” and one full-width 48px button per entry in `detail.actions`, text left-aligned. The first is filled `--accent`. The rest are outline buttons.
   - “Ask Beacon about this” as a text button in `--accent`. It keeps today’s behaviour (`alertQuestion`).
7. Keep today’s behaviour: picking a row marks it read, the first row is shown when none is picked, and below 1100px the detail opens in a `Drawer`.
8. Remove `AlertFeed` from the board page. The Briefing page replaces it.

## AI rules page (new, screen only)

New files: `components/rules/RulesPage.tsx`, `rules.css`, `RulesPage.test.tsx`, `types/rule.ts`. Artboard: “Daily briefing · AI rules”.

There is no rules API or table yet. Build the screen against the type below with a small sample list in the component. Mark the page “Preview” in the label line. Do not add API routes or tables in this work.

```ts
export interface Rule {
  id: string
  /** The rule as a sentence. **bold** marks the measure and the value. */
  sentence: string
  mode: 'ask_first' | 'auto'
  enabled: boolean
  /** "last ran 8m ago for SKU-9402" */
  last_run_note?: string | null
  /** A rule Beacon proposes. Shown in the wash with "Turn on" and "Dismiss". */
  suggested?: boolean
  suggested_reason?: string | null
}
```

1. Heading block: label line “AI rules · 3 on · 1 suggested”. Heading: “What Beacon may do without asking.” Button: “New rule” (filled).
2. The list: one row per rule, a 2px `--text` rule above the first and 1px `--border` rules between. Row padding 22px top and bottom.
3. Each row has the `sentence` in the Statement style (21px), a meta line (“Runs on its own” or “Asks first”, then `last_run_note`), an On or Off chip, and an “Edit” outline button.
4. The On chip uses `--pos` on `--pos-soft`. The Off chip uses `--text-body` on `--border-soft`. It is a `button` with `aria-pressed`.
5. A suggested rule is filled with `--wash`, has the label line “Beacon suggests”, shows `suggested_reason` as its meta line, and has “Turn on” (filled) and “Dismiss” (outline).
6. Side panel “New rule”, 380 to 480px wide, filled with `--wash`:
   - A text area labelled “Say it in your own words”, 1.5px `--text` border, 16px corners.
   - The label line “Beacon read it as”, then a white card with the fields When (a metric), Is (Under, Over, Equals), Value, For (a breakdown value or “Any”) and Then (the action).
   - Two buttons side by side: “Ask me first” and “Run on its own”. One is chosen (dark fill). “Ask me first” is the default.
   - A line saying how often the rule would have fired on the last 14 days of data.
   - “Save rule”, full width, 48px, filled `--accent`.
7. In this work the panel only edits local state. “Save rule” adds the rule to the sample list.
8. Enable the “AI rules” menu item. Remove the “Soon” tag.

## Shared components

Build or change these once in `components/ui/` and `ui.css`, then use them on every page.

| Component | What it is | Notes |
| --- | --- | --- |
| `PageHead` (new) | Label line, heading, buttons on the right | Props: `label`, `title`, `size` (46, 40 or 32), `children` for the buttons |
| `Button` | 44px high, fully rounded, 14px, weight 600, padding 0 18px | Variants: `primary` (`--accent` fill, `--on-accent` text), `outline` (white, 1.5px `--text` border), `dark` (`--text` fill, white text), `text` (`--accent` text, no fill). Size `lg` is 48px |
| `Chip` (new) | A choice in a row of choices | Chosen: `--text` fill, white text. Not chosen: 1px `--border-strong` border. Uses `aria-pressed` |
| `Pill` | Status tag: 13px, weight 600, padding 3px 10px, fully rounded | Tones `neg`, `warn`, `pos`, `neutral` |
| `Statement` (new) | A sentence in the Statement style | Renders `**bold**` as weight 700. Optional `tone` colours the bold text with a status colour |
| `ActionRow` (new) | A wrapping row of buttons, 8px gap | Takes a list of labels. The first is `primary`, the rest `outline`. Takes `onAction(label)` |
| `SidePanel` (new) | A `--wash` column on the right | Becomes a `Drawer` below 1100px |
| `RuleList` (new) | A list with a 2px top rule and 1px rules between rows | Used by Briefing, Alerts and AI rules |
| `BeaconMark` | The lighthouse icon | Add `bare`: no background square, drawn in `--on-accent` |

Focus ring for every control: `outline: 2px solid var(--accent); outline-offset: 2px`. On the menu rail use `--on-accent` for the ring.

## User colour, contrast and small screens

### User colour

1. Change `DEFAULT_ACCENT` in `lib/theme.ts` to `#1D4ED8`. Change the fallback in `tokens.css` and the colour in `public/favicon.svg` to match.
2. Make the presets five blues and blue-greens first, then the old ones: `#1D4ED8` Blue, `#0B5CAD` Ocean, `#3730A3` Indigo, `#0E6B8C` Teal, `#5B5BD6` Violet. A custom colour is still allowed.
3. The design uses the user’s colour for text on white (label lines, step numbers, text buttons). A light custom colour would be unreadable there. Add a token `--accent-text` and set it in `applyAccent`: the user’s colour when its contrast on white is at least 4.5:1, otherwise the existing `--accent-strong`. Use `--accent-text` for all accent-coloured text. Use `--accent` only for fills.
4. Keep `onAccent()` for text on the rail and on filled buttons.

### Contrast

- All text colours in the tables pass 4.5:1 on white and on the wash. `#4A5676` is the lightest text colour allowed.
- Status is never shown by colour alone. A pill always has its word. A KPI change always has its sign.
- Every button, chip and menu item is at least 44px high.
- Use real `button`, `a`, `input`, `select` and `label` elements. Chips and On/Off use `aria-pressed`. The open menu item uses `aria-current="page"`.

### Small screens

| Width | What changes |
| --- | --- |
| Below 1100px | Side panels (Briefing, Alerts detail, New rule) leave the page. Briefing’s panel goes under the list. Alerts detail and New rule open in a `Drawer` |
| Below 900px | The chat list hides behind the existing “Show chats” button. Cards go to two columns |
| Below 640px | The rail becomes a bar across the top, 56px high, with the five items in a row that scrolls sideways. Page padding becomes 20px. Headings drop to 30px and statements to 19px. Cards go to one column. Button rows wrap |

Wide tables scroll sideways inside their card.

## Build order and checks

Build in this order. Each step leaves the app working.

1. Commit or stash the uncommitted Tint work in `ct_ui` and `ct_api` first, so this change has a clean starting point.
2. Tokens and fonts: `styles/tokens.css`, `styles/globals.css`, the font import, `lib/theme.ts` (`DEFAULT_ACCENT`, presets, `--accent-text`), `index.html`, `public/favicon.svg`. Update `tokens.test.ts` and `theme.test.ts`.
3. Shared components: `PageHead`, `Button` variants, `Chip`, `Pill` tones, `Statement`, `ActionRow`, `SidePanel`, `RuleList`, `BeaconMark` `bare`. Add a test for each.
4. Menu and page frame: `LeftRail.tsx`, `AppShell.tsx`, `shell.css`, the two new page ids, remove `ChatDock` from boards. Update `LeftRail.test.tsx`, `AppShell.test.tsx` and `ChatDock.test.tsx`.
5. Alerts page.
6. Briefing page, and make it the home page.
7. Boards page: the board chips bar, then the cards.
8. Chat page.
9. AI rules page.
10. Small-screen rules for every page.
11. Update `docs/beacon-charts.md` where it describes the look (flat cards, tinted page, one theme).

After each step run these in `ct_ui`:

```bash
npm run typecheck
npm run lint
npm run test
```

Before finishing, run `npm run build`, start the app and compare each page with its artboard at 1440px wide. Then check each page at 1000px and 400px, and with a light custom colour such as `#F5C400`.

## Open questions

Each has a default so the build is not blocked.

- [ ] **What do the action buttons do?** An alert’s `detail.actions` is a list of labels. Nothing runs them. Default: clicking a button opens a new chat that asks Beacon to help with that step for that alert, and shows a toast. Decide later whether actions call CSnx or another system.
- [ ] **Chart line colour.** The canvas draws chart lines in the user’s colour. The current rule is that actual values are near-black and the user’s colour never carries data. Default: keep the current rule and `docs/beacon-charts.md` unchanged.
- [ ] **Sentences with bold figures.** Alerts hold a `title` and a `summary`, not a written sentence. Default: show the `title` as the statement with no bold figures. To match the canvas, add a `detail.headline` field written with `**bold**` figures.
- [ ] **The user’s name.** The greeting on the canvas uses the first name. The rail has “MO” hard-coded and no API returns the name. Default: “Good morning.” with no name, and initials from the signed-in user id.
- [ ] **Chat dock on boards.** The design removes it. Default: remove it. Keep `ChatDock.tsx` in the code until this is confirmed.
- [ ] **Action button on AI question cards.** The answer type has no actions. Default: leave the button out.
- [ ] **AI rules back end.** Tables, API, how a rule is checked and what actions it may take all need their own spec. This work builds the screen only.
- [ ] **Which board feeds On track and Watch.** Default: the board the user last opened.
