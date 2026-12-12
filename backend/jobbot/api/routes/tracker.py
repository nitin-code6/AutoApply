"""Application tracker: what happened after each application (reply, interview, offer, rejection)."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from jobbot.ai import replies
from jobbot.core import accounts, config, db
from jobbot.integrations import gmail
from jobbot.api.state import background, state_for

router = APIRouter(prefix="/api/tracker", tags=["tracker"])


@router.get("")
def tracker():
    conn = db.connect()
    try:
        rows = db.tracked(conn)
        recent = [dict(r) for r in db.recent_replies(conn, 10)]
    finally:
        conn.close()
    jobs = [dict(r) | {"emailed": bool(r["emailed"])} for r in rows]
    by_resume = db.resume_stats(rows)
    total = {k: sum(s[k] for s in by_resume) for k in ("applied", "responses", "interviews", "offers", "rejected")}
    total["reply_rate"] = round(100 * total["responses"] / total["applied"]) if total["applied"] else 0
    total["interview_rate"] = round(100 * total["interviews"] / total["applied"]) if total["applied"] else 0
    detection = {"enabled": bool(config.load_settings().get("reply_detection")), "can_read": gmail.can_read(),
                 "gmail": gmail.connected_account(),
                 # Gmail can be connected: a credentials.json (this computer) or Google sign-in (the web version)
                 "credentials": gmail.web_ready() if config.SERVER_MODE else gmail.CREDENTIALS.exists(),
                 "recent": recent, **replies.last_state()}
    return {"stages": list(db.STAGES), "jobs": jobs, "by_resume": by_resume, "total": total, "replies": detection}


class Detection(BaseModel):
    enabled: bool


@router.post("/replies")
def set_detection(body: Detection):
    """Turns reply detection on or off. Turning it on opens Google to allow read access if needed."""
    from jobbot.api.routes.setup import GmailConnect, gmail_connect
    s = config.load_settings()
    s["reply_detection"] = body.enabled
    config.save_json("settings.json", s)
    needs_google = body.enabled and not gmail.can_read()
    if needs_google and config.SERVER_MODE:
        return {"ok": True, "needs_google": True, "redirect": "/api/gmail/web/start?read=true"}
    if needs_google:
        gmail_connect(GmailConnect(read=True))
    return {"ok": True, "needs_google": needs_google}


@router.post("/replies/check")
def check_now():
    if not gmail.can_read():
        raise HTTPException(400, "Allow Gmail read access first: switch reply detection on.")

    st = state_for(accounts.current_user.get().id)
    if (st.get("task") or "").startswith("Checking Gmail"):
        return {"ok": True}  # already checking: a second press doesn't start a second check

    def run():
        r = replies.scan(progress=lambda done, total: st.update(task=f"Checking Gmail for replies: {done} of {total}"))
        print(f"[replies] {r['checked']} email(s) read, {len(r['moved'])} card(s) moved")
    background("Checking Gmail for replies", run)
    return {"ok": True}


class StageUpdate(BaseModel):
    stage: str
    notes: str | None = None


@router.post("/{job_id}")
def set_stage(job_id: str, body: StageUpdate):
    conn = db.connect()
    try:
        job = db.get(conn, job_id)
        if job is None or job["status"] != "applied":
            raise HTTPException(404, "Only jobs you applied to can be tracked.")
        try:
            db.set_stage(conn, job_id, body.stage, body.notes)
        except ValueError as e:
            raise HTTPException(400, str(e))
    finally:
        conn.close()
    return {"ok": True}
