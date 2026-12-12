"""HR / recruiter contacts found for jobs, and the messages sent or prepared for them."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from jobbot.ai import resume_parser
from jobbot.automation import contacts as finder
from jobbot.automation import outreach
from jobbot.core import config, db
from jobbot.api.state import browser_task_when_free
from jobbot.core import accounts, runtime

# Find recruiter, per user and job: {"state": "running" | "done", "outcome", "message"}; the page polls it.
_finds: dict[tuple[int, str], dict] = {}

router = APIRouter(prefix="/api", tags=["contacts"])


@router.get("/contacts")
def list_contacts():
    conn = db.connect()
    try:
        jobs = [dict(r) for r in db.jobs_with_contacts(conn)]
        messages = [dict(r) for r in db.all_outreach(conn, 500)]
        profile = config.load_profile() if any(m["channel"] == "whatsapp" and m["status"] == "ready" for m in messages) else {}
        left = db.no_email_list(conn)
        for job in jobs:
            job["contacts"] = [dict(c) for c in db.contacts_for(conn, job["job_id"])]
            for c in job["contacts"]:
                c["left"] = left.get((c["value"] or "").lower(), "") if c["kind"] == "email" else ""
            job["messages"] = [m for m in messages if m["job_id"] == job["job_id"]]
            for m in job["messages"]:  # a WhatsApp note still to send: always in the current form
                if m["channel"] == "whatsapp" and m["status"] == "ready":
                    who = next((x["name"] for x in job["contacts"] if x["value"] == m["recipient"]), "") or ""
                    m["body"] = outreach.whatsapp_text(job, profile, who)
        return {"jobs": jobs, "sent_today": db.outreach_sent_today(conn), "settings": outreach.settings()}
    finally:
        conn.close()


@router.post("/contacts/{job_id}/find")
def find_contacts(job_id: str):
    """Looks for the recruiter of one job and, when an email is found, sends the note with the job's resume.
    Waits its turn when this server's browser is busy. Progress: GET /contacts/{job_id}/find."""
    conn = db.connect()
    try:
        row = db.get(conn, job_id)
    finally:
        conn.close()
    if row is None:
        raise HTTPException(404, "job not found")
    job = dict(row)
    key = (accounts.current_user.get().id, job_id)
    if _finds.get(key, {}).get("state") == "running":
        return {"ok": True}
    _finds[key] = {"state": "running", "outcome": "", "message": f"Looking for the recruiter at {job['company']}..."}
    resume = resume_parser.load_index().get(job.get("resume") or "", {})

    def work(page):
        result = outreach.after_apply(page, job, resume, config.load_profile())
        _finds[key] = {"state": "done", **result}

    def failed(reason):
        _finds[key] = {"state": "done", "outcome": "failed", "message": f"The search for {job['company']} stopped: {reason}"}

    browser_task_when_free(f"Finding HR contacts for {job['company']}", work, on_fail=failed)
    return {"ok": True}


@router.get("/contacts/{job_id}/find")
def find_progress(job_id: str):
    """Where Find recruiter is: the latest step while running, then the result."""
    user_id = accounts.current_user.get().id
    found = _finds.get((user_id, job_id))
    if found is None:
        return {"state": "idle"}
    if found["state"] == "running":
        lines = [l for l in runtime.log_for(user_id) if "[outreach]" in l or "Hunter" in l or "skipped" in l]
        if lines:
            return {**found, "step": lines[-1].split("] ", 1)[-1].strip()}
    return found


class EmailTo(BaseModel):
    to: str


@router.post("/contacts/{job_id}/email")
def email_contact(job_id: str, body: EmailTo):
    """Sends the note and the job's resume to one more of the emails found for this job (the bot itself emails only
    the best one). Returns {"outcome", "message"}, like Find recruiter."""
    return outreach.send_to(job_id, body.to)


@router.post("/outreach/{message_id}/sent")
def mark_sent(message_id: int):
    """You sent a prepared WhatsApp message yourself."""
    conn = db.connect()
    try:
        conn.execute("UPDATE outreach SET status='sent' WHERE id=?", (message_id,))
        conn.commit()
    finally:
        conn.close()
    return {"ok": True}


@router.get("/contacts/check")
def check(text: str):
    """Debug helper: what the extractor finds in a piece of text."""
    return {"emails": finder.emails_in(text), "phones": finder.phones_in(text)}
