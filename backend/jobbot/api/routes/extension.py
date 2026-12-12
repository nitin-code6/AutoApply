"""The Chrome extension's API: it takes the queued Easy Apply jobs and applies in the user's own Chrome, with their
own LinkedIn login. /api/ext/connect (from the Setup page) makes the extension's key; every other /api/ext/ route
signs in with that key (see security.extension_from_scope)."""
import base64
import contextlib
import mimetypes
import threading
import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from jobbot import pipeline
from jobbot.ai import llm, resume_parser
from jobbot.api import security
from jobbot.automation import remote_agent
from jobbot.core import accounts, config, db, limits, linkedin_notice, runtime

router = APIRouter(prefix="/api/ext", tags=["extension"])


def connected() -> bool:
    """True once the user connected the Chrome extension: Easy Apply then runs there, not in this server's browser."""
    return bool(config.secret("EXTENSION_KEY"))


# ---------- the Dashboard and the extension work together ----------
# The extension checks in every minute (and whenever its status changes). The Dashboard shows what it is doing, and
# Start / Stop on the Dashboard reach it on its next check-in.

_live: dict[int, dict] = {}
_live_lock = threading.Lock()


AFTER_STOP = 60 * 60  # Stop holds this long before the extension may start by itself again (Start works at once)
AUTO_EVERY = 20 * 60  # with daily runs on, look for waiting jobs at most this often


def _entry(user_id: int) -> dict:
    return _live.setdefault(user_id, {"seen": 0.0, "running": False, "status": "", "start": False, "stop": False,
                                      "auto_at": 0.0, "version": ""})


def latest_version() -> str:
    """The extension version in this AutoApply's extension folder (what Setup hands out)."""
    import json
    try:
        return json.loads((config.PROJECT / "extension" / "manifest.json").read_text(encoding="utf-8"))["version"]
    except (OSError, ValueError, KeyError):
        return ""


def _older(have: str, latest: str) -> bool:
    """True when Chrome runs an older copy of the extension (one too old to say its version counts as older)."""
    def parts(v):
        return tuple(int(x) for x in v.split(".") if x.isdigit())
    return bool(latest) and parts(have) < parts(latest)


def _auto_start_due(e: dict) -> bool:
    """With daily runs or hourly checks on, Easy Apply runs by itself whenever Chrome is open and jobs are
    waiting within today's limit; no Dashboard needed."""
    if time.time() - e["auto_at"] < AUTO_EVERY or time.time() < e.get("quiet_until", 0):
        return False
    e["auto_at"] = time.time()
    settings = config.load_settings()
    if not (settings.get("schedule", {}).get("enabled") or config.hourly_check(settings)) or not config.auto_apply(settings):
        return False
    conn = db.connect()
    try:
        if db.applied_today(conn, by="bot") >= config.daily_cap(settings) or remote_agent.linkedin_limit_today():
            return False
        ai_limit = limits.current()["ai_calls"]
        if ai_limit and db.llm_calls_total_today(conn) >= ai_limit:
            return False
        return bool(db.to_apply(conn, settings["min_match_score"], settings["max_retries_per_job"], 1, True))
    finally:
        conn.close()


def request_start(user_id: int):
    """Easy Apply should start now (Start on the Dashboard, or a scheduled run that finished searching)."""
    with _live_lock:
        e = _entry(user_id)
        e["start"], e["stop"] = True, False


def look_now(user_id: int):
    """An hourly check just finished: look for waiting jobs at the next check-in instead of in up to 20 minutes."""
    with _live_lock:
        _entry(user_id)["auto_at"] = 0


def request_stop(user_id: int):
    with _live_lock:
        e = _entry(user_id)
        e["start"], e["stop"] = False, True
        e["quiet_until"] = time.time() + AFTER_STOP


def live_status(user_id: int) -> dict:
    """{"seen_seconds_ago": n or None, "running": bool, "status": str} for the Dashboard."""
    with _live_lock:
        e = dict(_entry(user_id))
    latest = latest_version()
    return {"seen_seconds_ago": int(time.time() - e["seen"]) if e["seen"] else None,
            "running": e["running"] and time.time() - e["seen"] < 150, "status": e["status"],
            "start_pending": e["start"], "version": e["version"], "latest_version": latest,
            "outdated": bool(e["seen"]) and _older(e["version"], latest)}


