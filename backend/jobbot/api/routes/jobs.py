"""Jobs found by the bot: the lists on the Jobs page, their status, and the AI help kept on each job."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from jobbot.core import accounts, db

router = APIRouter(prefix="/api", tags=["jobs"])


# Orders the Jobs page can ask for (sort=...). Anything else keeps the tab's own order.
SORTS = {
    "newest": "COALESCE(applied_at, updated_at, created_at) DESC",
    "score": "COALESCE(score, -1) DESC, COALESCE(applied_at, updated_at) DESC",
    "score_low": "COALESCE(score, 101) ASC, COALESCE(applied_at, updated_at) DESC",
    "company": "lower(COALESCE(company, '')) ASC, score DESC",
}


# Never listed unless asked for by name: not for you (too senior, poor match, duplicate, closed), not scored yet,
# extra matches waiting for a later day, given up, or removed by you.
HIDDEN = ("filtered", "duplicate", "closed", "new", "reserve", "given_up", "removed")
# A job you apply to yourself: a company-site job, or one you moved to your list (removed jobs keep their old place)
YOURS = ("(COALESCE(apply_type, '')<>'easy' OR COALESCE(removed_from, status) IN ('manual','reserve') "
         "OR COALESCE(applied_by, '')='you')")


def _where(kind: str, status: str = "", by: str = "") -> tuple[str, list]:
    """The WHERE clause of one Jobs tab (easy, site, applied, bot) with its Show filter."""
    args: list = []
    if status:
        sql = " WHERE status=?"
        args.append(status)
    else:
        sql = f" WHERE status NOT IN ({','.join('?' for _ in HIDDEN)})"
        args.extend(HIDDEN)
    if kind == "easy":  # Easy Apply jobs still to do (waiting, needing you, failed)
        sql += f" AND NOT {YOURS} AND status<>'applied'"
    elif kind in ("applied", "bot"):  # every application sent: by the bot (the extension), by you, or both
        sql += " AND status='applied'"
        if kind == "bot" or by == "bot":
            sql += " AND COALESCE(applied_by, 'bot')<>'you'"
        elif by == "you":
            sql += " AND applied_by='you'"
    elif kind == "site":  # jobs still to apply to yourself: company sites, plus any job you moved here
        sql += f" AND {YOURS} AND status<>'applied'"
    return sql, args


def tab_counts(conn) -> dict:
    """How many jobs each Jobs tab lists with its default filter (the numbers next to the tab names)."""
    out = {}
    for kind in ("easy", "site", "applied"):
        sql, args = _where(kind)
        out[kind] = conn.execute("SELECT COUNT(*) FROM jobs" + sql, args).fetchone()[0]
    return out


@router.get("/jobs")
def jobs(status: str = "", kind: str = "", limit: int = 200, q: str = "", sort: str = ""):
    """q: only jobs whose company, job title or place contains this text (any case): "acme" finds "Acme Analytics",
    "analyst" finds "Data Analyst", "pune" finds jobs in Pune.
    sort: one of SORTS (newest, score, score_low, company); empty keeps the tab's own order."""
    by = ""
    if kind == "applied" and status in ("bot", "you"):  # the Applied tab's filter: who applied
        by, status = status, ""
    conn = db.connect()
    try:
        sql = ("SELECT job_id, url, title, company, location, role, resume, score, required_years, reason, "
               "apply_type, external_url, prepared, status, removed_from, attempts, error, created_at, applied_at, applied_by, "
               "EXISTS(SELECT 1 FROM outreach o WHERE o.job_id=jobs.job_id AND o.channel='email' AND o.status='sent') AS emailed, "
               "EXISTS(SELECT 1 FROM contacts c WHERE c.job_id=jobs.job_id) AS has_contacts FROM jobs")
        where, args = _where(kind, status, by)
        sql += where
        if q.strip():  # % and _ are wildcards in LIKE: escape them so "50%" or "a_b" are searched as typed
            text = q.strip()[:100].lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
            sql += (" AND (lower(COALESCE(company, '')) LIKE ? ESCAPE '\\' OR lower(COALESCE(title, '')) LIKE ? ESCAPE '\\'"
                    " OR lower(COALESCE(location, '')) LIKE ? ESCAPE '\\')")
            args += [f"%{text}%"] * 3
        if sort in SORTS:  # chosen on the Jobs page (only these fixed orders, never text from the request)
            order = SORTS[sort]
        elif kind == "easy":  # the tab's own order: the order the extension applies in
            order = db.BOT_ORDER
        else:  # newest first
            order = "COALESCE(applied_at, updated_at) DESC"
        sql += f" ORDER BY {order} LIMIT ?"
        args.append(min(limit, 1000))
        return [dict(r) for r in conn.execute(sql, args)]
    finally:
        conn.close()


