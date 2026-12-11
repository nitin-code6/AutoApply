"""Admin page for the owner: every account, its activity, and disable / stop / delete.

Shows only counts and yes/no setup flags. Keys, passwords, resumes and inboxes of other accounts are never read
into a response.
"""
import sqlite3
import time
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from jobbot.core import accounts, config, limits, runtime
from jobbot.api import state


def require_owner():
    user = accounts.current_user.get()
    if user is None or not user.is_owner:
        raise HTTPException(403, "Only the site owner can open the Admin page.")
    return user


router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_owner)])


def _activity(ws) -> dict:
    """Job and email counts from the account's own jobs database, opened read-only (never created here)."""
    week = [(date.today() - timedelta(days=i)).isoformat() for i in range(6, -1, -1)]  # the last 7 days, oldest first
    empty = {"jobs_found": 0, "applied": 0, "applied_by_bot": 0, "applied_today": 0, "emails_sent": 0,
             "last_applied_at": None, "days": [{"day": d, "ai_calls": 0, "applied": 0} for d in week]}
    path = ws / "data" / "jobs.db"
    if not path.exists():
        return empty
    conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True, timeout=5)
    try:
        q = lambda sql, *args: conn.execute(sql, args).fetchone()[0]
        out = {
            "jobs_found": q("SELECT COUNT(*) FROM jobs"),
            "applied": q("SELECT COUNT(*) FROM jobs WHERE status='applied'"),
            "applied_by_bot": q("SELECT COUNT(*) FROM jobs WHERE status='applied' AND applied_by='bot'"),
            "applied_today": q("SELECT COUNT(*) FROM jobs WHERE status='applied' AND date(applied_at)=?",
                               date.today().isoformat()),
            "last_applied_at": q("SELECT MAX(applied_at) FROM jobs WHERE status='applied'"),
        }
        try:
            out["emails_sent"] = q("SELECT COUNT(*) FROM outreach WHERE channel='email' AND status='sent'")
        except sqlite3.OperationalError:  # older database without the outreach table
            out["emails_sent"] = 0
        # Usage per day for the last 7 days: AI requests (every model) and applications sent by the bot
        applied = dict(conn.execute("SELECT date(applied_at), COUNT(*) FROM jobs WHERE status='applied' AND applied_by='bot' "
                                    "AND date(applied_at) >= ? GROUP BY date(applied_at)", (week[0],)).fetchall())
        try:
            ai = dict(conn.execute("SELECT day, SUM(calls) FROM llm_usage WHERE day >= ? GROUP BY day", (week[0],)).fetchall())
        except sqlite3.OperationalError:  # no AI request made yet
            ai = {}
        out["days"] = [{"day": d, "ai_calls": ai.get(d, 0), "applied": applied.get(d, 0)} for d in week]
        return out
    except sqlite3.Error:
        return empty
    finally:
        conn.close()


def _setup(ws, ext: dict) -> dict:
    """Yes/no only: is each service connected. The values themselves stay in the account's workspace.
    Gmail counts only when its login can send; the extension only once it has checked in from Chrome."""
    from jobbot.integrations import gmail
    with config.using_workspace(ws):
        provider = config.secret("LLM_PROVIDER", "gemini")
        ai = bool(config.secret("GROQ_API_KEY" if provider == "groq" else "GEMINI_API_KEY")) or provider == "ollama"
        return {"ai_key": ai, "gmail": gmail.can_send(),
                "extension": bool(config.secret("EXTENSION_KEY")) and ext["seen_seconds_ago"] is not None,
                "hunter": bool(config.secret("HUNTER_API_KEY"))}


def _iso(dt) -> str | None:
    return accounts._aware(dt).isoformat() if dt else None


