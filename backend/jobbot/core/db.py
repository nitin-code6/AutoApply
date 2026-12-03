"""SQLite log of every job found and every application attempt."""
import re
import sqlite3
from datetime import date, datetime, timedelta

from jobbot.core import config


def db_path():
    """The current user's own job database."""
    return config.DATA_DIR / "jobs.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    job_id          TEXT PRIMARY KEY,
    url             TEXT,
    title           TEXT,
    company         TEXT,
    location        TEXT,
    role            TEXT,
    resume          TEXT,
    description     TEXT,
    score           INTEGER,
    required_years  REAL,
    reason          TEXT,
    apply_type      TEXT,
    external_url    TEXT,
    status          TEXT DEFAULT 'new',
    attempts        INTEGER DEFAULT 0,
    error           TEXT,
    screenshot      TEXT,
    created_at      TEXT,
    updated_at      TEXT,
    applied_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_status ON jobs(status);

CREATE TABLE IF NOT EXISTS answers (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    question        TEXT,
    question_norm   TEXT UNIQUE,
    answer          TEXT,
    uses            INTEGER DEFAULT 0,
    created_at      TEXT,
    updated_at      TEXT
);

CREATE TABLE IF NOT EXISTS questions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    question        TEXT,
    question_norm   TEXT,
    options         TEXT,
    job_id          TEXT,
    company         TEXT,
    status          TEXT DEFAULT 'open',
    created_at      TEXT
);

CREATE TABLE IF NOT EXISTS contacts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id          TEXT,
    company         TEXT,
    name            TEXT,      -- person, if known
    title           TEXT,
    kind            TEXT,      -- email | phone | linkedin
    value           TEXT,      -- the address, number or profile URL
    source          TEXT,      -- where it was found
    created_at      TEXT,
    UNIQUE(job_id, kind, value)
);

CREATE TABLE IF NOT EXISTS outreach (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    job_id          TEXT,
    company         TEXT,
    channel         TEXT,      -- linkedin | email
    recipient       TEXT,      -- name or email address
    recipient_info  TEXT,      -- title / profile URL
    subject         TEXT,
    body            TEXT,
    status          TEXT,      -- sent | failed | skipped
    error           TEXT,
    created_at      TEXT
);

CREATE TABLE IF NOT EXISTS reply_scans (
    message_id      TEXT PRIMARY KEY,  -- each Gmail message is looked at once
    job_id          TEXT,
    stage           TEXT,              -- what the email meant: replied | interview | offer | rejected | none
    summary         TEXT,
    sender          TEXT,
    received_at     TEXT,
    created_at      TEXT
);

CREATE TABLE IF NOT EXISTS no_email (
    address         TEXT PRIMARY KEY,  -- lower case; AutoApply never emails it again (no follow-up, no other job)
    reason          TEXT,              -- e.g. "said they no longer work at Acme"
    created_at      TEXT
);

