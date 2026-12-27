# FinTrack — Session Handoff

> **Purpose of this file:** if you (or another AI/dev) lose context and open
> a fresh session, read this top-to-bottom and you'll know **exactly** what
> FinTrack is, where we are in the roadmap, and what the next task is.
>
> Keep it short. Update the "Current state" + "Next up" sections every time
> you finish a chunk of work. Treat it like a changelog you actually use.

---

## 1. One-paragraph project summary

**FinTrack** is an AI-first personal-finance assistant. The user chats in
plain English; an `ai-gateway` (FastAPI) runs an agentic tool-calling loop
against an OpenAI-compatible LLM (Groq by default, swappable to Ollama /
Gemini via `.env`). The gateway talks to **5 MCP microservices** —
`expense` (:8001), `budget` (:8002), `invest` (:8003), `insights` (:8004),
`goals` (:8005) — exposing **30 tools** in total. Everything runs on
Docker Compose with Postgres 16 + Redis 7. There's a web UI served from
the gateway at `/` (vanilla JS, no build step).

See `Readme.md` for the full pitch and `PROJECT_DEEP_DIVE.md` for the
441-line engineering walkthrough.

---

## 2. Repo map (only the parts that matter day-to-day)

```
FinTrack/
├── docker-compose.yml          8 containers: gateway + 5 MCP + postgres + redis
├── .env / .env.example         AI_BASE_URL, AI_API_KEY, AI_MODEL live here
│
├── ai-gateway/                 FastAPI on :8000
│   ├── main.py                 /chat (agentic loop), /conversations/*,
│   │                           /transactions/*, /summary/*, /admin/reset-month,
│   │                           /health, serves /static + "/"
│   ├── mcp_client.py           Discovers + calls MCP servers
│   ├── memory.py               Postgres-backed chat history (conversations table)
│   ├── db_transactions.py      Direct DB access for UI endpoints (list/patch/delete/reset)
│   └── static/
│       ├── index.html          Header + 3 pages (Chat, Transactions, Profile)
│       ├── app.css             All styles. Design tokens at top (lines 15-94)
│       └── app.js              Modules: api, toast, loading, router, chat,
│                               summary (month badge), today (sidebar),
│                               transactions (table + edit), modal, shortcuts, boot
│
├── mcp-servers/
│   ├── expense-server/         :8001 — 5 tools (log_expense, log_income, ...)
│   ├── budget-server/          :8002 — 7 tools (set_budget, check_budget_on_expense, ...)
│   ├── invest-server/          :8003 — 6 tools (add_holding, get_live_price, ...)
│   ├── insights-server/        :8004 — 5 tools (read-only aggregator)
│   └── goals-server/           :8005 — 7 tools (create_goal, get_habit_status, ...)
│
├── LESSONS.md                  Real bugs we hit + root causes — interview-friendly
├── Imp commands.md             Docker/psql/curl/git cheat sheet
├── DEMO_RUN_SHEET.md           Verified demo script (Bruno numbers + curl)
└── SESSION_HANDOFF.md          ← this file
```

---

## 3. How to run it (every time)

```bash
cd "/Users/i749349/Desktop/MCP PROJECT/FinTrack"

# First time / after image changes
docker compose up --build -d

# After a code change in gateway JS/HTML/CSS → static files are
# volume-mounted, no rebuild needed. Hard-refresh the browser (Cmd+Shift+R).

# After a code change in Python → restart the one service
docker compose restart ai-gateway

# Watch logs
docker compose logs -f ai-gateway

# Sanity: gateway up + tools discovered
curl -s http://localhost:8000/health | python3 -m json.tool
# Expect: tools_count: 30, memory: enabled

# Open the UI
open http://localhost:8000/
```

More recipes (psql, clean-slate SQL, git flow) are in `Imp commands.md`.

---

## 4. Current state (as of this handoff)

- **Branch:** `feat/scheduled-jobs` (this session, stacked on
  `chore/alembic-migrations`)
