from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from contextlib import asynccontextmanager
from openai import OpenAI, APIStatusError
from db_transactions import update_transaction, delete_transaction_by_id
import json
import os
from mcp_client import MCPClient
import memory

# ── Provider config from .env ──────────────────────────────────────────────────
# Switch providers by changing these three env vars — no code changes needed.
#
# Groq (recommended, free tier, no credit card):
#   AI_BASE_URL=https://api.groq.com/openai/v1
#   AI_API_KEY=gsk_...
#   AI_MODEL=llama-3.3-70b-versatile
#
# Ollama (local, fully offline, zero cost):
#   AI_BASE_URL=http://host.docker.internal:11434/v1
#   AI_API_KEY=ollama
#   AI_MODEL=llama3.2
#
# Gemini (via OpenAI-compatible endpoint):
#   AI_BASE_URL=https://generativelanguage.googleapis.com/v1beta/openai/
#   AI_API_KEY=AIza...
#   AI_MODEL=gemini-2.0-flash

AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.groq.com/openai/v1")
AI_API_KEY  = os.getenv("AI_API_KEY",  "")
AI_MODEL    = os.getenv("AI_MODEL",    "llama-3.3-70b-versatile")

mcp = MCPClient()

# Tool cache — discovered once at startup, reused for every request.
_cached_tools: list[dict] = []


@asynccontextmanager
async def lifespan(app: FastAPI):
    global _cached_tools
    await memory.init_memory_db()
    _cached_tools = await mcp.discover_tools()
    print(f"✅ ai-gateway ready — {len(_cached_tools)} tools cached | model: {AI_MODEL} | memory: on")
    yield


