# FinTrack — Problems & Fixes

A short log of real bugs we hit and how we fixed them. Interview-friendly: each entry = one story.

**What goes in here:** bugs related to data, LLM/AI, databases, configuration gotchas. One-off stuff like typos or formatting doesn't need to go here.

**Format for each entry:**
- **What went wrong** (symptom)
- **Why** (root cause)
- **Fix** (what we changed)
- **Lesson** (one sentence you can say in an interview)

---

## 1. Budget warnings never fired — data was stored uppercase but queried lowercase

**What went wrong:** The app would log a ₹11,000 food expense against a ₹5,000 budget, but `check_budget_on_expense` would return `spent: 0, alert_level: "ok"`. The LLM happily replied "you're on track!" — it was lying.

**Why:** SQLAlchemy's `Enum` type stores the Python enum **name** (uppercase `FOOD`), not its **value** (lowercase `food`). Our queries used the lowercase value. Case-sensitive SQL comparison → zero rows matched → budget looked empty.

**Fix:** In every `models.py`, added `values_callable=lambda x: [e.value for e in x]` to the `SAEnum` column. Also one-shot migrated existing uppercase rows with `UPDATE ... SET category = LOWER(category)`.

**Lesson:** In an agentic AI app, the LLM confidently serves whatever data the tools give it. If the data is wrong, the AI's reply is a confident lie. Never trust intermediate data without observability (we saw the bug in `raw_results`, which is why we caught it in minutes).

---

## 2. Transaction dates always defaulted to NOW

**What went wrong:** User said *"I spent 400 on uber yesterday"* — got logged with today's timestamp. Backfilling real spending history was impossible.

**Why:** The `log_expense` tool schema had no date parameter. The LLM literally couldn't pass a date — the field didn't exist in the schema. Server defaulted `transaction_at = datetime.utcnow()`.

**Fix:** Added `transaction_date` (optional ISO `YYYY-MM-DD`) to the tool schema. Added a system-prompt rule: *"extract 'yesterday' / 'Nov 1' / '2 days ago' into ISO format, pass as `transaction_date`, omit if not mentioned."* Added `_parse_tx_date()` helper on the server to parse safely with fallback to now.

**Lesson:** The LLM is constrained by its tool schema. If a parameter isn't declared, it literally cannot send it — doesn't matter how smart the model is. Always ask: *"what inputs does the LLM need to solve this problem?"* and make sure every one of them is expressible.

---

## 3. Groq free tier 413: too many tokens per request

**What went wrong:** Heavy requests (like *"delete everything I logged today"*) failed with HTTP 413 — *"Request too large: Limit 8000, Requested 8216 tokens"*.

**Why:** Every `/chat` call sends: system prompt + all 30 tool schemas + up to 20 messages of conversation history + the new user message. With 20 messages of tool-call JSON, that easily hit 8000+ tokens. Groq free-tier TPM is strict.

**Fix (quick):** Reduced memory window from 20 → 10 messages in `memory.load_history()`. Cut ~30% off per-request tokens.

**Not yet fixed (future):** Truncate stored tool results in history (keep only `{"success": true, "id": "..."}`), or upgrade to Groq Dev Tier (120k TPM).

**Lesson:** LLM APIs have token-per-minute ceilings that aren't obvious until you hit them. Always know your per-request token budget. Treat it like RAM on an embedded device — not free.

---

## 4. Small LLM produced malformed JSON on tools with no parameters

**What went wrong:** HTTP 400 — *"Failed to parse tool call arguments: `{\" \"}`"*. The AI was trying to call `get_habit_status` (which has no required params) and emitting broken JSON instead of `{}`.

**Why:** `openai/gpt-oss-20b` is small (~20B params). On tool calls with zero required fields, it sometimes emits garbage JSON instead of an empty object. 13 of our 30 tools have no required params, so this triggered often.

**Fix:** Switched to `openai/gpt-oss-120b` via a single env var change (`AI_MODEL`). Same Groq free tier, 6× the parameters, zero malformed JSON since.

**Lesson:** Not every bug is in your code. Smaller LLMs fumble on edge cases bigger ones handle cleanly. Always make model choice an env var — never hardcode — so you can switch in 30 seconds when quality or availability changes.

---

## 5. Postgres on host grabbed port 5432 before Docker could

