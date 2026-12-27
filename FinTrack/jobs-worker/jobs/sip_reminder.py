"""
Job: sip_reminder
Runs on the 5th of each month at 09:00 local.

Checks whether an `investment`-category transaction (SIP) was logged in
the last 7 days. If not, writes a nudge into the chat so the user is
reminded to log their monthly SIP.

Same LLM-first + deterministic-fallback pattern as monthly_summary.
"""

import os
from datetime import datetime, timedelta

from sqlalchemy import select, and_, func
from openai import OpenAI

from db import SessionLocal, append_assistant_message


AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.groq.com/openai/v1")
AI_API_KEY  = os.getenv("AI_API_KEY",  "")
AI_MODEL    = os.getenv("AI_MODEL",    "openai/gpt-oss-120b")

# We don't want to pull in expense-server's models here (cross-service import
# is fragile in Docker builds), so we reach into the `transactions` table via
# a raw SQL check — all we need is a COUNT.
from sqlalchemy import text


async def _recent_sip_count(user_id: str, days: int = 7) -> int:
    """Count investment-category transactions in the last `days` days."""
    since = datetime.utcnow() - timedelta(days=days)
    async with SessionLocal() as session:
        result = await session.execute(
            text("""
                SELECT COUNT(*) FROM transactions
                WHERE user_id = :uid
                  AND category = 'investment'
                  AND transaction_at >= :since
            """),
            {"uid": user_id, "since": since},
        )
        return int(result.scalar() or 0)


def _deterministic_nudge() -> str:
    return (
        "**📬 Monthly SIP check-in**\n\n"
        "Looks like no SIP has been logged in the past week. "
        "If you've already invested this month, log it with:\n\n"
        "> _\"I invested ₹5000 in Nifty 50 index fund today\"_\n\n"
        "Consistency compounds — keep the streak going."
    )


def _llm_nudge() -> str:
    """Ask the LLM for a warmer, more varied message. Raises on failure."""
    if not AI_API_KEY:
        raise RuntimeError("AI_API_KEY not set")

    client = OpenAI(base_url=AI_BASE_URL, api_key=AI_API_KEY)
    system = (
        "You are FinTrack, a warm Indian-English personal-finance assistant. "
        "Write a brief, encouraging reminder (under 60 words) nudging the user "
        "to log their monthly SIP contribution. Mention that consistency "
        "matters. Use Markdown. Use ₹ for currency. End with a one-line "
        "example of what the user could type to log it."
    )
    resp = client.chat.completions.create(
        model=AI_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": "Write the reminder now."},
        ],
        temperature=0.7,
        max_tokens=200,
    )
    text_out = (resp.choices[0].message.content or "").strip()
    if not text_out:
        raise RuntimeError("LLM returned empty content")
    return text_out


async def run_sip_reminder(user_id: str) -> dict:
    """
    If the user has logged ANY investment txn in the last 7 days, this is
    a no-op — the job_run still records what it found, so you can see
    "skipped" in the Insights activity feed.
    """
    recent = await _recent_sip_count(user_id)
    if recent > 0:
        return {"skipped": True, "reason": f"found {recent} recent SIP txn(s)"}

    source = "llm"
    try:
        message = _llm_nudge()
    except Exception as e:   # noqa: BLE001
        print(f"[sip_reminder] LLM failed: {type(e).__name__}: {e}", flush=True)
        message = _deterministic_nudge()
        source = "fallback"

    await append_assistant_message(user_id, message)
    return {"skipped": False, "source": source, "message": message}