app = FastAPI(title="FinTrack AI Gateway", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── Static UI ─────────────────────────────────────────────────────────────────
# Mount the ./static folder (contains index.html) so any additional assets
# (e.g. favicon, future CSS/JS files) are served too. The root route "/"
# returns index.html directly — this is the FinTrack web UI.

_STATIC_DIR = os.path.join(os.path.dirname(__file__), "static")
if os.path.isdir(_STATIC_DIR):
    app.mount("/static", StaticFiles(directory=_STATIC_DIR), name="static")


@app.get("/", include_in_schema=False)
async def root():
    """Serve the FinTrack web UI."""
    index_path = os.path.join(_STATIC_DIR, "index.html")
    if os.path.isfile(index_path):
        return FileResponse(index_path)
    raise HTTPException(status_code=404, detail="UI not found")


class ChatRequest(BaseModel):
    message: str
    user_id: str
    history: list = []   # previous turns for multi-turn conversations
    # api_key removed — provider key now lives in .env, not per-request


class ChatResponse(BaseModel):
    reply:       str
    tools_used:  list[str]
    raw_results: list


SYSTEM_PROMPT = """You are FinTrack, a smart personal finance assistant for young Indians
who just started earning. You help them log expenses, track income, manage budgets,
build good financial habits, and achieve savings goals.

Be conversational, warm, and practical. Use ₹ for currency. When someone logs an expense,
give them useful context — are they on track? Should they be concerned? Any quick tip?

You have access to tools to log and retrieve financial data. Always use the appropriate
tool when the user mentions money, spending, income, goals, or wants to see their data.

TOOL USAGE RULES — follow these exactly:

1. user_id: NEVER ask the user for their user_id. It is always already known and will be
   automatically injected into every tool call. Just call the tool directly.

2. Budget check: After EVERY call to log_expense, ALWAYS call check_budget_on_expense
   with the same category. Use alert_level to shape reply tone:
     ok       → just confirm the expense, no budget mention needed
     warning  → mention % used, show ₹ remaining and days left
     danger   → stronger tone, show exact daily allowance left
     exceeded → tell them clearly they've gone over, suggest how to recover

3. Goal + spend connection: After log_expense, also call get_habit_status if the user
   has habit goals. If check_budget_on_expense or get_habit_status shows warning/danger/
   exceeded, proactively connect it to their goals — suggest where they can cut spending
   to hit their savings target faster.

4. Goal creation: When user expresses any financial intention ("I want to save X",
   "I want to cut down on Y", "I'm saving for Z"), immediately call create_goal.
   Do not ask clarifying questions first — create the goal with reasonable defaults.

5. Memory: You have access to the user's prior conversation (last ~10 messages are
   loaded automatically). Use it to follow up naturally ("and the uber too" refers
   to the previous expense they were logging), remember commitments ("you said last
   week you'd cut back on food"), and avoid re-asking info already discussed.

6. Dates: When logging an expense or income, look for DATE context in the user's
   message ("yesterday", "last Monday", "Nov 1", "on the 3rd", "2 days ago"). If
   found, convert it to ISO format (YYYY-MM-DD) and pass as `transaction_date`.
   If no date is mentioned, OMIT the field entirely — do NOT guess. The server
   will default to today only when the field is absent.

7. Descriptions: Always write a SPECIFIC description — e.g. "Zomato dinner",
   "Uber to office", "grocery run at DMart". Avoid lazy single-word descriptions
   like "food" or "transport" (those are already captured by `category`). If the
   user doesn't name a merchant or item, infer the most likely one or write a
   short phrase like "unspecified food expense".

Keep responses concise. No bullet-point overload. Talk like a knowledgeable friend,
not a financial textbook."""


def _mcp_tools_to_openai(tools: list[dict]) -> list[dict]:
    """
    Converts MCP tool definitions to OpenAI function-calling format.

    MCP format (what our servers return):
      { "name": "log_expense", "description": "...", "input_schema": { ...JSON Schema... } }

    OpenAI format (what the SDK expects):
      { "type": "function", "function": { "name": "...", "description": "...", "parameters": { ...JSON Schema... } } }

    The conversion is trivial — just rename input_schema → parameters and wrap it.
    This is dramatically simpler than the old Gemini converter because OpenAI's format
    IS JSON Schema, which is exactly what our MCP servers already return.
    """
    return [
        {
            "type": "function",
            "function": {
                "name":        tool["name"],
                "description": tool.get("description", ""),
                "parameters":  tool.get("input_schema", {"type": "object", "properties": {}}),
            }
        }
        for tool in tools
    ]


@app.post("/chat", response_model=ChatResponse)
async def chat(req: ChatRequest):
    if not _cached_tools:
        raise HTTPException(status_code=503, detail="No MCP servers reachable")

    if not AI_API_KEY:
        raise HTTPException(status_code=500, detail="AI_API_KEY not set in environment. Check your .env file.")

    # One client instance per request — stateless, thread-safe.
    # base_url switches the provider: Groq, Ollama, Gemini, or any OpenAI-compatible API.
    client = OpenAI(base_url=AI_BASE_URL, api_key=AI_API_KEY)
    openai_tools = _mcp_tools_to_openai(_cached_tools)

    tools_used  = []
    raw_results = []

    # Build message list: system prompt + prior conversation + new user message.
    # Memory loading: if the client sent an explicit history, trust it (stateless mode).
    # Otherwise auto-load the last 20 messages from Postgres (stateful mode).
    messages = [{"role": "system", "content": SYSTEM_PROMPT}]

    if req.history:
        # Caller supplied history — use it verbatim (back-compat / testing mode)
        for msg in req.history:
            if isinstance(msg.get("content"), str):
                role = "assistant" if msg["role"] == "assistant" else "user"
                messages.append({"role": role, "content": msg["content"]})
    else:
        # Auto-load from DB (conversational mode)
        past = await memory.load_history(req.user_id, limit=10)
        messages.extend(past)
        print(f"🧠 Loaded {len(past)} prior messages for user {req.user_id}")

    # Add the current user message AND persist it to memory
    user_msg = {"role": "user", "content": req.message}
    messages.append(user_msg)
    await memory.save_message(req.user_id, user_msg)

    # ── Agentic tool loop ──────────────────────────────────────────────────────
    # The model may call multiple tools before giving a final text reply.
    # Each iteration: call model → if tool_calls → execute → append results → repeat.
    # Loop ends when finish_reason == "stop" (model is done with tool calls).

    while True:
        try:
            response = client.chat.completions.create(
                model       = AI_MODEL,
                messages    = messages,
                tools       = openai_tools,
                tool_choice = "auto",   # model decides when to use tools vs reply directly
            )
        except APIStatusError as e:
            status = e.status_code or 500
            if status == 429:
                raise HTTPException(status_code=429, detail=f"Rate limit hit on {AI_MODEL}. Wait a moment and retry.")
            elif status in (401, 403):
                raise HTTPException(status_code=status, detail="AI provider rejected the API key. Check AI_API_KEY in your .env.")
            else:
                raise HTTPException(status_code=status, detail=f"AI provider error: {e.message}")

        choice      = response.choices[0]
        finish      = choice.finish_reason
        print(f"📨 finish_reason: {finish} | model: {AI_MODEL}")

        # "stop" means the model produced a final text reply — return it
        if finish == "stop" or not choice.message.tool_calls:
            final_text = choice.message.content or "I processed your request."
            # Persist the assistant's final reply to memory
            await memory.save_message(req.user_id, {
                "role":    "assistant",
                "content": final_text,
            })
            return ChatResponse(
                reply       = final_text,
                tools_used  = tools_used,
                raw_results = raw_results,
            )

        # "tool_calls" means the model wants to call one or more tools
        # Step 1: add the assistant's tool-call message to history AND persist it
        messages.append(choice.message)   # this is an assistant message with tool_calls attached
        await memory.save_message(req.user_id, {
            "role":       "assistant",
            "content":    choice.message.content,       # usually None when tool_calls present
            "tool_calls": choice.message.tool_calls,    # SDK objects — memory.py normalizes to JSON
        })

        # Step 2: execute each tool and collect results
        for tc in choice.message.tool_calls:
            tool_name = tc.function.name
            tool_args = json.loads(tc.function.arguments)

            # Always inject user_id server-side — never trust what the model sends
            tool_args["user_id"] = req.user_id

            print(f"🔧 Calling tool: {tool_name} with {tool_args}")
            result = await mcp.execute_tool(tool_name, tool_args)

            tools_used.append(tool_name)
            raw_results.append(result)

            # Step 3: append each tool result as a "tool" role message AND persist it
            tool_msg = {
                "role":         "tool",
                "tool_call_id": tc.id,
                "content":      json.dumps(result),
            }
            messages.append(tool_msg)
            await memory.save_message(req.user_id, tool_msg)

        # Loop back — model will now reason about the tool results and either
        # call more tools or produce a final text reply


@app.get("/conversations/{user_id}")
async def get_conversations(user_id: str, limit: int = 500):
    """
    Return the full chat history for a user, ordered chronologically.
    Response shape is intended for UI consumption (has IDs + timestamps).
    """
    history = await memory.get_full_history(user_id, limit=limit)
    return {
        "user_id":       user_id,
        "message_count": len(history),
        "messages":      history,
    }


@app.delete("/conversations/{user_id}")
async def delete_conversations(user_id: str):
    """
    Wipe all stored conversation history for a user — "start fresh" button.
    Does NOT touch transactions / budgets / goals, only the chat log.
    """
    deleted = await memory.clear_history(user_id)
    return {
        "user_id": user_id,
        "deleted": deleted,
        "message": f"Cleared {deleted} message(s) from conversation history.",
    }


# ── Direct REST endpoints for the UI (not MCP tools) ───────────────────────
# These bypass the LLM and talk to Postgres directly via db_transactions.py.
# The UI uses them for the Transactions page and the month-summary badge.

from db_transactions import list_transactions, month_summary


@app.get("/transactions/{user_id}")
async def get_transactions(
    user_id: str,
    month: str | None = None,
    category: str | None = None,
    limit: int = 500,
):
    """
    List a user's transactions.
      ?month=YYYY-MM  — filter to a specific month (default: all)
      ?category=food  — filter to a single category
      ?limit=500      — cap results (default 500)
    """
    rows = await list_transactions(user_id, month=month, category=category, limit=limit)
    return {
        "user_id": user_id,
        "count":   len(rows),
        "filters": {"month": month, "category": category, "limit": limit},
        "transactions": rows,
    }


@app.get("/summary/{user_id}")
async def get_summary(user_id: str, month: str | None = None):
    """
    Month-level aggregates: income, expense, saved, savings_rate, by_category.
      ?month=YYYY-MM  — defaults to current month if omitted
    """
    return await month_summary(user_id, month=month)
from db_transactions import update_transaction, delete_transaction_by_id


class TransactionUpdate(BaseModel):
    """Body for PATCH /transactions/{id}. All fields optional."""
    amount:         float | None = None
    category:       str | None = None
    description:    str | None = None
    merchant:       str | None = None
    payment_method: str | None = None
    notes:          str | None = None
    transaction_at: str | None = None   # ISO date or datetime


@app.patch("/transactions/{transaction_id}")
async def patch_transaction(
    transaction_id: str,
    user_id: str,
    body: TransactionUpdate,
):
    """
    Update one or more fields of a transaction.
      ?user_id=X   — must match the transaction's owner (authz check)
    """
    # Pydantic → dict, dropping unset fields so we only patch what the client sent.
    # Without exclude_unset=True we'd overwrite every field to None on partial updates.
    updates = body.model_dump(exclude_unset=True)
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    result = await update_transaction(transaction_id, user_id, updates)
    if result is None:
        raise HTTPException(
            status_code=404,
            detail="Transaction not found or not owned by this user"
        )
    return {"success": True, "transaction": result}


@app.delete("/transactions/{transaction_id}", status_code=204)
async def delete_transaction_endpoint(transaction_id: str, user_id: str):
    """
    Delete a transaction by ID.
      ?user_id=X   — must match the transaction's owner (authz check)
    Returns 204 No Content on success (no body).
    """
    ok = await delete_transaction_by_id(transaction_id, user_id)
    if not ok:
        raise HTTPException(
            status_code=404,
            detail="Transaction not found or not owned by this user"
        )
    # Returning None → FastAPI sends empty body with the 204 status set above.
    return None

# ── Admin: reset-month kill switch ─────────────────────────────────────────
# Destructive endpoint that wipes a user's transactions for one month PLUS
# their entire chat history. Guarded by requiring a typed confirmation token
# in the body — makes accidental calls (via UI misclicks or stray curls)
# much harder. The real UI (Phase 5) will add a modal with "type DELETE".

from db_transactions import reset_month


class ResetMonthRequest(BaseModel):
    user_id: str
    month:   str        # "YYYY-MM"
    confirm: str        # must equal exactly "RESET"


@app.post("/admin/reset-month")
async def admin_reset_month(body: ResetMonthRequest):
    """
    Wipe transactions for {user_id, month} AND all chat history for user.
    Requires `confirm: "RESET"` in body as a safety interlock.
    Budgets, goals, holdings, SIPs are NOT touched (span months).
    """
    if body.confirm != "RESET":
        raise HTTPException(
            status_code=400,
            detail='Missing or wrong confirm token (must be "RESET")',
        )

    result = await reset_month(body.user_id, body.month)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=result.get("error", "Reset failed"))

    return result













