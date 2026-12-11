"""Live status for the dashboard, and answering the bot's prompts."""
from fastapi import APIRouter

from jobbot.ai import llm
from jobbot.core import accounts, config, db, runtime
from jobbot.api.routes import extension
from jobbot.automation import remote_agent
from jobbot.api.state import app_state

router = APIRouter(prefix="/api", tags=["status"])


@router.get("/state")
def state():
    conn = db.connect()
    try:
        counts = db.counts(conn)
        applied = {"bot_today": db.applied_today(conn, by="bot"), "you_today": db.applied_today(conn, by="you"),
                   "bot_total": db.applied_total(conn, by="bot"), "you_total": db.applied_total(conn, by="you")}
        open_q = len(db.open_questions(conn))
        manual = conn.execute("SELECT COUNT(*) FROM jobs WHERE status='manual'").fetchone()[0]
        to_apply = db.to_apply_count(conn)
        ready = conn.execute("SELECT COUNT(*) FROM outreach WHERE status='ready'").fetchone()[0]
        from jobbot.api.routes.jobs import tab_counts
        tabs = tab_counts(conn)  # the numbers next to the Jobs tabs, counted the way each tab lists
    finally:
        conn.close()
    settings = config.load_settings()
    user = accounts.current_user.get()
    task_error = app_state["task_error"]
    app_state["task_error"] = None  # shown once: a page refresh does not bring an old error back
    return {
        "running": app_state["running"], "mode": app_state["mode"], "started_at": app_state["started_at"],
        "last_result": app_state["last_result"],
        "task": app_state["task"], "task_error": task_error,
        "log": runtime.log_for(user.id)[-300:],
        "user": user.public(),
        "counts": counts, "applied_today": applied["bot_today"], "applied": applied, "cap": config.daily_cap(settings),
        "open_questions": open_q, "manual_jobs": manual, "jobs_to_apply": to_apply, "job_tabs": tabs, "whatsapp_ready": ready, "llm_usage": llm.usage_summary(),
        "browser_task": app_state["browser_task"],
        "schedule": settings.get("schedule", {}),
        "hourly_check": config.hourly_check(settings),
        "auto_apply": config.auto_apply(settings), "remove_after_days": config.stale_days(settings),
        "server_mode": config.SERVER_MODE,
        "extension": extension.live_status(user.id) if extension.connected() else None,
        "photo_missing": config.profile_photo() is None,
        "gemini_key_bad": llm.key_bad(),
        "linkedin_limit": remote_agent.linkedin_limit_today(),
    }
