# FinTrack — Session Handoff

> **Purpose.** If you (or another AI/dev) lose context, this file is the
> full pick-up point. One file, top-to-bottom, and you'll know exactly
> what FinTrack is, why it exists, where it's going, and what's next.

> **Maintenance rule.** Every session finishes by updating **only**:
>   - §4 (Current state — what branch, what shipped, what's pending)
>   - §7 (Next-up TODO — the current session's checklist)
>   - §8 (Gotchas — if you learned one)
>
> §1, §2, §3, §5, §6, §9 are stable across sessions. Change them only
> when the product direction actually shifts.

---

## 1. Project in one paragraph

**FinTrack** is an AI-first personal finance assistant for a 20-something
Indian who just started earning. You chat in plain English; an
`ai-gateway` (FastAPI) runs an agentic tool-calling loop against an
OpenAI-compatible LLM (Groq by default, swappable). The gateway talks
to 6+ MCP microservices — each owning a domain (expenses, budgets,
investments, insights, goals, market data) — exposing 30+ tools. Postgres
stores everything, Redis caches the hot paths, Alembic manages schema,
APScheduler runs scheduled jobs, and a vanilla-JS PWA serves as the UI.
No framework, no build step.

See `Readme.md` for the product pitch and `PROJECT_DEEP_DIVE.md` for the
engineering walkthrough.

---

## 2. Repo map (only what you'll touch daily)

```
FinTrack/
├── docker-compose.yml        9+ containers: gateway + 5 MCP + postgres
│                              + redis + migrator + jobs-worker
├── .env / .env.example        AI_BASE_URL, AI_API_KEY, AI_MODEL
│
├── ai-gateway/                FastAPI on :8000 — the brain
│   ├── main.py                /chat agentic loop, REST endpoints, admin
│   ├── mcp_client.py          Discovers + calls MCP servers
│   ├── memory.py              Conversations table (chat history)
│   ├── db_transactions.py     Direct SQL for UI endpoints
│   ├── db_jobs.py             Jobs read API + trigger forwarder
│   └── static/                Vanilla JS PWA (no build step)
│
├── mcp-servers/               Each owns its tables; own Base class
│   ├── expense-server/        :8001 — 5 tools
│   ├── budget-server/         :8002 — 7 tools
│   ├── invest-server/         :8003 — 6 tools
│   ├── insights-server/       :8004 — 5 tools (read-only aggregator)
│   └── goals-server/          :8005 — 7 tools
│
├── migrations/                Alembic — schema lives here
│   ├── alembic.ini
│   ├── env.py                 DATABASE_URL + asyncpg→psycopg2 swap
│   ├── models.py              ALL tables under one Base
│   ├── Dockerfile             Runs `alembic upgrade head` on compose up
│   └── versions/              0001_baseline, 0002, 0003, ...
│
├── jobs-worker/               APScheduler long-running service
│   ├── worker.py              AsyncIOScheduler + aiohttp trigger API
│   ├── db.py                  Thin model set (just what it writes)
│   └── jobs/                  monthly_summary.py, sip_reminder.py
│
├── LEARN.md                   Concept index, session-by-session
├── LESSONS.md                 Real bugs + post-mortems (interview gold)
├── Imp commands.md            Docker/psql/curl/git cheat sheet
└── SESSION_HANDOFF.md         ← you're here
```

---

## 3. How to run it

```bash
cd "/Users/i749349/Desktop/MCP PROJECT/FinTrack"

docker compose up -d                       # normal start
docker compose up --build -d               # after dep change
docker compose restart ai-gateway          # after Python change
docker compose logs -f ai-gateway          # watch logs
curl -s http://localhost:8000/health | python3 -m json.tool  # sanity
open http://localhost:8000/                # open UI
```

Volume safety: `fintrack_postgres_data` is the named volume that holds
everything. `docker compose down -v` (note the `-v`) **wipes it**. Never
run that unless you mean it.

More recipes: `Imp commands.md`.

---

## 4. Current state

- **On `main`**: Sessions 1–5 (MCP platform, agentic tool loop, memory,
  web UI redesign with markdown chat + transactions + insights charts).
- **Pushed, pending merge**:
  - `chore/alembic-migrations` (Session 6) — versioned schema via Alembic
    `migrator` compose service; `create_all()` neutered everywhere.
  - `feat/scheduled-jobs` (Session 7) — APScheduler worker, two built-in
    jobs (`monthly_summary`, `sip_reminder`) with LLM-first + deterministic
    fallback, admin trigger API, Insights activity feed.
- **Active branch**: `feat/scheduled-jobs` (next feature branch stacks
  here, then rebases as PRs merge).
- **Database revision**: `0003_add_jobs_tables` (after S7).
- **Services running**: 9 containers — gateway, 5 MCP servers, postgres,
  redis, migrator (run-to-completion), jobs-worker.

---

## 5. Product vision

### What this is (and isn't)

**Is.** A single-user, locally-hosted, full-featured personal finance
assistant for the project owner's daily use starting Jan 1. Every
architectural choice is multi-tenant-ready so a Phase 2 "open to beta
users" pivot is 1-2 sessions of work, not a rewrite.

**Isn't, yet.** Multi-user. Hosted. Monetized. Legal-reviewed. Those
are Phase 2 concerns, explicitly deferred.

### The phase boundary

| Phase | Scope                                    | Timeline            |
|-------|------------------------------------------|---------------------|
| **1** | Build full feature set for personal use  | Sessions 1–14 (now) |
| **2** | Multi-user auth, hosting, go-public prep | Revisit post-S14    |

### Principles we hold to during Phase 1

- **Build as if multi-tenant.** Every query `WHERE user_id = $1`. Every
  table has a `user_id` column. `USER_ID` constant reads from env/config,
  not a magic string.
- **Deep > broad.** Fewer features, each implemented production-grade.
  Alembic with real down-migrations. Jobs with real fallback. RAG with
  chunking + reranking. Better to learn one thing deeply than ship five
  shallow ones.
- **No framework, no build step.** Vanilla JS for UI; design tokens
  for every color/px. This is an interview talking point, not an
  oversight.
- **Zero-cost during Phase 1.** Docker on your laptop. Groq free tier.
  Yahoo Finance RSS. No VPS, no subscriptions.
- **Learning-mode on.** Each session: 2-3 sentences of "why" before
  code, explicit "your turn" exercises, a new `LEARN.md` chapter at
  the end capturing the 3 most interview-worthy concepts.

### Interview narrative this is building toward

> *"I built FinTrack, a multi-service AI-first personal finance app.
> 6 MCP servers, agentic tool loop, Postgres with Alembic migrations,
> APScheduler for proactive jobs, streaming LLM responses, hybrid RAG
> over conversation history + market news, and a vanilla-JS PWA I use
> daily from my phone. All production patterns — zero frameworks."*

Concrete skills this proves: FastAPI + async SQLAlchemy, Postgres +
pgvector, Docker Compose, agentic LLM orchestration, SSE/streaming,
RAG (chunking + HNSW + hybrid search + reranking), scheduled jobs with
LLM fallback, PWA + service workers, guardrails (input/loop/output).

---

## 6. Roadmap — Phase 1 (complete the personal app)

Each session is roughly 1–1.5 hours of focused work. Learning-mode on
throughout. The column "Teaches" lists the 1-2 interview concepts we
deliberately go deep on per session.

| #   | Name                              | Status | Teaches                                                                  |
|-----|-----------------------------------|--------|--------------------------------------------------------------------------|
| S1–S5 | MCP platform + agentic loop + memory + UI redesign | ✅ on `main` | FastAPI async, MCP, agentic tool loops |
| S6  | Alembic migrations                | ✅ pushed | Schema versioning, retrofit onto live DB, sync/async driver split       |
| S7  | Scheduled jobs                    | ✅ pushed | APScheduler, LLM-first + deterministic fallback, compose service gating |
| **S8**  | **Mobile UI + PWA + voice input** | 🚧 **now** | Mobile-first CSS, service workers, Web Speech API                   |
| S9  | Streaming LLM responses           | ⏳     | SSE, chunked rendering, agentic loop as a state machine                  |
| S10 | Market server (news + fundamentals + analyze) | ⏳ | Microservices, external APIs, Redis caching                    |
| S11 | Insights v2 (trends + gauges)     | ⏳     | Cross-service aggregation, SVG charts                                    |
| S12 | RAG foundations — chat memory     | ⏳     | pgvector, HNSW vs IVFFlat, embedding model choice, hybrid search         |
| S13 | RAG extended — document upload    | ⏳     | OCR fallback (pdfplumber + tesseract), page-aware chunking               |
| S14 | **Guardrails** (input + loop + output) | ⏳ | Prompt injection defense, PII redaction, token/tool budgets, output validation |
| S15 | Observability pass                | ⏳     | Metrics endpoint, admin health page, job history view                    |
| **Phase boundary** | — | — | End of Phase 1. Revisit: do we want Phase 2? |

### Dependencies (what must happen before what)

- S8 → unblocks daily use from phone
- S9 → unblocks proper UX for long-running agent replies
- S10 → S14 needs market-server to exist as an attack surface
- S12 → S13 reuses S12's pipeline
- S12 → S14 validates output against cited chunks (needs RAG first)
- S14 → done **after** S13 because that's when the input surface is largest

### Dropped from earlier plans (see §9 for reasoning)

Multi-user auth scaffolding, VPS deployment, billing/Stripe, smart-invest
rebalancer, document-categorization ML, transaction-tagging UI.

### Phase 2 teaser (not planning yet, just naming)

- Real multi-user auth + onboarding
- Oracle Cloud Free Tier + k3s deployment
- Payment plans + public landing

---

## 7. Current session — S8: Mobile UI + PWA + voice input

**Branch:** `feat/mobile-pwa` (stacked on `feat/scheduled-jobs`)
**Goal:** the web UI is comfortable on your phone — you can open an
app icon on your home screen, log expenses by voice, and the layout
works with the keyboard up.

**Learning-mode**: on. I explain before coding. Sections marked **🎓
Your turn** are small hands-on exercises you do and paste results.

### Scope

- [ ] Fix mobile layout properly
  - Chat input sticky above the phone keyboard (uses `dvh`)
  - Today sidebar → bottom-sheet on mobile, slide-up on a floating button
  - Transactions page: card-list layout below 720px (not a squeezed table)
  - Insights page: KPI tiles → 2-up → 1-up at breakpoints (mostly done,
    tighten)
  - Safe-area insets for notched phones
- [ ] PWA setup
  - `manifest.json` (icon, theme, start URL, display: standalone)
  - `service-worker.js` (cache-first for static assets)
  - Gateway serves these at the right paths + correct headers
  - **🎓 Your turn**: install the PWA on your phone, confirm the app icon
- [ ] Voice input
  - Mic button next to Send in chat input
  - Uses browser `SpeechRecognition` / `webkitSpeechRecognition`
  - Visual pulse while recording; releases → text appears in input
  - Works on Android Chrome + iOS Safari (docs differences in `LEARN.md`)
- [ ] Verify: load the UI on your phone over your local Wi-Fi, log an
      expense by voice, confirm it persists after `docker compose
      restart ai-gateway`

### Out of scope

- Any backend change — pure UI/static
- Any new Alembic migration
- Offline-first functionality (service worker only caches static assets;
  API calls still require network — offline-first is a Phase 2 concern)

### Done when

1. `manifest.json` + `service-worker.js` served by the gateway
2. Lighthouse PWA audit passes the install criteria
3. You've installed it on your phone as "FinTrack" with an icon
4. You logged "I spent 100 on tea" using the mic button and it worked
5. LEARN.md gets a new chapter "S8 — PWAs, mobile-first, Web Speech"

---

## 8. Non-obvious gotchas (read before touching)

Deep list of things we've paid for already. Expanded entries live in
`LESSONS.md`.

**LLM / agent layer**
- `user_id` is injected server-side, never declared in tool schemas.
- Use `openai/gpt-oss-120b`, NOT `-20b`. The 20b emits malformed JSON
  for zero-param tools.
- Groq free tier: ~8000 TPM. Memory window capped at 10 msgs in
  `memory.load_history()`.
- LLM-first + deterministic fallback is our pattern for any LLM call
  that happens outside a user request (scheduled jobs, monthly recap).
  Status column separates `success` (LLM) from `fallback` (template).

**Data layer**
- Enums stored lowercase (`values_callable` in every server's
  `models.py`). Queries must match lowercase or silently return zero.
- `transaction_date` is ISO `YYYY-MM-DD`, optional, parsed by
  `_parse_tx_date()`. Never rely on `datetime.utcnow()` implicitly.
- Postgres is on host port **5433**, not 5432 (Homebrew Postgres owns
  5432). Inside containers, still `postgres:5432`.

**Schema / migrations**
- Alembic uses `psycopg2` (sync); services use `asyncpg` (async). The
  `+asyncpg` suffix is stripped in `migrations/env.py`.
- Adopting Alembic on a live DB: `alembic stamp 0001_baseline` **before**
  `alembic upgrade head`, or it crashes on "relation already exists."
- Each MCP server has its own `Base` class — intentionally. The
  consolidated `models.py` in `/migrations/` is the single source of
  truth for Alembic.

**Ops**
- Static files (HTML/CSS/JS) are volume-mounted — hard-refresh the
  browser, no rebuild.
- Python changes → `docker compose restart <service>`.
- `docker compose down -v` **wipes the named volume** (your data). The
  `-v` flag is the danger.

---

## 9. Explicitly dropped / deferred

Ideas we considered and intentionally cut. If a future session wants
to resurrect any of these, re-evaluate honestly — they were cut for
reasons.

| Idea                              | Why cut                                                                 |
|-----------------------------------|-------------------------------------------------------------------------|
| Multi-user auth scaffolding       | 1-session job when a real external user exists. Premature otherwise.    |
| VPS/k3s deployment in Phase 1     | Phase 2 concern. Local Docker is the right dev environment.             |
| Smart-invest / rebalance tools    | Legally sensitive + needs 6 mo of real data. Revisit after Jan–Mar use. |
| Tax-loss harvesting hints         | Same as above — legal + data-needy.                                     |
| Billing / Stripe                  | Zero users. Zero demand. Zero reason.                                   |
| RAG over documents (standalone)   | Covered as part of S13 instead of its own dedicated session.            |
| Scheduled-jobs admin UI           | Jobs work; editing them is rare and CLI-reachable via psql.             |
| Transaction-tag editing UI        | Column exists (from 0002). Feature can land anytime without new UI.     |
| Weekly digest job                 | Monthly is enough. Weekly is noise.                                     |
| Coach-mode proactive prompts      | Over-engineered. One good scheduled job beats five mediocre ones.       |
| Mobile native app                 | PWA gives 95% of the value for 5% of the cost.                          |
| Full observability stack          | Prometheus/Grafana/Loki is overkill for 1 user. Minimal admin page enough. |

---

*Last updated: Session 8 kickoff — restructured handoff doc, roadmap
now includes guardrails (S14) and RAG expansion (S13). Next up: mobile-
first UI + PWA + voice input.*