CREATE TABLE IF NOT EXISTS llm_usage (
    model           TEXT,
    day             TEXT,
    calls           INTEGER DEFAULT 0,
    exhausted       INTEGER DEFAULT 0,
    PRIMARY KEY (model, day)
);
"""

# Job status values: new, scored, filtered, duplicate, closed, applied, failed, needs_human,
# needs_answer (waiting for you to answer a question), skipped


def connect() -> sqlite3.Connection:
    db_path().parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db_path(), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def _migrate(conn):
    """Adds columns introduced after the first version, so existing databases keep working."""
    have = {r[1] for r in conn.execute("PRAGMA table_info(jobs)")}
    for col, kind in (("prepared", "TEXT"), ("stage", "TEXT"), ("stage_at", "TEXT"), ("notes", "TEXT"), ("stage_source", "TEXT"), ("applied_by", "TEXT"), ("listed_at", "TEXT"), ("priority", "INTEGER"), ("found_in", "TEXT"), ("fit", "TEXT"), ("interview", "TEXT"), ("removed_from", "TEXT"), ("posted_at", "TEXT")):
        if col not in have:
            _add_column(conn, "jobs", col, kind)
    # a job that failed on every try (the default limit is 2) is given up: it no longer shows as Failed
    conn.execute("UPDATE jobs SET status='given_up' WHERE status='failed' AND attempts >= 2")
    # a job that stopped because its post is closed or deleted is closed: it leaves the lists
    for r in conn.execute("SELECT job_id, error FROM jobs WHERE status IN ('needs_human', 'failed', 'given_up')").fetchall():
        if post_gone(r[1]):
            conn.execute("UPDATE jobs SET status='closed' WHERE job_id=?", (r[0],))
    # a job stopped only by LinkedIn's daily Easy Apply limit goes back in line, that try not counted
    for r in conn.execute("SELECT job_id, error, attempts FROM jobs WHERE status IN ('failed', 'given_up', 'needs_human')").fetchall():
        if easy_apply_limit(r[1]):
            conn.execute("UPDATE jobs SET status='scored', attempts=?, error=NULL WHERE job_id=?", (max(0, (r[2] or 1) - 1), r[0]))
    # a job parked for help only because of LinkedIn's own passing error is tried again (it counts as one failed try)
    for r in conn.execute("SELECT job_id, error FROM jobs WHERE status='needs_human'").fetchall():
        if linkedin_hiccup(r[1]):
            conn.execute("UPDATE jobs SET status='failed', error=? WHERE job_id=?",
                         ("LinkedIn could not take the application just then; it is tried again on a later run.", r[0]))
    if conn.execute("PRAGMA user_version").fetchone()[0] < 2:
        # replies read before AutoApply kept a "do not email" list: a sender who said they left is added (once)
        for r in conn.execute("SELECT sender, summary FROM reply_scans WHERE summary != ''").fetchall():
            if LEFT_ROLE.search(r[1] or ""):
                stop_emailing(conn, r[0], "said they are no longer in this role")
    # listed_at: when a company-site job was put on your "Apply yourself" list (the daily quota counts these)
    conn.execute("UPDATE jobs SET listed_at = COALESCE(updated_at, created_at) WHERE status='manual' AND listed_at IS NULL")
    # applied_by: "bot" (Easy Apply by the bot) or "you" (applied yourself on the company site)
    conn.execute("UPDATE jobs SET applied_by = CASE WHEN apply_type='easy' AND COALESCE(error, '') NOT LIKE "
                 "'applied manually%' THEN 'bot' ELSE 'you' END WHERE status='applied' AND applied_by IS NULL")
    if conn.execute("PRAGMA user_version").fetchone()[0] < 1:
        # Search only runs used to put Easy Apply matches on "Apply yourself": they belong to the bot's Easy Apply list.
        conn.execute("UPDATE jobs SET status='scored', listed_at=NULL WHERE status='manual' AND apply_type='easy' "
                     "AND applied_by IS NULL")
        conn.execute("PRAGMA user_version = 1")
    if conn.execute("PRAGMA user_version").fetchone()[0] < 2:
        conn.execute("PRAGMA user_version = 2")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(contacts)")}
    if "auto_send" not in cols:
        _add_column(conn, "contacts", "auto_send", "INTEGER DEFAULT 1")
    if "source_url" not in cols:  # the page it was found on: the post, profile, job or website
        _add_column(conn, "contacts", "source_url", "TEXT")
    cols = {r[1] for r in conn.execute("PRAGMA table_info(outreach)")}
    # gmail_thread / message_id: where an email went in Gmail, so a follow-up is a reply in the same thread;
    # follow_up_of: the outreach id a follow-up answers (each email gets at most one)
    for col, kind in (("gmail_thread", "TEXT"), ("message_id", "TEXT"), ("follow_up_of", "INTEGER")):
        if col not in cols:
            _add_column(conn, "outreach", col, kind)
    conn.commit()


def _add_column(conn, table: str, col: str, kind: str):
    """Adds a column unless another request just added it (pages load several requests at once)."""
    try:
        conn.execute(f"ALTER TABLE {table} ADD COLUMN {col} {kind}")
    except sqlite3.OperationalError as e:
        if "duplicate column" not in str(e):
            raise


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


def exists(conn, job_id: str) -> bool:
    return conn.execute("SELECT 1 FROM jobs WHERE job_id=?", (job_id,)).fetchone() is not None


def insert(conn, **fields):
    fields.setdefault("created_at", _now())
    fields["updated_at"] = _now()
    cols = ", ".join(fields)
    marks = ", ".join("?" for _ in fields)
    conn.execute(f"INSERT OR IGNORE INTO jobs ({cols}) VALUES ({marks})", tuple(fields.values()))
    conn.commit()


# A job post that is gone: "no longer accepting applications", "this job has expired", "job not found", "posting was
# removed" ... The job is closed, not something for you to help with.
POST_GONE = re.compile(
    r"no longer (?:accepting|available|open|exists)|not (?:currently )?accepting (?:any )?(?:more )?applications|"
    r"(?:job|post|posting|listing|position|role|opening)\b[^.]{0,40}?\b(?:closed|expired|removed|deleted|"
    r"taken down|not found|unavailable|no longer)|(?:position|role|opening|vacancy) (?:has been|is|was) filled|"
    r"(?:closed|expired|removed|deleted)\b[^.]{0,20}?\b(?:job|post|posting|listing|position|opening)|"
    r"page (?:not found|does not exist|doesn't exist)|\b404\b|applications? (?:are |is )?closed", re.I)


def post_gone(reason: str) -> bool:
    return bool(POST_GONE.search(reason or ""))


# LinkedIn's own temporary errors on Submit ("We couldn't submit your application. Please try again."): not something
# you can fix, so the job is tried again on a later run instead of waiting for your help.
LINKEDIN_HICCUP = re.compile(r"couldn.?t submit your application|could not submit your application|"
                             r"something went wrong[^.]{0,40}(?:try again|later)|try again later|temporarily unavailable|"
                             r"easy apply (?:form|dialog|modal|button)[^.]{0,40}(?:did not|didn.?t|does not|doesn.?t|not) open|"
                             r"easy apply modal loaded without", re.I)


STALE = ("scored", "manual", "reserve", "needs_answer", "needs_human", "failed")


def remove_stale(conn, days: int) -> int:
    """Jobs not applied to and found more than `days` days ago go to Removed (restorable; applied ones never move).
    A job you asked the bot to apply to now (priority) stays. Returns how many moved."""
    if days <= 0:
        return 0
    cutoff = (datetime.now() - timedelta(days=days)).isoformat(timespec="seconds")
    ids = [r[0] for r in conn.execute(
        f"SELECT job_id FROM jobs WHERE status IN ({','.join('?' * len(STALE))}) AND created_at < ? AND COALESCE(priority, 0) != 1",
        (*STALE, cutoff)).fetchall()]
    return remove_jobs(conn, ids) if ids else 0


# LinkedIn's own daily cap on Easy Apply ("You reached today's Easy Apply limit"): not the job's fault, so the try
# is not counted, and nothing more is tried for that account until tomorrow.
EASY_APPLY_LIMIT = re.compile(r"easy apply limit|daily (?:application|apply) limit|"
                              r"reached (?:the |your )?(?:daily|today.?s) (?:linkedin )?(?:application )?limit", re.I)


def easy_apply_limit(reason: str) -> bool:
    return bool(EASY_APPLY_LIMIT.search(reason or ""))


# The AI read that the job is only for people this candidate is not (nationality, right to work, clearance): trying again
# changes nothing, so it is left out like any other job that does not fit.
NOT_ELIGIBLE = re.compile(r"(?:requires?|only|must (?:be|have|hold)|restricted|reserved|open to|eligible)\b.{0,60}"
                          r"(?:\bnational(?:s|ity)?\b|\bcitizen(?:s|ship)?\b|security clearance|right to work|work (?:permit|authori[sz]ation|visa))", re.I)


def not_eligible(reason: str) -> bool:
    return bool(NOT_ELIGIBLE.search(reason or ""))


def linkedin_hiccup(reason: str) -> bool:
    return bool(LINKEDIN_HICCUP.search(reason or ""))


def update(conn, job_id: str, **fields):
    fields["updated_at"] = _now()
    if fields.get("status") == "applied":
        fields["applied_at"] = _now()
        fields.setdefault("applied_by", "bot")
    sets = ", ".join(f"{k}=?" for k in fields)
    conn.execute(f"UPDATE jobs SET {sets} WHERE job_id=?", (*fields.values(), job_id))
    conn.commit()


def get(conn, job_id: str):
    return conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()


def normalize_title(title: str) -> str:
    t = re.sub(r"\(.*?\)|\[.*?\]", " ", (title or "").lower())
    t = re.sub(r"[^a-z0-9]+", " ", t)
    return " ".join(w for w in t.split() if w not in {"remote", "hybrid", "onsite", "india", "intern", "fresher"})


def is_duplicate(conn, job_id: str, company: str, title: str) -> bool:
    """Same company and same title already seen (e.g. one job posted in many cities)."""
    key = normalize_title(title)
    rows = conn.execute(
        "SELECT job_id, title FROM jobs WHERE lower(company)=lower(?) AND job_id<>? "
        "AND status NOT IN ('filtered','closed')",
        (company, job_id),
    ).fetchall()
    return any(normalize_title(r["title"]) == key for r in rows)


def _by(by: str | None) -> str:
    return {"bot": " AND applied_by='bot'", "you": " AND applied_by='you'"}.get(by or "", "")


def applied_today(conn, by: str | None = None) -> int:
    """Applications today. by="bot": only those the bot sent (this is what the daily limit counts);
    by="you": only jobs you applied to yourself; None: both."""
    return conn.execute(
        "SELECT COUNT(*) FROM jobs WHERE status='applied' AND date(applied_at)=?" + _by(by),
        (date.today().isoformat(),),
    ).fetchone()[0]


def applied_total(conn, by: str | None = None) -> int:
    return conn.execute("SELECT COUNT(*) FROM jobs WHERE status='applied'" + _by(by)).fetchone()[0]


def applied_today_by_resume(conn, by: str | None = None) -> dict:
    """{resume file: applications sent with it today}."""
    return {r[0]: r[1] for r in conn.execute(
        "SELECT resume, COUNT(*) FROM jobs WHERE status='applied' AND date(applied_at)=?" + _by(by) + " GROUP BY resume",
        (date.today().isoformat(),))}


def applied_by_resume(conn) -> dict:
    return {r[0]: r[1] for r in conn.execute("SELECT resume, COUNT(*) FROM jobs WHERE status='applied' GROUP BY resume")}


# ---------- application tracker (what happened after applying) ----------

STAGES = ("applied", "replied", "interview", "offer", "rejected")  # applied = sent, no reply yet
RESPONDED = ("replied", "interview", "offer", "rejected")


def set_stage(conn, job_id: str, stage: str, notes: str | None = None, source: str = "you"):
    """source: "you" (moved on the Tracker page) or "email" (reply detection)."""
    if stage not in STAGES:
        raise ValueError(f"stage must be one of {STAGES}")
    fields = {"stage": None if stage == "applied" else stage, "stage_at": _now(), "stage_source": source}
    if notes is not None:
        fields["notes"] = notes.strip()[:2000]
    update(conn, job_id, **fields)


def tracked(conn):
    """Every job you applied to, newest first, with its stage and whether the recruiter was emailed."""
    return conn.execute(
        "SELECT j.job_id, j.url, j.title, j.company, j.location, j.resume, j.score, j.applied_at, "
        "COALESCE(j.stage, 'applied') AS stage, j.stage_at, j.notes, j.stage_source, j.applied_by, "
        "EXISTS(SELECT 1 FROM outreach o WHERE o.job_id=j.job_id AND o.channel='email' AND o.status='sent') AS emailed "
        "FROM jobs j WHERE j.status='applied' ORDER BY j.applied_at DESC").fetchall()


def reply_scanned(conn, message_id: str) -> bool:
    return conn.execute("SELECT 1 FROM reply_scans WHERE message_id=?", (message_id,)).fetchone() is not None


def save_reply_scan(conn, **fields):
    fields["created_at"] = _now()
    conn.execute(f"INSERT OR IGNORE INTO reply_scans ({', '.join(fields)}) VALUES ({', '.join('?' for _ in fields)})",
                 tuple(fields.values()))
    conn.commit()


def recent_replies(conn, limit: int = 20):
    """Emails that moved a tracker card, newest first."""
    return conn.execute(
        "SELECT r.*, j.title, j.company FROM reply_scans r JOIN jobs j ON j.job_id=r.job_id "
        "WHERE r.stage<>'none' ORDER BY r.received_at DESC LIMIT ?", (limit,)).fetchall()


def list_site_jobs(conn, per_easy: int, daily_cap: int) -> dict:
    """Puts the best company-site matches on the "Apply yourself" list, at most per_easy x daily_cap a day
    (per_easy = 0: no limit). The rest wait as 'reserve' ("More matches") and fill the list on later days."""
    target = per_easy * daily_cap if per_easy else None
    site = "COALESCE(apply_type, '')<>'easy'"
    listed = conn.execute(f"SELECT COUNT(*) FROM jobs WHERE {site} AND date(listed_at)=?",
                          (date.today().isoformat(),)).fetchone()[0]
    waiting = conn.execute(f"SELECT job_id FROM jobs WHERE {site} AND status IN ('manual','reserve') AND listed_at IS NULL "
                           "ORDER BY score DESC, created_at DESC").fetchall()
    added = kept = 0
    for (job_id,) in waiting:
        if target is None or listed < target:
            update(conn, job_id, status="manual", listed_at=_now())
            listed += 1
            added += 1
        else:
            update(conn, job_id, status="reserve")
            kept += 1
    return {"listed_today": listed, "added": added, "reserve": kept, "target": target}


def resume_stats(rows) -> list[dict]:
    """Per resume: applications, replies, interviews, offers and the rates, from tracked() rows."""
    stats: dict[str, dict] = {}
    for r in rows:
        s = stats.setdefault(r["resume"] or "Unknown", {"resume": r["resume"] or "Unknown", "applied": 0, "responses": 0,
                                                         "interviews": 0, "offers": 0, "rejected": 0, "emailed": 0})
        s["applied"] += 1
        s["responses"] += r["stage"] in RESPONDED
        s["interviews"] += r["stage"] in ("interview", "offer")
        s["offers"] += r["stage"] == "offer"
        s["rejected"] += r["stage"] == "rejected"
        s["emailed"] += bool(r["emailed"])
    for s in stats.values():
        s["reply_rate"] = round(100 * s["responses"] / s["applied"]) if s["applied"] else 0
        s["interview_rate"] = round(100 * s["interviews"] / s["applied"]) if s["applied"] else 0
    return sorted(stats.values(), key=lambda s: -s["applied"])


# The bot's order: "Apply now" jobs, then jobs posted in the last day, then the rest, each by score. A job that failed
# waits behind the others instead of being retried at once. (The Jobs page shows the same order.)
FRESH_FIRST = "(COALESCE(posted_at, '') >= strftime('%Y-%m-%dT%H:%M:%S', 'now', 'localtime', '-1 day')) DESC"
CHOSEN_UNPAID = "unpaid, and you chose to apply"  # the reason kept on a job after "Apply anyway"
BOT_ORDER = f"COALESCE(priority, 0) DESC, (status='failed') ASC, {FRESH_FIRST}, score DESC"


def to_apply(conn, min_score: int, max_attempts: int, limit: int, easy_only: bool = True):
    easy = "AND apply_type='easy' " if easy_only else ""
    return conn.execute(
        "SELECT * FROM jobs WHERE (status IN ('scored','failed') AND score>=? AND attempts<? OR priority=1) " + easy +
        "AND status NOT IN ('applied','closed','skipped','manual','reserve','needs_answer','removed') "
        f"ORDER BY {BOT_ORDER}, created_at DESC LIMIT ?",
        (min_score, max_attempts, limit),
    ).fetchall()


def top(conn, limit: int = 20, status: str | None = None):
    if status:
        return conn.execute("SELECT * FROM jobs WHERE status=? ORDER BY score DESC LIMIT ?",
                            (status, limit)).fetchall()
    return conn.execute("SELECT * FROM jobs WHERE score IS NOT NULL ORDER BY score DESC LIMIT ?",
                        (limit,)).fetchall()


def counts(conn) -> dict:
    return {r[0]: r[1] for r in conn.execute("SELECT status, COUNT(*) FROM jobs GROUP BY status")}


# ---------- saved answers to application questions ----------

def normalize_question(q: str) -> str:
    q = re.sub(r"[*:?()\[\]]", " ", (q or "").lower())
    q = re.sub(r"\b(required|optional|please|kindly)\b", " ", q)
    return " ".join(q.split())


def save_answer(conn, question: str, answer: str):
    norm = normalize_question(question)
    conn.execute(
        "INSERT INTO answers (question, question_norm, answer, created_at, updated_at) VALUES (?,?,?,?,?) "
        "ON CONFLICT(question_norm) DO UPDATE SET answer=excluded.answer, updated_at=excluded.updated_at",
        (question.strip(), norm, answer.strip(), _now(), _now()),
    )
    # The same question, however it was worded, is answered now; the jobs that stopped on it can be tried again.
    closed = [r for r in conn.execute("SELECT id, question_norm, job_id FROM questions WHERE status='open'")
              if r["question_norm"] == norm or same_question(norm, r["question_norm"])]
    for r in closed:
        conn.execute("UPDATE questions SET status='answered' WHERE id=?", (r["id"],))
        if r["job_id"]:
            conn.execute("UPDATE jobs SET status='scored', error=NULL WHERE status='needs_answer' AND job_id=?", (r["job_id"],))
    # Every job stopped on this question (it records "question: ..."), in any wording, is released too.
    for r in conn.execute("SELECT job_id, error FROM jobs WHERE status='needs_answer' AND error LIKE 'question: %'").fetchall():
        asked = normalize_question(r["error"][len("question: "):])
        if asked == norm or same_question(norm, asked):
            conn.execute("UPDATE jobs SET status='scored', error=NULL WHERE job_id=?", (r["job_id"],))
    conn.commit()


_STOP = {"a", "an", "the", "you", "your", "are", "is", "do", "does", "have", "has", "to", "of", "in", "on",
          "for", "with", "be", "will", "would", "can", "we", "us", "our", "this", "that", "any", "if", "or",
          "and", "please", "kindly", "currently", "required", "optional", "i", "me", "my", "at"}


def _content_words(norm: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9]+", norm) if w not in _STOP}


def same_question(a: str, b: str) -> bool:
    """True when two questions ask the same thing. Strict on purpose: a wrong reuse is worse than asking again.

    Allowed differences: filler words, word order, punctuation, and spelling variants
    (organisation/organization). Any different number or meaningful word means a different question.
    """
    from difflib import SequenceMatcher
    wa, wb = _content_words(a), _content_words(b)
    if not wa or not wb:
        return False
    if wa == wb:
        return True
    only_a, only_b = wa - wb, wb - wa
    if len(only_a) != len(only_b) or any(w.isdigit() for w in only_a | only_b):
        return False
    return all(any(SequenceMatcher(None, x, y).ratio() >= 0.8 for y in only_b) for x in only_a)


def find_answer(conn, question: str):
    """Saved answer for the same question (see same_question), or None."""
    norm = normalize_question(question)
    if not norm:
        return None
    row = conn.execute("SELECT * FROM answers WHERE question_norm=?", (norm,)).fetchone()
    if row:
        return row
    for r in conn.execute("SELECT * FROM answers ORDER BY uses DESC"):
        if same_question(norm, r["question_norm"]):
            return r
    return None


def mark_answer_used(conn, answer_id: int):
    conn.execute("UPDATE answers SET uses=uses+1 WHERE id=?", (answer_id,))
    conn.commit()


def all_answers(conn):
    return conn.execute("SELECT * FROM answers ORDER BY uses DESC, updated_at DESC").fetchall()


def delete_answer(conn, answer_id: int):
    conn.execute("DELETE FROM answers WHERE id=?", (answer_id,))
    conn.commit()


def dismiss_question(conn, question_id: int) -> int:
    """You chose not to answer a question: it is closed in every wording, nothing is saved, and the jobs that
    stopped on it are skipped (they cannot be sent without it). Returns how many jobs were skipped."""
    row = conn.execute("SELECT question_norm FROM questions WHERE id=?", (question_id,)).fetchone()
    if row is None:
        return 0
    norm, jobs = row["question_norm"], set()
    for r in conn.execute("SELECT id, question_norm, job_id FROM questions WHERE status='open'").fetchall():
        if r["question_norm"] == norm or same_question(norm, r["question_norm"]):
            conn.execute("UPDATE questions SET status='dismissed' WHERE id=?", (r["id"],))
            jobs.add(r["job_id"])
    for r in conn.execute("SELECT job_id, error FROM jobs WHERE status='needs_answer' AND error LIKE 'question: %'").fetchall():
        asked = normalize_question(r["error"][len("question: "):])
        if asked == norm or same_question(norm, asked):
            jobs.add(r["job_id"])
    skipped = 0
    for job_id in filter(None, jobs):
        skipped += conn.execute("UPDATE jobs SET status='skipped', error='you skipped a question it asks' "
                                "WHERE job_id=? AND status='needs_answer'", (job_id,)).rowcount
    conn.commit()
    return skipped


def retry_photo_jobs(conn) -> int:
    """With a profile photo saved, questions that only asked for a photo are closed and their jobs go back in the
    queue, as do jobs that stopped because a form needed one. Returns how many jobs were put back."""
    from jobbot.core.config import PHOTO_WORDS
    jobs = set()
    for r in conn.execute("SELECT id, question, job_id FROM questions WHERE status='open'").fetchall():
        if PHOTO_WORDS.search(r["question"] or ""):
            conn.execute("UPDATE questions SET status='answered' WHERE id=?", (r["id"],))
            jobs.add(r["job_id"])
    for r in conn.execute("SELECT job_id, error FROM jobs WHERE status IN ('needs_answer', 'needs_human')").fetchall():
        if r["job_id"] in jobs or PHOTO_WORDS.search(r["error"] or ""):
            conn.execute("UPDATE jobs SET status='scored', attempts=0, error=NULL WHERE job_id=?", (r["job_id"],))
            jobs.add(r["job_id"])
    conn.commit()
    return len(jobs)


def open_question(conn, question: str, options: list, job_id: str, company: str) -> int:
    norm = normalize_question(question)
    row = conn.execute("SELECT id FROM questions WHERE question_norm=? AND status='open'", (norm,)).fetchone()
    if row:
        return row["id"]
    import json
    cur = conn.execute(
        "INSERT INTO questions (question, question_norm, options, job_id, company, created_at) VALUES (?,?,?,?,?,?)",
        (question.strip(), norm, json.dumps(options or []), job_id, company, _now()))
    conn.commit()
    return cur.lastrowid


def open_questions(conn, distinct: bool = True):
    """Questions still waiting for an answer. A question already answered (in any wording) is closed here.
    distinct: the same question asked by several jobs is listed once (the Questions page and its badge)."""
    rows, seen = [], []
    for r in conn.execute("SELECT * FROM questions WHERE status='open' ORDER BY created_at").fetchall():
        if find_answer(conn, r["question"]):
            conn.execute("UPDATE questions SET status='answered' WHERE id=?", (r["id"],))
            continue
        if distinct and any(r["question_norm"] == n or same_question(r["question_norm"], n) for n in seen):
            continue
        seen.append(r["question_norm"])
        rows.append(r)
    conn.commit()
    return rows


# What the Jobs badge counts: every job you can still apply to (the Easy Apply queue, jobs waiting for you or that
# failed, and the "Apply yourself" list). Skipped, hidden and applied jobs are not counted.
TO_APPLY = ("scored", "manual", "needs_answer", "needs_human", "failed")


# Jobs you removed from your lists: kept (so later searches never add them back) but never shown or counted.
# Applications already sent can't be removed: they belong to your history and the Tracker.
REMOVABLE = ("scored", "manual", "reserve", "needs_answer", "needs_human", "failed", "skipped", "filtered", "given_up")


def remove_jobs(conn, job_ids: list[str]) -> int:
    """Takes jobs off every list; returns how many were removed. The status they had is kept for Undo."""
    marks = ",".join("?" for _ in REMOVABLE)
    done = 0
    for job_id in dict.fromkeys(job_ids):  # each once, in order
        cur = conn.execute(f"UPDATE jobs SET removed_from=status, status='removed', priority=NULL, updated_at=? "
                           f"WHERE job_id=? AND status IN ({marks})", (_now(), job_id, *REMOVABLE))
        done += cur.rowcount
    conn.commit()
    return done


def restore_jobs(conn, job_ids: list[str]) -> int:
    """Undo for remove_jobs: each job goes back to the list it was on."""
    done = 0
    for job_id in dict.fromkeys(job_ids):
        cur = conn.execute("UPDATE jobs SET status=COALESCE(removed_from, 'scored'), removed_from=NULL, updated_at=? "
                           "WHERE job_id=? AND status='removed'", (_now(), job_id))
        done += cur.rowcount
    conn.commit()
    return done


def to_apply_count(conn) -> int:
    marks = ",".join("?" for _ in TO_APPLY)
    return conn.execute(f"SELECT COUNT(*) FROM jobs WHERE status IN ({marks})", TO_APPLY).fetchone()[0]


# ---------- HR / recruiter contact details found for jobs ----------

def save_contact(conn, **fields):
    fields["created_at"] = _now()
    cols = ", ".join(fields)
    conn.execute(f"INSERT OR IGNORE INTO contacts ({cols}) VALUES ({', '.join('?' for _ in fields)})",
                 tuple(fields.values()))
    conn.commit()


def contacts_for(conn, job_id: str):
    return conn.execute("SELECT * FROM contacts WHERE job_id=? ORDER BY id", (job_id,)).fetchall()


def jobs_with_contacts(conn, limit: int = 200):
    return conn.execute(
        "SELECT j.job_id, j.title, j.company, j.url, j.status, j.applied_at, j.prepared "
        "FROM jobs j WHERE j.job_id IN (SELECT DISTINCT job_id FROM contacts) "
        "ORDER BY COALESCE(j.applied_at, j.updated_at) DESC LIMIT ?", (limit,)).fetchall()


# ---------- messages to recruiters / HR after applying ----------

def log_outreach(conn, **fields) -> int:
    fields["created_at"] = _now()
    cols = ", ".join(fields)
    cur = conn.execute(f"INSERT INTO outreach ({cols}) VALUES ({', '.join('?' for _ in fields)})",
                       tuple(fields.values()))
    conn.commit()
    return cur.lastrowid


def outreach_sent_today(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM outreach WHERE status='sent' AND date(created_at)=?",
                        (date.today().isoformat(),)).fetchone()[0]


# Used only for replies read before the AI was asked about this directly (its summaries of those emails).
LEFT_ROLE = re.compile(r"no longer (?:at|with|works?|working|employed|part of|in (?:the|this|that) role|handl)|"
                       r"(?:has|have) left (?:the|this|our)?\s*(?:company|organi[sz]ation|firm|role)|left the company", re.I)


def _address(text: str) -> str:
    m = re.search(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+", text or "")
    return m.group(0).lower() if m else ""


def stop_emailing(conn, sender: str, reason: str) -> str:
    """Adds the address in `sender` ("Name <a@b.com>" or a bare address) to the do-not-email list. Returns it ('' if none)."""
    address = _address(sender)
    if address:
        conn.execute("INSERT OR IGNORE INTO no_email (address, reason, created_at) VALUES (?, ?, ?)",
                     (address, reason[:200], datetime.now().isoformat(timespec="seconds")))
        conn.commit()
    return address


def no_email_reason(conn, address: str) -> str:
    """Why AutoApply must not email this address ('' when it may)."""
    row = conn.execute("SELECT reason FROM no_email WHERE address=?", (_address(address) or (address or "").lower(),)).fetchone()
    return row[0] if row else ""


def no_email_list(conn) -> dict:
    return {r[0]: r[1] for r in conn.execute("SELECT address, reason FROM no_email")}


def already_contacted(conn, job_id: str, recipient: str) -> bool:
    """Emailed, or a WhatsApp message is ready for this number already (one each, however often it is found)."""
    return conn.execute("SELECT 1 FROM outreach WHERE job_id=? AND lower(recipient)=lower(?) AND status IN ('sent', 'ready')",
                        (job_id, recipient)).fetchone() is not None


def all_outreach(conn, limit: int = 200):
    return conn.execute("SELECT * FROM outreach ORDER BY created_at DESC LIMIT ?", (limit,)).fetchall()


# ---------- LLM usage per model per day ----------

def llm_calls_today(conn, model: str) -> tuple[int, bool]:
    row = conn.execute("SELECT calls, exhausted FROM llm_usage WHERE model=? AND day=?",
                       (model, date.today().isoformat())).fetchone()
    return (row["calls"], bool(row["exhausted"])) if row else (0, False)


def llm_record(conn, model: str, exhausted: bool = False):
    day = date.today().isoformat()
    conn.execute("INSERT INTO llm_usage (model, day, calls, exhausted) VALUES (?,?,0,0) "
                 "ON CONFLICT(model, day) DO NOTHING", (model, day))
    if exhausted:
        conn.execute("UPDATE llm_usage SET exhausted=1 WHERE model=? AND day=?", (model, day))
    else:
        conn.execute("UPDATE llm_usage SET calls=calls+1 WHERE model=? AND day=?", (model, day))
    conn.commit()


def llm_calls_total_today(conn) -> int:
    """AI requests this account made today, across every model."""
    return conn.execute("SELECT COALESCE(SUM(calls), 0) FROM llm_usage WHERE day=?", (date.today().isoformat(),)).fetchone()[0]


def llm_usage_today(conn):
    return conn.execute("SELECT * FROM llm_usage WHERE day=?", (date.today().isoformat(),)).fetchall()