@contextlib.contextmanager
def _user_log():
    """Lines printed while handling the extension go to the user's own Activity log."""
    user = accounts.current_user.get()
    token = runtime.current_owner.set(user.id)
    try:
        yield user
    finally:
        runtime.current_owner.reset(token)


# ---------- from the Setup page (signed in with the site's cookie) ----------

@router.post("/connect")
def connect():
    """A new key for the extension, shown once. Any older key stops working."""
    return {"key": security.extension_token(accounts.current_user.get())}


@router.delete("/connect")
def disconnect():
    config.set_env({"EXTENSION_KEY": "", "EXTENSION_SEEN": ""})
    return {"ok": True}


# ---------- from the extension ----------

@router.get("/me")
def me():
    if not config.secret("EXTENSION_SEEN"):  # first call with this key: Setup now shows "Connected"
        config.set_env({"EXTENSION_SEEN": "1"})
    settings = config.load_settings()
    conn = db.connect()
    try:
        cap = config.daily_cap(settings)
        done = db.applied_today(conn, by="bot")
        queued = len(db.to_apply(conn, settings["min_match_score"], settings["max_retries_per_job"], 500, True))
        recent = [dict(r) for r in conn.execute(
            "SELECT title, company, applied_at FROM jobs WHERE status='applied' AND applied_by='bot' "
            "ORDER BY applied_at DESC LIMIT 5")]
    finally:
        conn.close()
    user = accounts.current_user.get()
    return {"email": user.email, "cap": cap, "applied_today": done, "queued": queued, "recent": recent,
            "delay_seconds": settings["delay_between_applications_seconds"]}


@router.post("/next")
def next_job():
    """The next Easy Apply job to apply to, within today's limits, or {"job": null, "reason": ...}."""
    settings = config.load_settings()
    conn = db.connect()
    try:
        limit = config.daily_cap(settings)
        pipeline.drop_unpaid(conn, settings)  # whatever put it in the queue, an unpaid job is never handed out
        cap = limit - db.applied_today(conn, by="bot")
        if cap <= 0:
            return {"job": None, "reason": f"Today's limit of {limit} is reached."}
        if remote_agent.linkedin_limit_today():
            return {"job": None, "reason": "LinkedIn's daily Easy Apply limit is reached. Applying starts again tomorrow."}
        roles = config.load_roles()  # switched-on resumes only
        resume_limits = {r.resume: r.daily_limit for r in roles if r.daily_limit}
        active = {r.resume for r in roles if (config.RESUME_DIR / r.resume).exists()}  # on, and the file is there
        used = db.applied_today_by_resume(conn, by="bot")
        busy = remote_agent.busy_jobs(accounts.current_user.get().id)
        jobs = [j for j in db.to_apply(conn, settings["min_match_score"], settings["max_retries_per_job"], cap * 5, True)
                if j["job_id"] not in busy and j["resume"] in active]
        if not config.auto_apply(settings):  # only the jobs you asked the bot to apply to ("Let the bot apply")
            jobs = [j for j in jobs if j["priority"] == 1]
        picked = pipeline.pick_jobs(jobs, 1, resume_limits, used)
    finally:
        conn.close()
    if not picked:
        if not config.auto_apply(settings):
            return {"job": None, "reason": "Apply automatically is off. Apply from the Jobs page, or turn it on in Settings."}
        return {"job": None, "reason": "No Easy Apply jobs are waiting. The next search adds more."}
    job = dict(picked[0])
    with _user_log():
        print(f"\n[Chrome] {job['title']} @ {job['company']} (score {job['score']}, {job['resume']})")
    index = resume_parser.load_index()
    sid = remote_agent.start(accounts.current_user.get().id, job, settings, index.get(job["resume"], {}),
                             config.load_profile())
    from jobbot.automation import outreach
    opts = outreach.settings()
    return {"session": sid, "job": {k: job.get(k) for k in ("job_id", "title", "company", "url", "resume")},
            # after applying, the extension reads the hiring team on LinkedIn for the recruiter email
            "recruiter": {"enabled": bool(opts["enabled"]), "posts": bool(opts.get("post_search", True))}}