# ── Jobs read API + admin trigger (Session 7) ──────────────────────────────
# The jobs-worker service owns writes; the gateway owns UI-facing reads.
# `/admin/jobs/{name}/run` forwards to the worker's internal :8100 trigger.

from db_jobs import list_jobs as _list_jobs, list_runs as _list_runs, trigger_job as _trigger_job


@app.get("/jobs/{user_id}")
async def get_jobs(user_id: str):
    """List all scheduled jobs for the user (whether enabled or not)."""
    return {"user_id": user_id, "jobs": await _list_jobs(user_id)}


@app.get("/jobs/{user_id}/runs")
async def get_job_runs(user_id: str, limit: int = 20):
    """
    Last N job_runs (newest first). The Insights page shows the top 3.
    Each row includes status (success / fallback / failed / running) and
    the job's output JSON — enough for a compact activity feed.
    """
    return {"user_id": user_id, "runs": await _list_runs(user_id, limit=limit)}


@app.post("/admin/jobs/{job_name}/run")
async def admin_trigger_job(job_name: str, user_id: str):
    """
    Fire a job immediately (bypass the cron). Returns as soon as the worker
    has accepted the request — the actual work happens async. Check
    GET /jobs/{user_id}/runs after a moment to see the row appear.

    No auth: this is a dev-time endpoint. When auth lands in a later
    session, this gets a decorator that requires an admin role.
    """
    try:
        res = await _trigger_job(job_name, user_id)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Worker unreachable: {e}")
    return res


@app.get("/health")
async def health():
    global _cached_tools
    # Re-discover if cache is empty (e.g. servers came up after gateway started)
    if not _cached_tools:
        _cached_tools = await mcp.discover_tools()
    return {
        "status":      "ok",
        "tools_count": len(_cached_tools),
        "tools":       [t["name"] for t in _cached_tools],
        "model":       AI_MODEL,
        "provider":    AI_BASE_URL,
        "memory":      "enabled",
    }
