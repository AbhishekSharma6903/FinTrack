"""
Job: monthly_summary
Runs 1st of every month at 09:00 local.

Fetches last month's summary from the gateway, then generates a friendly
recap in two possible ways:

  1. LLM-first (preferred). Calls Groq (or whatever AI_BASE_URL points at)
     with a short prompt. On-brand voice, feels "alive."
  2. Deterministic fallback. If the LLM call fails for ANY reason — rate
     limit, 5xx, network blip, missing API key — we format the same data
     with a hardcoded template. The user still sees a recap; the system
     still succeeds; the only tell is `status='fallback'` on the job_run
     row so we have observability on how often the LLM was unavailable.

Output always lands as an assistant message in the `conversations` table.
"""

import os
from datetime import date
from typing import Optional

import httpx
from openai import OpenAI, APIStatusError

from db import append_assistant_message


GATEWAY_URL = os.getenv("GATEWAY_URL", "http://ai-gateway:8000")
AI_BASE_URL = os.getenv("AI_BASE_URL", "https://api.groq.com/openai/v1")
AI_API_KEY  = os.getenv("AI_API_KEY",  "")
AI_MODEL    = os.getenv("AI_MODEL",    "openai/gpt-oss-120b")


def _last_month_str(today: Optional[date] = None) -> str:
    """Return YYYY-MM for the month BEFORE today. Jan → previous Dec."""
    today = today or date.today()
    if today.month == 1:
        return f"{today.year - 1}-12"
    return f"{today.year}-{today.month - 1:02d}"


def _fmt_money(n: float) -> str:
    """Format with commas. Not strict Indian numbering (1,00,000) because
    the gap isn't worth a locale dep; Python's thousands separator is close
    enough for a monthly recap."""
    try:
        return f"{int(round(n)):,}"
    except Exception:
        return str(n)


def _deterministic_recap(summary: dict) -> str:
    """Boringly reliable template. Always produces something sensible.

    Edge cases:
      - zero income    → skip savings-rate line
      - zero expense   → celebratory nudge
      - no categories  → skip breakdown
    """
    month   = summary.get("month", "last month")
    income  = summary.get("income",  0) or 0
    expense = summary.get("expense", 0) or 0
    saved   = summary.get("saved",   0) or 0
    rate    = summary.get("savings_rate", 0) or 0
    by_cat  = summary.get("by_category", {}) or {}

    lines = [f"**Your {month} recap**", ""]

    if income > 0 and expense > 0:
        lines.append(
            f"You brought in ₹{_fmt_money(income)}, spent ₹{_fmt_money(expense)}, "
            f"and ended the month with **₹{_fmt_money(saved)} saved** "
            f"({rate:.0f}% savings rate)."
        )
    elif expense > 0:
        lines.append(f"No income logged for {month}, but you spent ₹{_fmt_money(expense)}.")
    elif income > 0:
        lines.append(f"You brought in ₹{_fmt_money(income)} and kept your spend at zero. 🎉")
    else:
        lines.append(f"No activity logged for {month}.")

    if by_cat:
        top = sorted(by_cat.items(), key=lambda kv: kv[1], reverse=True)[:3]
        lines += ["", "**Where it went:**"]
        lines += [f"- {cat}: ₹{_fmt_money(amt)}" for cat, amt in top]

    lines += ["", "Open the Insights tab for the full breakdown."]
    return "\n".join(lines)


async def _llm_recap(summary: dict) -> str:
    """Ask the LLM to compose the recap. Raises on any failure so the
    caller can fall back to _deterministic_recap().

    Kept short — a 1-paragraph prompt with the raw summary dict. We don't
    use tool-calls here; this is a pure chat completion."""
    if not AI_API_KEY:
        raise RuntimeError("AI_API_KEY not set — cannot call LLM")

    client = OpenAI(base_url=AI_BASE_URL, api_key=AI_API_KEY)
    system = (
        "You are FinTrack, a warm Indian-English personal-finance assistant. "
        "Write a short, friendly monthly recap based on the JSON below. "
        "Use Markdown (bold, bullets). Use ₹ for currency. Keep it under "
        "150 words. End with one actionable tip for next month."
    )
    user = (
        f"Here is the user's monthly summary:\n\n{summary}\n\n"
        f"Write the recap now."
    )
    resp = client.chat.completions.create(
        model=AI_MODEL,
        messages=[
            {"role": "system", "content": system},
            {"role": "user",   "content": user},
        ],
        temperature=0.6,
        max_tokens=400,
    )
    text = (resp.choices[0].message.content or "").strip()
    if not text:
        raise RuntimeError("LLM returned empty content")
    return text


async def run_monthly_summary(user_id: str) -> dict:
    """
    Main entry. Returns an output dict for the job_runs row:
      { "summary": {...}, "message": "...", "source": "llm" | "fallback" }

    The LLM path is tried first; any exception falls through to the
    deterministic path. We never raise — the job is "successful" as long
    as SOMETHING got written to the chat. The `status` column distinguishes
    "success" (LLM worked) from "fallback" (template saved us) so you can
    tell at a glance how reliable the LLM has been.
    """
    month = _last_month_str()

    # Fetch last month's numbers from the gateway (same Docker network).
    async with httpx.AsyncClient(timeout=10) as http:
        r = await http.get(f"{GATEWAY_URL}/summary/{user_id}?month={month}")
        r.raise_for_status()
        summary = r.json()

    source = "llm"
    try:
        message = await _llm_recap(summary)
    except (APIStatusError, Exception) as e:   # noqa: BLE001 — intentional broad catch
        print(f"[monthly_summary] LLM failed: {type(e).__name__}: {e}", flush=True)
        message = _deterministic_recap(summary)
        source = "fallback"

    await append_assistant_message(user_id, message)

    return {"summary": summary, "message": message, "source": source, "month": month}
