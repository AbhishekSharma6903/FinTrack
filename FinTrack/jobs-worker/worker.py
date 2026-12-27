"""
jobs-worker entry point.

Responsibilities:
  1. Seed the two built-in jobs (monthly_summary, sip_reminder) in
     `scheduled_jobs` if they don't already exist. Idempotent — reruns
     and redeploys don't duplicate.
  2. Register APScheduler triggers from the enabled rows in `scheduled_jobs`.
     Each trigger wraps the real job callable in a try/finally that writes
     a `job_runs` row with status (success / fallback / failed).
  3. Expose a tiny HTTP server on :8100 with one route:
        POST /trigger/{job_name}?user_id=X
     Used for demos and tests — fires the job immediately instead of
     waiting for the cron hit.

APScheduler choice: AsyncIOScheduler. Our jobs are all async (they query
Postgres, hit httpx, call OpenAI). A sync BackgroundScheduler would mean
`asyncio.run()` inside each job, which fragments the event loop — gross.

Single-worker note: we deliberately run ONE jobs-worker container. That
means no leader election, no distributed locking. If this ever needs to
scale horizontally we'd add a `jobs.coalesce=True` + an advisory Postgres
lock. Out of scope for a learning project.
"""

import asyncio
import os
import traceback
from datetime import datetime

from aiohttp import web
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from sqlalchemy import select, and_

from db import (
    SessionLocal, ScheduledJob, record_run_start, record_run_finish,
    upsert_job,
)
from jobs.monthly_summary import run_monthly_summary
from jobs.sip_reminder    import run_sip_reminder


# ── Static map: job name → (callable, default cron) ─────────────────────
_REGISTRY = {
    "monthly_summary": (run_monthly_summary, "0 9 1 * *"),   # 09:00 on the 1st
    "sip_reminder":    (run_sip_reminder,    "0 9 5 * *"),   # 09:00 on the 5th
}

# Multi-user auth is a separate session — for now jobs run against one user.
_DEFAULT_USER = os.getenv("JOBS_DEFAULT_USER_ID", "abhishek")


async def _run_job_with_tracking(job_row: ScheduledJob) -> None:
    """Wrapper every scheduled trigger goes through.

    Records one job_runs row with status=
      running  → set at start
      success  → job returned normally AND output.source != "fallback"
      fallback → job returned normally BUT used the deterministic path
      failed   → job raised; traceback is captured in output
    """
    fn, _cron = _REGISTRY[job_row.name]
    run = await record_run_start(job_row)

    try:
        output = await fn(job_row.user_id)
        status = "fallback" if (output or {}).get("source") == "fallback" else "success"
        await record_run_finish(run.id, status, output)
        print(f"[worker] {job_row.name} → {status}", flush=True)
    except Exception as e:  # noqa: BLE001
        tb = traceback.format_exc()
        await record_run_finish(run.id, "failed", {"error": str(e), "traceback": tb})
        print(f"[worker] {job_row.name} FAILED: {e}\n{tb}", flush=True)


async def _seed_builtin_jobs() -> None:
    """Idempotent: creates the two built-in jobs if they don't already exist."""
    for name, (_fn, cron) in _REGISTRY.items():
        await upsert_job(_DEFAULT_USER, name, cron)
    print(f"[worker] seeded {len(_REGISTRY)} built-in jobs for user={_DEFAULT_USER}",
          flush=True)


async def _load_enabled_jobs() -> list[ScheduledJob]:
    async with SessionLocal() as session:
        result = await session.execute(
            select(ScheduledJob).where(ScheduledJob.enabled.is_(True))
        )
        return list(result.scalars().all())


async def _register_triggers(scheduler: AsyncIOScheduler) -> None:
    """Pull enabled rows from scheduled_jobs, wire each into APScheduler."""
    rows = await _load_enabled_jobs()
    for row in rows:
        if row.name not in _REGISTRY:
            print(f"[worker] skipping unknown job: {row.name}", flush=True)
            continue
        # Capture `row` via default arg — Python late-binding safety.
        scheduler.add_job(
            lambda r=row: asyncio.create_task(_run_job_with_tracking(r)),
            trigger=CronTrigger.from_crontab(row.cron),
            id=f"{row.user_id}:{row.name}",
            replace_existing=True,
        )
        print(f"[worker] scheduled {row.name} (cron={row.cron}) for {row.user_id}",
              flush=True)


# ── Tiny HTTP server for manual triggers (demo + test) ──────────────────
# Internal port (8100) — NOT mapped to the host. The ai-gateway reaches
# it via the Docker network to implement `POST /admin/jobs/{name}/run`.

async def _handle_trigger(request: web.Request) -> web.Response:
    name = request.match_info["name"]
    user_id = request.query.get("user_id", _DEFAULT_USER)
    if name not in _REGISTRY:
        return web.json_response({"error": f"unknown job: {name}"}, status=404)

    async with SessionLocal() as session:
        result = await session.execute(
            select(ScheduledJob).where(and_(
                ScheduledJob.user_id == user_id,
                ScheduledJob.name    == name,
            ))
        )
        row = result.scalar_one_or_none()

    if row is None:
        return web.json_response(
            {"error": f"job '{name}' not configured for user '{user_id}'"},
            status=404,
        )

    # Fire-and-forget: HTTP returns immediately; the job runs in the
    # background and lands as a job_runs row + chat message.
    asyncio.create_task(_run_job_with_tracking(row))
    return web.json_response({"triggered": name, "user_id": user_id})


async def _handle_health(_req: web.Request) -> web.Response:
    return web.json_response({"status": "ok", "worker": "jobs"})


def _build_app() -> web.Application:
    app = web.Application()
    app.add_routes([
        web.post("/trigger/{name}", _handle_trigger),
        web.get("/health",           _handle_health),
    ])
    return app


async def main() -> None:
    print(f"[worker] starting at {datetime.utcnow().isoformat()}Z", flush=True)
    await _seed_builtin_jobs()

    scheduler = AsyncIOScheduler()
    scheduler.start()
    await _register_triggers(scheduler)
    print("[worker] scheduler running; pending runs:",
          [j.id for j in scheduler.get_jobs()], flush=True)

    # Internal HTTP server on :8100
    runner = web.AppRunner(_build_app())
    await runner.setup()
    site = web.TCPSite(runner, "0.0.0.0", 8100)
    await site.start()
    print("[worker] HTTP trigger API ready on :8100", flush=True)

    # Idle forever — scheduler + aiohttp runner hold the loop alive.
    while True:
        await asyncio.sleep(3600)


if __name__ == "__main__":
    asyncio.run(main())
