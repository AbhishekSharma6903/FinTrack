feat(ui): Session 5 UI redesign — chat UX + Transactions page + Insights (charts)

## Why

The existing UI was a bare chat box. This PR turns FinTrack into a
three-page, prod-grade web app you'd be happy to demo. All work is
additive — backend stays on the same contract, no migrations, no
new deps.

## What ships (4 commits)

### 1. `e0c9e67` — live month-badge, Today sidebar, keyboard shortcuts
- Header badge pulses after any data-writing tool call
- Right-rail "Today" sidebar lists today's transactions; click → prefill
  delete command with the real UUID
- GitHub-style shortcuts: `/`, `⌘K`, `⌘Enter`, `g c/t/i`, `?`, `Esc`

### 2. `748b0bb` — Transactions page + session handoff doc
- Full table at `#/transactions` with month picker, category filter,
  live search, inline-edit modal, single-click delete
- Stats strip: live income / expense / net for the current filter
- After any mutation → header badge + sidebar + table all refresh
- Added `SESSION_HANDOFF.md` as a durable resume-from-zero doc

### 3. `85a18b0` — Profile page with install info + danger zone
- Originally Phase 5, rewritten in the next commit into Insights
- Introduced the typed-`RESET` interlock modal pattern we kept

### 4. `d7d58fd` — Markdown chat + replace Profile with Insights (charts)
- **Chat:** small safe Markdown renderer. AI replies with `**bold**`,
  bullets, headers, inline `code` now render as real HTML. User
  messages stay plain-escaped (what you type is what you see).
- **Profile → Insights:** removed the "This install" and "Keyboard
  shortcuts" cards. The page is now a dashboard:
    - 4 KPI tiles (income / expense / saved / savings rate)
    - Donut: spend by category + legend with %
    - Daily spend bar chart
    - Top-8 merchants horizontal bar list
  - All charts are hand-drawn **SVG** — zero chart libs, zero
    new deps, keeps the "no build step, no framework" rule.
  - Danger zone (reset-month, clear-chat) now lives in a collapsed
    `<details>` at the bottom. Old `#/profile` + `g p` still work
    as aliases so bookmarks/muscle-memory don't break.

Also in this commit: updated `SESSION_HANDOFF.md`, `Readme.md`
(new "Web UI" section + refreshed Roadmap).

## Click-through test

```bash
docker compose up -d
open http://localhost:8000/
```

- Type "How did I do this month? Use bold and bullets."
  → see real bold + bullet list, not literal asterisks.
- Press `g` then `t` → Transactions table.
  - Click any row → edit modal; change the description; Save → toast,
    header badge pulses.
- Press `g` then `i` → Insights.
  - Change the month picker → all 4 charts re-render.
  - Expand "⚠ Danger zone" at the bottom → try Reset month with wrong
    confirm text → submit stays disabled.
- Press `?` → shortcuts help modal.

## Net change

```
 ai-gateway/static/index.html   +~420 lines
 ai-gateway/static/app.js       +~1050 lines  (markdown parser, 4 modules)
 ai-gateway/static/app.css      +~1050 lines  (all via design tokens)
 SESSION_HANDOFF.md             new file
 Readme.md                      new Web UI section, roadmap refresh
```

## Backend changes

None in this PR. All data comes from endpoints that already shipped
on `main` in PR #8 (`/transactions`, `/summary`, PATCH/DELETE,
admin reset-month).