**What went wrong:** `docker compose up` crashed with *"port is already allocated"*.

**Why:** Homebrew's PostgreSQL was auto-starting on boot and owning host port 5432. Docker tried to bind the same port → conflict.

**Fix:** Changed port mapping in `docker-compose.yml` from `"5432:5432"` to `"5433:5432"`. Host (Mac) now reaches containerised Postgres at `localhost:5433`. Inter-container traffic still uses `postgres:5432` over the Docker network, unaffected.

**Lesson:** `lsof -i :<port>` is the fastest way to find "who owns this port" on Mac/Linux. Port mappings have two sides (`host:container`) — only the host side causes external conflicts.

---

---

## 6. Alembic's env.py tripped on asyncpg driver — "Can't load plugin"

**What went wrong:** First attempt to run `alembic upgrade head` in the new migrator container crashed with `NoSuchModuleError: Can't load plugin: sqlalchemy.dialects:postgresql.asyncpg`. The service's `DATABASE_URL` was `postgresql+asyncpg://...` — the async driver that every runtime service uses — and Alembic tried to use it too.

**Why:** Alembic's migration context is **synchronous by design** (migrations are short DDL transactions, async buys nothing). Our `DATABASE_URL` env var is the same string shared across all services, so it carries the `+asyncpg` driver suffix the runtime code expects. Alembic doesn't bundle asyncpg — and even if it did, it'd fail because the migration machinery wants sync semantics.

**Fix:** In `migrations/env.py`, strip the suffix at startup:

```python
_db_url = os.getenv("DATABASE_URL", "")
_db_url = _db_url.replace("postgresql+asyncpg://", "postgresql://")
config.set_main_option("sqlalchemy.url", _db_url)
```

Pair that with `psycopg2-binary` in the migrator's `requirements.txt` so the sync driver is actually installed. The runtime services keep using asyncpg untouched.

**Lesson:** One `DATABASE_URL` for the whole app sounds elegant until two consumers want it differently. The *honest* fix is to normalize at the edge — let both consumers read the same env var but transform it to what they need, instead of inventing a second env var. Keeps `.env.example` small and the deployment story simple.

---

## 7. Adopting Alembic on a live DB — `stamp` before `upgrade`

**What went wrong:** First run of `alembic upgrade head` against the existing DB immediately crashed with `DuplicateTable: relation "transactions" already exists`. The baseline migration tried to `CREATE TABLE transactions`, but the table had been there for weeks — it was built by `Base.metadata.create_all()` on each service's first boot.

**Why:** Alembic doesn't know anything existed before its first revision. On a fresh DB, `upgrade head` starts from `base` and builds everything up. On an *existing* DB, it still starts from `base` — which is wrong.

**Fix:** One-time `alembic stamp 0001_baseline` after introducing Alembic. This writes the row into `alembic_version` saying *"treat `0001_baseline` as already applied"* without running any SQL. Subsequent `alembic upgrade head` calls then only run migrations *after* the baseline (in our case, `0002_add_transaction_tags`), which is exactly right.

**Lesson:** Database migration tools assume they've been there since day one. When you retrofit them onto an existing schema, there's always a "tell the tool the current state is correct, trust me" step — in Alembic it's `stamp`, in Django it's `--fake`, in Flyway it's `baseline`. Don't skip it; you'll either crash on CREATE or, worse, wipe the DB trying to "reconcile."

---

## 🔭 Cross-cutting patterns I've internalized

- **Observability is 10× your debug speed.** Every bug above was debugged in minutes because I could see raw tool-call JSON, tail docker logs live, and query the DB directly. In agentic systems, honest intermediate data is non-negotiable.
- **Prefer "no surface area" to "validated surface area".** When possible, make the bad thing impossible instead of forbidden (e.g. remove `user_id` from LLM-visible schemas entirely instead of validating it).
- **Free tiers rotate — build the exit ramp early.** Groq moved Llama models to paid without warning. Our code was already provider-agnostic (`AI_BASE_URL`, `AI_MODEL` env vars), so we switched in 60 seconds.
- **Normalize at the edge, share the env.** One `DATABASE_URL` + per-consumer transforms beats proliferating env vars for every driver.

---

*This log is updated as new issues come up. Last entry: Alembic migrations (Session 6, Dec 2026).*