class JobIds(BaseModel):
    ids: list[str]


@router.post("/jobs/remove")
def remove_jobs(body: JobIds):
    """Removes jobs from your lists (one, or many picked on the Jobs page). Applications already sent stay."""
    if not body.ids or len(body.ids) > 1000:
        raise HTTPException(400, "Pick between 1 and 1000 jobs.")
    conn = db.connect()
    try:
        return {"removed": db.remove_jobs(conn, [str(i) for i in body.ids])}
    finally:
        conn.close()


@router.post("/jobs/restore")
def restore_jobs(body: JobIds):
    """Undo for Remove: the jobs go back to the lists they were on."""
    if not body.ids or len(body.ids) > 1000:
        raise HTTPException(400, "Pick between 1 and 1000 jobs.")
    conn = db.connect()
    try:
        return {"restored": db.restore_jobs(conn, [str(i) for i in body.ids])}
    finally:
        conn.close()


def _chosen(row) -> dict:
    """"Apply anyway" on an unpaid job is remembered on it, so no later check takes it out again."""
    return {"reason": db.CHOSEN_UNPAID} if row["status"] == "filtered" and (row["reason"] or "").startswith("unpaid") else {}


class JobStatus(BaseModel):
    status: str


@router.post("/jobs/{job_id}/status")
def set_job_status(job_id: str, body: JobStatus):
    if body.status not in ("scored", "skipped", "manual", "reserve"):
        raise HTTPException(400, "status can be set to scored (retry), skipped, manual or reserve")
    conn = db.connect()
    try:
        row = db.get(conn, job_id)
        if row is None:
            raise HTTPException(404, "job not found")
        extra = {"listed_at": db._now()} if body.status == "manual" else {}
        if row["status"] == "filtered" and body.status in ("scored", "manual"):
            extra.update(_chosen(row))
            extra["priority"] = 1  # "Apply anyway": applied to whatever its score, and kept out of later re-checks
        db.update(conn, job_id, status=body.status, attempts=0, **extra)
    finally:
        conn.close()
    return {"ok": True}


@router.post("/jobs/{job_id}/apply-next")
def apply_next(job_id: str):
    """"Apply now": the Chrome extension takes this Easy Apply job before all others, whatever its score."""
    conn = db.connect()
    try:
        row = db.get(conn, job_id)
        if row is None or row["apply_type"] != "easy":
            raise HTTPException(400, "Only Easy Apply jobs can be applied to by the extension.")
        db.update(conn, job_id, status="scored", attempts=0, priority=1, error=None, **_chosen(row))
    finally:
        conn.close()
    from jobbot.api.routes import extension
    if extension.connected():
        extension.request_start(accounts.current_user.get().id)  # the extension starts on its next check-in
    return {"ok": True, "extension": extension.connected()}


# AI help for one job, kept on the job so it is written once: refresh=1 writes it again.
AI_HELP = {"prepare": "prepared", "fit": "fit", "interview": "interview"}  # what -> column


@router.post("/jobs/{job_id}/prepare")
def prepare_job(job_id: str, refresh: bool = False):
    """Ready-to-paste answers for a job you apply to yourself on the company site."""
    return _ai_help(job_id, "prepare", refresh)