@router.get("/resume/{session}")
def resume(session: str):
    """The resume for this application, for the extension to attach."""
    agent = _agent(session)
    path = config.RESUME_DIR / Path(agent.job["resume"] or "").name  # only a file in your resumes folder
    if not path.is_file():
        raise HTTPException(404, "The resume for this job is not in your resumes any more.")
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return {"name": path.name, "type": mime, "data": base64.b64encode(path.read_bytes()).decode()}


@router.get("/photo/{session}")
def photo(session: str):
    """Your profile photo, for a form in this application that asks for one."""
    _agent(session)  # only during one of your own applications
    path = config.profile_photo()
    if path is None:
        raise HTTPException(404, "No profile photo yet: add one on the Profile page.")
    name = "Photo" + path.suffix
    return {"name": name, "type": config.PHOTO_TYPES[path.suffix], "data": base64.b64encode(path.read_bytes()).decode()}


class Step(BaseModel):
    session: str
    snapshot: dict
    results: list[str] = []


@router.post("/step")
def step(body: Step):
    agent = _agent(body.session)
    with _user_log():
        try:
            result = agent.step(body.snapshot, body.results)
        except llm.QuotaExhausted as e:
            agent.finish("scored", "")  # not this job's fault: it stays queued
            when = ("in a few minutes: press Start again, or the next daily run does" if isinstance(e, llm.Busy)
                    else "tomorrow" if isinstance(e, llm.LimitReached) else "tomorrow when the free quota resets")
            return {"status": "paused", "reason": f"{e}. It continues {when}."}
        except llm.LLMError as e:  # not a dropped connection: say what happened, and keep the job queued
            agent.finish("scored", "")
            return {"status": "paused", "reason": f"The AI could not answer: {str(e)[:200]}"}
        except Exception as e:  # any other problem on this step ends this job with the reason, never a fake dropped connection
            import traceback
            traceback.print_exc()
            return agent.finish("failed", f"AutoApply could not handle this step: {str(e)[:200]}")
        if result.get("status") == "applied":
            linkedin_notice.clear()  # the extension now reads the hiring team and sends it to /contacts
        return result


class Person(BaseModel):
    name: str = ""
    title: str = ""
    profile: str = ""
    contact: str = ""
    about: str = ""
    posts: str = ""


class Post(BaseModel):
    author: str = ""
    author_title: str = ""
    url: str = ""
    text: str = ""


class LinkedInPages(BaseModel):
    team: list[Person] = []
    website: str = ""
    posts: str = ""
    posts_url: str = ""
    post_list: list[Post] = []


class Contacts(BaseModel):
    job_id: str
    linkedin: LinkedInPages = LinkedInPages()


@router.post("/contacts")
def contacts(body: Contacts):
    """What the extension read on LinkedIn after applying (hiring team, their contact info and posts, the company
    website): find the recruiter's email from it and send the note, like after every Easy Apply."""
    conn = db.connect()
    try:
        row = db.get(conn, body.job_id)
    finally:
        conn.close()
    if row is None or row["status"] != "applied":
        raise HTTPException(404, "No application for this job.")
    team = [{"name": p.name[:120], "title": p.title[:200], "profile": p.profile[:300], "contact": p.contact[:20000],
             "about": p.about[:20000], "posts": p.posts[:20000]}
            for p in body.linkedin.team[:2] if p.profile.startswith("https://www.linkedin.com/in/")]
    posts = [{"author": p.author[:120], "author_title": p.author_title[:200], "text": p.text[:5000],
              "url": p.url[:500] if p.url.startswith("https://www.linkedin.com/") else ""} for p in body.linkedin.post_list[:20]]
    pages = {"team": team, "website": body.linkedin.website[:500], "posts": body.linkedin.posts[:30000],
             "posts_url": body.linkedin.posts_url[:500] if body.linkedin.posts_url.startswith("https://www.linkedin.com/") else "",
             "post_list": posts}
    with _user_log():
        print(f"  [outreach] from your Chrome: {len(team)} person(s) in the hiring team")
        _contact_recruiter(dict(row), pages)
    return {"ok": True}