def _row(user: accounts.User) -> dict:
    from jobbot.api.routes import extension
    ws = user.workspace()
    st = state.state_for(user.id)
    ext = extension.live_status(user.id)  # the extension in their Chrome: when it last checked in, its version
    activity = _activity(ws)
    seen = (datetime.now().astimezone() - timedelta(seconds=ext["seen_seconds_ago"])).isoformat() \
        if ext["seen_seconds_ago"] is not None else None
    applied = datetime.fromisoformat(activity["last_applied_at"]).astimezone().isoformat() \
        if activity["last_applied_at"] else None
    # Last active: the latest of signing in, an application, and the extension checking in.
    last_active = max((t for t in (_iso(user.last_login_at), applied, seen) if t),
                      key=lambda t: datetime.fromisoformat(t), default=None)
    return {
        "id": user.id, "email": user.email, "name": user.name, "is_owner": user.is_owner,
        "disabled": bool(user.disabled),
        "sign_in": "Google and password" if user.google_sub and user.password_hash
                   else "Google" if user.google_sub else "Password",
        "created_at": _iso(user.created_at), "last_login_at": _iso(user.last_login_at), "last_active_at": last_active,
        # Running: a search on this server, or Easy Apply in their Chrome (the extension says so when it checks in)
        "running": bool(st["running"]) or ext["running"], "mode": st["mode"] if st["running"] else "apply",
        "extension": {"seen_at": seen, "running": ext["running"], "version": ext["version"],
                      "outdated": ext["outdated"], "latest": ext["latest_version"]},
        "activity": activity, "setup": _setup(ws, ext),
        # daily limits: their own (None = the default) and the ones in force; the owner is never limited
        "limits": None if user.is_owner else {"own": limits.load()["users"].get(str(user.id), {}),
                                               "in_force": limits.for_user(user.id)},
    }


@router.get("/users")
def list_users():
    rows = [_row(u) for u in accounts.all_users()]
    totals = {
        "users": len(rows),
        # used in the last 7 days: signed in, applied, or the extension checked in
        "active": sum(bool(r["last_active_at"]) and datetime.fromisoformat(r["last_active_at"]).timestamp()
                      > time.time() - 7 * 86400 for r in rows),
        "running": sum(r["running"] for r in rows),
        "applied": sum(r["activity"]["applied"] for r in rows),
        "applied_today": sum(r["activity"]["applied_today"] for r in rows),
        "emails_sent": sum(r["activity"]["emails_sent"] for r in rows),
    }
    return {"users": rows, "totals": totals, "limits": limits.load()["default"]}


class Limits(BaseModel):
    ai_calls: int | None = Field(None, ge=0, le=100000)
    applications: int | None = Field(None, ge=0, le=1000)


@router.put("/limits")
def set_default_limits(body: Limits):
    """The daily limits for every account that has none of its own. 0 = no limit."""
    limits.set_default(body.model_dump(exclude_none=True))
    return limits.load()["default"]


@router.put("/users/{user_id}/limits")
def set_user_limits(user_id: int, body: Limits):
    """One account's own daily limits; a value left empty (null) goes back to the default."""
    user = _target(user_id)
    limits.set_user(user.id, body.model_dump())
    return limits.for_user(user.id)


def _target(user_id: int) -> accounts.User:
    user = accounts.get_user(user_id)
    if user is None:
        raise HTTPException(404, "No account with that id.")
    if user.is_owner:
        raise HTTPException(400, "This is the owner's account and cannot be changed here.")
    return user


def _stop(user: accounts.User):
    if state.state_for(user.id)["running"]:  # stops only that account's run
        runtime.stop_for(user.id).set()
    from jobbot.api.routes import extension
    extension.request_stop(user.id)  # and their extension, if it is applying


class Disable(BaseModel):
    disabled: bool


@router.post("/users/{user_id}/disable")
def set_disabled(user_id: int, body: Disable):
    user = _target(user_id)
    if body.disabled:
        _stop(user)
    accounts.update_user(user.id, disabled=body.disabled)
    return {"ok": True}


@router.post("/users/{user_id}/stop")
def stop_user(user_id: int):
    user = accounts.get_user(user_id)
    if user is None:
        raise HTTPException(404, "No account with that id.")
    _stop(user)
    return {"ok": True}


@router.delete("/users/{user_id}")
def remove_user(user_id: int):
    user = _target(user_id)
    if state.state_for(user.id)["running"]:
        _stop(user)
        raise HTTPException(409, "Their bot was running and is stopping now. Delete again in a few seconds.")
    accounts.delete_user(user.id)
    limits.set_user(user.id, dict.fromkeys(limits.KINDS))  # an id used again later starts on the default
    return {"ok": True}