@router.post("/jobs/{job_id}/fit")
def job_fit(job_id: str, refresh: bool = False):
    """How your resume fits the job: what matches, what is missing, keywords and edits to make."""
    return _ai_help(job_id, "fit", refresh)


@router.post("/jobs/{job_id}/interview")
def job_interview(job_id: str, refresh: bool = False):
    """Interview preparation: company brief, likely questions with answer hints, questions to ask, topics to revise."""
    return _ai_help(job_id, "interview", refresh)


def _ai_help(job_id: str, what: str, refresh: bool):
    import json

    from jobbot.ai import llm, prepare
    column = AI_HELP[what]
    conn = db.connect()
    try:
        row = db.get(conn, job_id)
        if row is None:
            raise HTTPException(404, "job not found")
        if row[column] and not refresh:
            try:
                return prepare.clean(what, json.loads(row[column]))
            except ValueError:
                pass  # damaged: write it again
        if what != "prepare" and not (row["description"] or "").strip():  # prepare also works from the profile alone
            raise HTTPException(400, "This job has no description saved, so there is nothing to work from.")
        try:
            result = getattr(prepare, what)(dict(row))
        except llm.LLMError as e:
            raise HTTPException(503, f"AI not available right now: {e}")
        result = prepare.clean(what, result)
        if not any(result.values()):
            raise HTTPException(503, "The AI returned an unexpected answer. Try again.")
        db.update(conn, job_id, **{column: json.dumps(result, ensure_ascii=False)})
        return result
    finally:
        conn.close()


@router.post("/jobs/{job_id}/done-manually")
def done_manually(job_id: str):
    """You applied on the company site yourself."""
    conn = db.connect()
    try:
        db.update(conn, job_id, status="applied", applied_by="you", error="you applied on the company site")
    finally:
        conn.close()
    return {"ok": True}


@router.get("/jobs/{job_id}/details")
def job_details(job_id: str):
    """Everything about one of your jobs for the details panel: why it matched, the resume, status, recruiter contacts,
    emails sent and prepared answers. Read from your own database only."""
    import json
    conn = db.connect()
    try:
        row = db.get(conn, job_id)
        if row is None:
            raise HTTPException(404, "job not found")
        job = {k: row[k] for k in ("job_id", "url", "title", "company", "location", "resume", "score", "required_years",
                                   "reason", "apply_type", "external_url", "status", "error", "created_at", "applied_at",
                                   "applied_by", "stage", "stage_at", "notes")}
        job["description"] = (row["description"] or "")[:6000]
        from jobbot.ai import prepare
        for what, column in AI_HELP.items():
            try:
                job[column] = prepare.clean(what, json.loads(row[column])) if row[column] else None
            except ValueError:
                job[column] = None
        job["contacts"] = [{k: c[k] for k in ("kind", "value", "name", "title", "source", "auto_send")}
                           for c in db.contacts_for(conn, job_id)]
        job["messages"] = [dict(m) for m in conn.execute(
            "SELECT channel, recipient, subject, body, status, created_at FROM outreach WHERE job_id=? ORDER BY created_at DESC",
            (job_id,))]
        return job
    finally:
        conn.close()


UNDO_TO = ("scored", "manual", "reserve", "failed", "needs_answer", "needs_human")


class Undo(BaseModel):
    status: str


@router.post("/jobs/{job_id}/undo")
def undo(job_id: str, body: Undo):
    """Takes back a Skip or a Mark as applied: the job returns to the status it had. Applications the bot sent
    can't be undone."""
    if body.status not in UNDO_TO:
        raise HTTPException(400, "That status can't be restored.")
    conn = db.connect()
    try:
        row = db.get(conn, job_id)
        if row is None:
            raise HTTPException(404, "job not found")
        if not (row["status"] == "skipped" or (row["status"] == "applied" and row["applied_by"] == "you")):
            raise HTTPException(409, "Only a skipped job or one you marked as applied can be undone.")
        db.update(conn, job_id, status=body.status, applied_by=None, applied_at=None, error=None)
    finally:
        conn.close()
    return {"ok": True}
