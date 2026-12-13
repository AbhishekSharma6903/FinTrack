from fastapi import FastAPI, Depends, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession
from contextlib import asynccontextmanager
from datetime import datetime, time
from typing import Optional
from database import init_db, get_db
from models import TransactionCreate
from tools import log_transaction, get_expenses, get_monthly_summary, delete_transaction


def _parse_tx_date(raw: Optional[str]) -> Optional[datetime]:
    """
    Parse the LLM-supplied `transaction_date` string into a datetime.

    Accepts ISO date (YYYY-MM-DD) OR full ISO datetime. If parsing fails or
    the input is missing/empty, return None — which causes TransactionCreate
    to fall back to the model's server-side default (now).

    We anchor bare dates at 12:00 (noon local) so a user who says "yesterday"
    gets a reasonable timestamp instead of midnight (which some reports treat
    as "day before yesterday" due to timezone edge cases).
    """
    if not raw or not isinstance(raw, str):
        return None
    try:
        # Try full ISO first (YYYY-MM-DDTHH:MM:SS...)
        return datetime.fromisoformat(raw.replace("Z", "+00:00"))
    except ValueError:
        pass
    try:
        # Fall back to date-only (YYYY-MM-DD) — anchor at noon
        d = datetime.strptime(raw, "%Y-%m-%d").date()
        return datetime.combine(d, time(12, 0, 0))
    except ValueError:
        return None   # Unparseable → let server default kick in


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    print("✅ expense-server ready — tables created")
    yield


app = FastAPI(
    title="FinTrack Expense MCP Server",
    version="1.0.0",
    lifespan=lifespan
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


# ─────────────────────────────────────────────────────────────────────────────
# MCP Protocol Endpoints
# ─────────────────────────────────────────────────────────────────────────────

@app.get("/mcp/tools")
async def list_tools():
    """
    MCP tool discovery endpoint.
    The ai-gateway calls this to know what tools this server exposes.
    Claude receives these definitions and decides when to call each one.
    """
    return {
        "tools": [
            {
                "name": "log_expense",
                "description": (
                    "Log a user's expense transaction. Use this when the user mentions "
                    "spending money, buying something, or paying for anything. "
                    "Automatically provides monthly context so you can give smart feedback."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "amount":         {"type": "number",  "description": "Amount spent in INR"},
                        "category":       {
                            "type": "string",
                            "enum": ["food", "transport", "shopping", "entertainment",
                                     "health", "utilities", "emi", "investment", "other"],
                            "description": "Expense category"
                        },
                        "description":    {"type": "string",  "description": "What was bought"},
                        "merchant":       {"type": "string",  "description": "Shop/app name if mentioned"},
                        "payment_method": {
                            "type": "string",
                            "enum": ["upi", "cash", "credit_card", "debit_card", "net_banking", "other"]
                        },
                        "transaction_date": {
                            "type": "string",
                            "description": "ISO date (YYYY-MM-DD) when the expense actually occurred. Extract from the user's message if they mention 'yesterday', 'Nov 1', 'last Sunday', etc. OMIT this field entirely if no date is mentioned — the server defaults to today."
                        },
                    },
                    "required": ["amount", "category"]
                }
            },
            {
                "name": "log_income",
                "description": (
                    "Log income received by the user — salary, freelance payment, "
                    "bonus, gift money, or any other inflow."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "amount":      {"type": "number", "description": "Amount received in INR"},
                        "category":    {
                            "type": "string",
                            "enum": ["salary", "freelance", "other"]
                        },
                        "description": {"type": "string", "description": "Source of income"},
                        "transaction_date": {
                            "type": "string",
                            "description": "ISO date (YYYY-MM-DD) when the income was received. Extract from the user's message if a date is mentioned. OMIT this field if not mentioned — defaults to today."
                        },
                    },
                    "required": ["amount", "category"]
                }
            },
            {
                "name": "get_expenses",
                "description": (
                    "Retrieve recent transactions for a user. Use when the user asks "
                    "about their spending history, wants to review expenses, or asks "
                    "'how much did I spend on X'."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "category": {"type": "string", "description": "Filter by category (optional)"},
                        "days":     {"type": "integer", "description": "How many days back (default 30)"},
                        "limit":    {"type": "integer", "description": "Max transactions to return"},
                    },
                    "required": []
                }
            },
            {
                "name": "get_monthly_summary",
                "description": (
                    "Get a full financial summary for the current month — income, "
                    "total spend, savings rate, breakdown by category. Use when user "
                    "asks for an overview or 'how am I doing this month'."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                    },
                    "required": []
                }
            },
            {
                "name": "delete_transaction",
                "description": (
                    "Permanently remove a single transaction (expense or income) by its ID. "
                    "Use this when the user says things like 'delete that', 'remove the last one', "
                    "'that was a mistake', 'I didn't actually spend that', or similar. "
                    "If you don't already have the transaction_id, FIRST call get_expenses to list "
                    "recent transactions, pick the one the user is referring to by context "
                    "(amount, description, time), then call delete_transaction with its id."
                ),
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "transaction_id": {"type": "string", "description": "UUID of the transaction to delete"},
                    },
                    "required": ["transaction_id"]
                }
            }
        ]
    }


@app.post("/mcp/execute")
async def execute_tool(payload: dict, db: AsyncSession = Depends(get_db)):
    """
    MCP tool execution endpoint.
    The ai-gateway calls this when Claude decides to use a tool.
    """
    tool_name = payload.get("tool")
    args      = payload.get("args", {})

    if tool_name == "log_expense":
        data = TransactionCreate(
            user_id        = args["user_id"],
            type           = "expense",
            amount         = args["amount"],
            category       = args["category"],
            description    = args.get("description"),
            merchant       = args.get("merchant"),
            payment_method = args.get("payment_method", "upi"),
            transaction_at = _parse_tx_date(args.get("transaction_date")),
        )
        return await log_transaction(data, db)

    elif tool_name == "log_income":
        data = TransactionCreate(
            user_id        = args["user_id"],
            type           = "income",
            amount         = args["amount"],
            category       = args["category"],
            description    = args.get("description"),
            transaction_at = _parse_tx_date(args.get("transaction_date")),
        )
        return await log_transaction(data, db)

    elif tool_name == "get_expenses":
        return await get_expenses(
            user_id  = args["user_id"],
            db       = db,
            category = args.get("category"),
            days     = args.get("days", 30),
            limit    = args.get("limit", 20),
        )

    elif tool_name == "get_monthly_summary":
        return await get_monthly_summary(args["user_id"], db)

    elif tool_name == "delete_transaction":
        return await delete_transaction(
            transaction_id = args["transaction_id"],
            user_id        = args["user_id"],
            db             = db,
        )

    else:
        raise HTTPException(status_code=404, detail=f"Tool '{tool_name}' not found")


@app.get("/health")
async def health():
    return {"status": "ok", "server": "expense-server"}