# Claude Code — commands available in this session

> Captured 2026-09-18. The authoritative list is always `/help`, which prints exactly
> what your build supports. This file is what was visible in the session at the time.

## Built-in CLI commands

| Command | What it does |
|---|---|
| `/help` | Canonical list of commands for your build |
| `/clear` | Clear the conversation |
| `/compact` | Summarise and compact the context |
| `/context` | Show what's currently in context |
| `/cost`, `/usage` | Token spend and usage |
| `/model` | Switch model |
| `/fast` | Toggle fast mode (faster Opus output — not a smaller model) |
| `/config` | Settings (theme, model, dynamic workflow size, etc.) |
| `/statusline` | Configure the status line |
| `/output-style` | Change output style |
| `/memory` | View/edit persistent memory |
| `/init` | Generate a `CLAUDE.md` for the repo |
| `/add-dir` | Add another directory to the working set |
| `/permissions` | Manage tool permissions |
| `/hooks` | Configure hooks |
| `/agents` | Manage subagent definitions |
| `/mcp` | MCP server status and auth |
| `/plugin` | Manage plugins and marketplaces |
| `/doctor`, `/status` | Diagnostics and session status |
| `/resume` | Resume a previous session |
| `/rewind` | Rewind the conversation |
| `/export` | Export the conversation |
| `/rename` | Rename the session |
| `/color` | Set the session colour |
| `/artifacts` | List artifacts you own or that were shared (`o` open, `c` copy link) |
| `/workflows` | Watch live multi-agent workflow progress |

Keyboard: `ctrl+]` reopens the most recent artifact from the session.

## Skills registered in this session

Each is invocable as `/<name>`.

### Atlassian / company knowledge
- `/twg` — root skill for Jira, Confluence, Bitbucket, org and project context
- `/twg-jira` — workitems, projects, boards, sprints, transitions, duplicates
- `/twg-confluence` — pages, spaces, hierarchy, comments, CQL
- `/twg-engineering-work` — code search, repos, PR status, contributors
- `/twg-status-rollups` — status rollups, personal work summaries, go/no-go briefs
- `/twg-context-discovery` — dependency maps, project-to-repo, OOO catch-ups
- `/twg-responsibility-routing` — owners, SMEs, reviewers, escalation paths
- `/twg-operational-health` — on-call handoffs, incidents, reliability reviews
- `/twg-agentic-search` — deep iterative search across connected sources
- `/twg-space-creation` — bootstrap a whole Confluence space
- `/twg-jira-resolve-merged-work` — clean up stale Jira items against merged PRs
- `/twg-bench-lite` — A/B compare plain MCP context vs TWG graph context

### CSnx / WMS
- `/anthropic-skills:csnx-functional-spec` — write/review/publish a CSnx functional spec
- `/anthropic-skills:csnx-screen-mockup` — new UI style (Vendor Portal, COM, Dockmaster, POM)
- `/anthropic-skills:screen-mockup` — legacy CSnx WMS screens
- `/anthropic-skills:rf-screen-mockup` — RF / handheld scanner screens
- `/anthropic-skills:frd-writer` — build a Functional Requirements Document
- `/anthropic-skills:wms-competitor-analysis` — WMS competitor report (docx + xlsx)

### Code work
- `/code-review` — review the diff, a PR, a branch or a path (`--comment`, `--fix`)
- `/simplify` — reuse/simplification/efficiency cleanups, then apply them
- `/security-review` — security review of pending changes on the branch
- `/run` — launch and drive the app to confirm a change works
- `/init` — initialise `CLAUDE.md`

### Documents & output
- `/anthropic-skills:docx` — Word documents
- `/anthropic-skills:pptx` — PowerPoint decks
- `/anthropic-skills:xlsx` — spreadsheets
- `/anthropic-skills:pdf` — PDFs
- `/anthropic-skills:docs` — living shared docs
- `/dataviz` — charts, dashboards, palettes (load before writing chart code)
- `/artifact-design`, `/artifact-capabilities`, `/artifact-diagramming`

### Automation & config
- `/loop` — run a prompt or slash command on a recurring interval (e.g. `/loop 5m /foo`)
- `/schedule` — create/manage cron-scheduled cloud agents
- `/update-config` — edit `settings.json`: hooks, permissions, env vars
- `/keybindings-help` — customise `~/.claude/keybindings.json`
- `/fewer-permission-prompts` — scan transcripts, build an allowlist
- `/workflow-authoring` — reference for writing Workflow scripts

### Misc
- `/anthropic-skills:morning` — morning brief
- `/anthropic-skills:skill-creator` — create, edit, eval and optimise skills
- `/anthropic-skills:import-memory` — import a memory export from another assistant
- `/claude-api` — Claude API / SDK reference (model IDs, pricing, caching, tool use)

## Not a slash command, but useful

- `!<command>` — runs a shell command in the session; the output lands in the
  conversation. Use it for interactive things Claude can't drive, e.g. `! gcloud auth login`.

## Custom commands

None defined yet — both `~/.claude/commands/` and `.claude/commands/` are empty.
To add one, drop a markdown file in either directory; the filename becomes the
command. Example `.claude/commands/ct-up.md`:

```markdown
---
description: Rebuild and restart the whole Control Tower stack
---

Run `docker compose up -d --build`, then check that every service is healthy
and report anything that failed to start.
```

That gives you `/ct-up`. Project-level commands are shared with anyone who
clones the repo; user-level ones stay yours.