- **Previous work:** Session 5 (PR #9) is on `main`. Session 6
  (`chore/alembic-migrations`) is pushed, pending merge.
- **Session 7 — Scheduled jobs:**

  | Phase | Scope                                                              | Status |
  |-------|--------------------------------------------------------------------|--------|
  | Session 5 | Full UI redesign (merged via PR #9)                            | ✅ on main |
  | Session 6 | Alembic migrations                                              | ✅ pushed, awaiting merge |
  | **S7** | **Scheduled jobs (APScheduler worker + 2 built-in jobs + UI)**    | 🚧 **this session** |
  | S8    | Pick next: mobile polish OR Insights v2 OR multi-user auth         | ⏳ next |

### What exists but is NOT wired to a UI yet (so you can plan phases)

Backend endpoints that are ready and waiting:

| Endpoint                                    | Who uses it today        | Who should |
|---------------------------------------------|--------------------------|------------|
| `GET  /transactions/{user_id}`              | Today-sidebar + Phase 4  | — |
| `GET  /summary/{user_id}`                   | Month-badge              | charts (phase 6) |
| `PATCH /transactions/{id}?user_id=`         | Phase 4 edit modal       | — |
| `DELETE /transactions/{id}?user_id=`        | Phase 4 delete button    | — |
| `POST /admin/reset-month` (needs `confirm:"RESET"`) | Phase 5 Profile  | — |
| `GET  /conversations/{user_id}` + `DELETE`  | Chat page + Phase 5 Profile | — |
| `GET /health`                               | header status + Phase 5 Profile | — |


---

## 5. Next up — exact TODO list

### Phase 4 — Transactions page ✅ done

- [x] Replace the `<section data-route="transactions">` placeholder in
      `index.html` with: filter bar (month picker + category + search +
      refresh) + stats strip + table + edit modal.
- [x] Add a `transactions` module in `app.js`:
      - lazy-loads on route enter (`route:changed` event)
      - `GET /transactions/{USER_ID}?month=...&category=...` + client-side
        search filter over `description/merchant`
      - row click → open edit modal pre-filled with current values
      - Save → `PATCH /transactions/{id}?user_id=...` with changed fields only
      - Delete → confirm → `DELETE /transactions/{id}?user_id=...` + toast
      - After any mutation: `summary.refresh()` + `today.refresh()` + reload table
- [x] Add CSS for filter-bar + stats strip + table + edit-modal (reuse
      design tokens, no raw colours/px below the token block).
- [x] Verify end-to-end: filter by month, edit a txn, delete a txn, confirm
      the header badge pulses + sidebar updates.

### Phase 5 — Profile page (this session)

- [x] Replace the Profile placeholder with three stacked cards:
      - **This install** — `user_id`, model, provider, tools, memory,
        status (populated from `/health` on first visit)
      - **Keyboard shortcuts** — static reminder table
      - **Danger zone** — `.profile-danger` card with red border
- [x] Add a `profile` module in `app.js`:
      - lazy-loads on route enter (`route:changed` event)
      - **Clear chat** → `confirm()` → `DELETE /conversations/{user_id}`;
        also empties the chat page's DOM
      - **Reset month** → opens a modal that forces the user to type
        `RESET` (submit disabled until exact match) → `POST /admin/reset-month`
        with `{user_id, month, confirm:"RESET"}`
      - On success: toast with counts + `summary.refresh()` +
        `today.refresh()` + `transactions.reload()` + clears chat DOM
- [x] Add CSS for profile cards, danger-zone layout, typed-RESET modal.
- [x] Verify: backend returns 400 for wrong `confirm`, 400 for bad month,
      200 with counts on correct payload. Static assets serve. JS passes
      `node --check`.

### Phase 6 — Markdown chat + Insights page (this session)

- [x] Chat bubbles now render Markdown (bold, italic, code, lists,
      headers, links) — tiny safe parser in `chat.renderMarkdown()`.
      User messages stay plain-escaped; only AI bubbles are rendered.
- [x] Rename route `#/profile` → `#/insights` (old hash still works via
      an alias). Shortcut `g i` now jumps to Insights; `g p` is kept as
      a soft alias so nothing breaks.
- [x] New Insights page replaces the Profile page:
      - Page header: month picker (defaults to current month)
      - 4 KPI tiles: Income · Expense · Saved (red-when-negative) ·
        Savings rate (with progress bar)
      - **Donut chart** (SVG) — spend by category + legend with %
      - **Daily spend bar chart** (SVG) — one bar per day of the month,
        peak + total shown in the sub-caption
      - **Top merchants** — horizontal bar list, top 8 by spend
      - Danger zone (reset-month + clear chat) moved into a closed
        `<details>` at the bottom so the charts own the page
- [x] Removed the "This install" and "Keyboard shortcuts" cards from
      the old Profile page. The shortcuts modal is still accessible via
      `?` from anywhere.
- [x] Charts are **hand-drawn SVG** — zero external libs, keeps the
      "no build step, no framework" rule.
- [x] Mobile breakpoints: KPIs → 2-up @ 920px → 1-up @ 480px; chart
      row stacks vertically.

### Phase 7 — Ship it ✅ merged as PR #9

(Everything from Phase 7 is now on `main`. Kept the checkboxes above
as a record of what shipped.)

### Session 7 — Scheduled jobs (this session)

- [x] Migration `0003_add_jobs_tables.py` — adds `scheduled_jobs`
      (job catalog) + `job_runs` (execution history with JSONB output).
      Mirrored into `migrations/models.py`. First real-world Alembic
      migration on top of the baseline — ran against the live DB
      cleanly, zero data impact.
- [x] New `jobs-worker/` service (own folder, Dockerfile,
      requirements, db.py, worker.py + a `jobs/` package).
      - APScheduler `AsyncIOScheduler` so async jobs don't fight the loop.
      - Idempotent seed-on-boot: creates the two built-in rows if missing,
        reruns are safe.
      - Internal `aiohttp` server on :8100 for a manual trigger API.
      - NOT port-mapped to host; only reachable on the Docker network.
- [x] Two built-in jobs, both LLM-first with deterministic fallback:
      - `monthly_summary` (cron `0 9 1 * *`) — fetches last month's
        `/summary/{user_id}`, asks Groq for a warm recap, writes it
        as an assistant message into `conversations`. If Groq fails,
        formats the same data with a hardcoded template. Status
        column distinguishes `success` (LLM) vs `fallback` (template).
      - `sip_reminder` (cron `0 9 5 * *`) — checks for an `investment`
        txn in the last 7 days; if none, nudges with an LLM or
        deterministic message. If found, logs `skipped` and does
        nothing.
- [x] Gateway additions in `ai-gateway/main.py` + new `db_jobs.py`:
      - `GET /jobs/{user_id}`        — list configured jobs
      - `GET /jobs/{user_id}/runs`   — last N executions (newest first)
      - `POST /admin/jobs/{job_name}/run` — forwards to the worker's
        internal trigger, returns immediately
- [x] Insights page gets a "📬 Recent activity" section at the top,
      showing the last 3 job runs with a status pill (success/fallback/
      failed/running), job label, output preview, and timestamp.
      Hidden gracefully if no runs yet. Uses only existing design tokens.
- [x] Compose wiring: `jobs-worker` depends on `migrator:
      service_completed_successfully`, same pattern as the servers.
- [x] `Imp commands.md` gets a new "⏰ Scheduled jobs" section with
      everyday commands (list, trigger, inspect, disable).
- [x] Verified end-to-end:
      - Manual trigger `monthly_summary` → status=`success`, source=
        `llm`, Groq generated a real November recap, chat message
        appeared in `conversations`.
      - Manual trigger `sip_reminder` → status=`fallback` (Groq hit
        TPM on back-to-back calls — the fallback path saved it, exactly
        what the design is for), deterministic nudge appeared in chat.
      - `GET /jobs/abhishek/runs?limit=3` returns both rows with
        correct status + output JSON.

### Session 8 — Next (pick one)

- [ ] **Mobile polish** — Today sidebar as a bottom-sheet instead of
      disappearing at `<720px`. Half-session, low risk.
- [ ] **Insights v2** — month-over-month trend line via the
      `insights-server` `get_spending_trends` tool + per-category
      budget-vs-actual gauges. ~1 session.
- [ ] **Multi-user auth** — the biggest unlock. `USER_ID` is still
      hardcoded in `app.js`; adding real auth means a `users` table,
      login/logout UI, session cookies, and per-request user resolution.
      ~2 sessions.
- [ ] **Jobs v2 UX** — admin UI to create/edit/disable jobs, a way to
      "pin" an important job output as a sticky message, retry UI
      for failed runs. ~1 session.

### Backlog (further out)

- [ ] Insights v2: month-over-month trend line (uses `insights-server`
      `get_spending_trends` tool), budget-vs-actual gauges.
- [ ] Mobile layout for the Today sidebar — it currently just hides
      under 720px. Should become a bottom-sheet.
- [ ] RAG over `conversations` once history gets long enough.
- [ ] Alembic migrations (schema is still `create_all()` on startup).
- [ ] Multi-user auth — `USER_ID = "abhishek"` is hardcoded in `app.js`.



---

## 6. Non-obvious things to remember

Short list of gotchas we've already paid the price for. Also captured in
`LESSONS.md` with full post-mortems — read that before touching DB /
LLM / tool-schema code.

- **Enums are stored lowercase** in the DB (`values_callable` set in each
  `models.py`). Any new tool that filters on `category` must compare
  lowercase, or match fails silently.
- **`transaction_date` on `log_expense`/`log_income`** is ISO
  `YYYY-MM-DD`, optional, parsed by `_parse_tx_date()` server-side.
  Never add a tool that implicitly uses `datetime.utcnow()` without
  letting the LLM override.
- **Groq free tier has ~8000 TPM.** Memory window is capped at 10
  messages in `memory.load_history()`. If you add more context,
  measure first.
- **Port 5432 is taken on host by Homebrew Postgres.** Docker maps
  **host 5433 → container 5432**. Use `localhost:5433` from the Mac,
  `postgres:5432` from inside containers.
- **Use `openai/gpt-oss-120b`, NOT `-20b`.** The 20b model emits
  malformed JSON for tools with no required params. See LESSONS.md #4.
- **`user_id` is injected server-side**, not accepted from the LLM.
  Don't declare it in any tool schema. (See the system prompt in
  `main.py`.)
- **Static files are volume-mounted** — HTML/CSS/JS edits are live on
  refresh, Python needs `docker compose restart ai-gateway`.
- **No build step.** Vanilla JS, no framework, no TS. Keep it that way
  unless there's a strong reason.

---

## 7. Git / PR discipline

Branch prefix convention:
- `feat/` new user-visible feature
- `fix/` bug fix
- `refactor/` code change, no behaviour change
- `chore/` tooling / config / cleanup
- `docs/` docs only

Commit style used on this project (interview-friendly):

```
short subject line, lowercase, imperative

Short "why" paragraph.

- bullet of concrete change 1
- bullet of concrete change 2

Verified:
  - <one sentence per thing you actually tested>
```

See `git log --oneline main..HEAD` on this branch for live examples.

---

## 8. If you're an AI reading this with zero prior context

Do this in order:

1. Read this file (§1 → §7).
2. `git log --oneline -15` to see recent arc.
3. `git status` + `git diff --stat main..HEAD` to see what's uncommitted
   or diverged from main.
4. Open the file mentioned in **"Next up"** §5 and continue from the
   first unchecked box.
5. Before editing anything LLM-adjacent (system prompt, tool schemas,
   DB enums), read `LESSONS.md` — every entry there is a bug we have
   already debugged. Don't re-pay that cost.
6. When you finish a chunk: update §4 (status table) and §5 (tick the
   checkbox, add the next phase's TODOs) in this file, then commit
   everything together.

---

*Last updated: Session 7 — Scheduled jobs in. APScheduler worker runs
two built-in jobs (monthly recap, SIP reminder) with LLM-first +
deterministic-fallback output. Admin trigger endpoint proven, fallback
path proven, Insights page shows a live activity feed. Branch
`feat/scheduled-jobs` stacked on `chore/alembic-migrations`.*