def _contact_recruiter(job: dict, linkedin_pages: dict | None = None):
    """Look for the recruiter and email them, as after every Easy Apply (Find recruiter). Waits its turn when this
    server's browser is busy (a search), so it is never skipped."""
    from jobbot.api.state import browser_task_when_free
    from jobbot.automation import outreach
    if not outreach.settings()["enabled"]:
        return
    resume = resume_parser.load_index().get(job.get("resume") or "", {})
    try:
        browser_task_when_free(f"Finding HR contacts for {job['company']}",
                               lambda page: outreach.after_apply(page, job, resume, config.load_profile(), linkedin_pages))
    except Exception as e:  # e.g. another task is using this server's browser: Find recruiter does it later
        print(f"  [outreach] not started now ({getattr(e, 'detail', e)}); use Find recruiter on the job")


class Finish(BaseModel):
    session: str
    status: str
    reason: str = ""


@router.post("/finish")
def finish(body: Finish):
    """The extension ended the application itself (no Easy Apply button, signed out of LinkedIn, tab closed)."""
    agent = _agent(body.session)
    status = body.status if body.status in ("failed", "needs_human", "closed", "scored", "signed_out", "external") else "failed"
    with _user_log():
        if status == "external":  # LinkedIn shows only a company-site Apply: it goes on your Apply yourself list
            conn = db.connect()
            try:
                db.update(conn, agent.job_key, apply_type="external", listed_at=db._now())
            finally:
                conn.close()
            print("  this job applies on the company site; moved to Apply yourself")
            return agent.finish("manual", "applies on the company site")
        if status == "signed_out":  # not this job's fault: it stays queued until LinkedIn is signed in again
            linkedin_notice.need("Chrome is not signed in to LinkedIn. Sign in on linkedin.com in Chrome.")
            return agent.finish("scored", f"signed out ({body.reason[:200]})" if body.reason else "")
        return agent.finish(status, body.reason[:300])


class Heartbeat(BaseModel):
    running: bool = False
    status: str = ""
    lines: list[str] = []  # the extension's new log lines, shown in the Dashboard's Activity log
    version: str = ""      # its manifest version; versions before 1.0.4 do not send it


@router.post("/heartbeat")
def heartbeat(body: Heartbeat):
    """The extension's check-in: what it is doing now. The answer says whether to start or stop."""
    user_id = accounts.current_user.get().id
    if body.lines:
        with _user_log():
            for line in body.lines[:50]:
                print(f"[Chrome] {line[:300]}")
    with _live_lock:
        e = _entry(user_id)
        e.update(seen=time.time(), running=body.running, status=body.status[:200], version=body.version[:20])
        if not body.running and not e["start"] and _auto_start_due(e):
            e["start"] = True
            with _user_log():
                print("[Chrome] automatic runs are on and jobs are waiting: the extension starts applying")
        reply = {"start": e["start"] and not body.running, "stop": e["stop"] and body.running}
        if body.running:
            e["start"] = False  # it has started
        else:
            e["stop"] = False   # it has stopped
        if reply["start"]:
            e["start"] = False
    if not config.secret("EXTENSION_SEEN"):
        config.set_env({"EXTENSION_SEEN": "1"})
    return reply


@router.post("/disconnect")
def disconnect_from_extension():
    """Disconnect pressed in the extension: the key stops working and the Dashboard shows "not connected"."""
    config.set_env({"EXTENSION_KEY": "", "EXTENSION_SEEN": ""})
    with _live_lock:
        _live.pop(accounts.current_user.get().id, None)
    return {"ok": True}


@router.post("/signed-in")
def signed_in():
    """The extension found Chrome signed in to LinkedIn: clears the Dashboard's sign-in notice."""
    linkedin_notice.clear()
    return {"ok": True}


def _agent(session: str) -> remote_agent.RemoteAgent:
    agent = remote_agent.get(session, accounts.current_user.get().id)
    if agent is None:
        raise HTTPException(404, "This application session has ended. The extension starts the next job.")
    return agent
