"""Reply detection for the application tracker (optional, needs Gmail read access).

Looks only at emails that can be about your applications: LinkedIn application updates, and emails that come
from (or name) a company you applied to. Each email is matched to your applications, classified by the AI
(reply, interview, offer, rejection, or nothing), and the tracker card moves forward. Cards never move
backwards, and a card you moved yourself is only moved again by a later, stronger signal. Every email is
looked at once.
"""
import json
import re
from datetime import date, datetime, timedelta

from jobbot.ai import llm
from jobbot.core import config, db
from jobbot.integrations import gmail, notify

LINKEDIN_SENDERS = ("jobs-noreply@linkedin.com", "jobs-listings@linkedin.com", "hit-reply@linkedin.com",
                    "inmail-hit-reply@linkedin.com", "messages-noreply@linkedin.com")
ORDER = {"applied": 0, "replied": 1, "interview": 2, "rejected": 3, "offer": 4}
LOOKBACK_DAYS = 60
GENERIC_DOMAINS = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "linkedin.com", "googlemail.com",
                   "icloud.com", "proton.me", "rediffmail.com"}

PROMPT = """You read one email a job seeker received and decide what it means for their applications.
Return JSON only: {"job_id": "<one id from CANDIDATES, or null>", "stage": "replied|interview|offer|rejected|none",
"left": true|false, "summary": "<at most 15 words, what the email says, no personal data>"}

- left: true when the sender (or their automatic reply) says they no longer work at the company, have left, are no
  longer in that role or in hiring, or are the wrong person and point you to someone or somewhere else. Then the
  stage is none, unless the email also says something about the application itself (an interview, a rejection ...).

- replied: a person from the company answered (questions, asks for details, asks to connect or call),
  or the company sent an online assessment / test / assignment.
- interview: an interview (any round, including HR or technical) is offered, scheduled or confirmed.
- offer: a job or internship offer.
- rejected: they are not moving forward, the role is closed or filled, or the application was unsuccessful.
- none: automatic receipts ("application received", "thanks for applying", "your application was viewed"),
  job alerts, newsletters, marketing, or anything not about one of the CANDIDATES.
Pick job_id only when the email is clearly about that company and role (company name, role title or sender
domain). If unsure, use none."""


def _domain(address: str) -> str:
    m = re.search(r"@([\w.-]+)", address or "")
    return m.group(1).lower().removeprefix("mail.") if m else ""


def _norm(name: str) -> str:
    name = re.sub(r"\b(private|pvt|ltd|limited|inc|llc|llp|technologies|technology|solutions|labs|india|software|"
                  r"services|systems|group|corp|corporation|co)\b\.?", " ", (name or "").lower())
    return " ".join(re.sub(r"[^a-z0-9 ]+", " ", name).split())


def applications(conn) -> list[dict]:
    """Applied jobs from the last LOOKBACK_DAYS, with the email domains known for each company."""
    since = (date.today() - timedelta(days=LOOKBACK_DAYS)).isoformat()
    jobs = [dict(r) for r in db.tracked(conn) if (r["applied_at"] or "") >= since]
    for j in jobs:
        rows = conn.execute("SELECT value FROM contacts WHERE job_id=? AND kind='email' UNION "
                            "SELECT recipient FROM outreach WHERE job_id=? AND channel='email'",
                            (j["job_id"], j["job_id"])).fetchall()
        j["domains"] = sorted({d for (v,) in rows if (d := _domain(v)) and d not in GENERIC_DOMAINS})
        j["key"] = _norm(j["company"])
    return jobs


def queries(jobs: list[dict], days: int) -> list[str]:
    """Narrow Gmail searches: LinkedIn application updates, plus mail from or naming the companies."""
    when = f"newer_than:{days}d -in:sent -in:chats"
    out = [f"from:({' OR '.join(LINKEDIN_SENDERS)}) {when}"]
    domains = sorted({d for j in jobs for d in j["domains"]})
    for i in range(0, len(domains), 15):
        out.append(f"from:({' OR '.join(domains[i:i + 15])}) {when}")
    names = sorted({j["company"].strip() for j in jobs if len(j["key"]) >= 2})
    for i in range(0, len(names), 10):
        quoted = " OR ".join(f'"{n}"' for n in names[i:i + 10] if '"' not in n)
        if quoted:
            out.append(f"({quoted}) {when} -category:promotions -category:social")
    return out


def candidates(email: dict, jobs: list[dict]) -> list[dict]:
    """Applications this email could be about: same sender domain, or the company named in it."""
    dom = _domain(email["from"])
    blob = _norm(f"{email['from']} {email['subject']} {email['text'][:3000]}")
    hits = [j for j in jobs if (dom and dom in j["domains"]) or (j["key"] and len(j["key"]) >= 2
                                                                  and re.search(rf"\b{re.escape(j['key'])}\b", blob))]
    return hits[:6]


def should_move(current: str, new: str) -> bool:
    """Forward only, so a stage you set yourself is kept unless the email is a stronger signal."""
    if new not in ORDER or new == "applied":
        return False
    return ORDER[new] > ORDER.get(current, 0)


def _classify(email: dict, cands: list[dict]) -> dict:
    listing = [{"job_id": j["job_id"], "company": j["company"], "title": j["title"], "stage": j["stage"]} for j in cands]
    user = (f"FROM: {email['from']}\nSUBJECT: {email['subject']}\n"
            f"RECEIVED: {datetime.fromtimestamp(email['received']):%Y-%m-%d}\n\n{email['text'][:1800]}\n\n"
            f"CANDIDATES:\n{json.dumps(listing, ensure_ascii=False)}")
    res = llm.ask_json(PROMPT, user, purpose="scoring")
    return res if isinstance(res, dict) else {}


def scan(max_emails: int = 40, progress=None) -> dict:
    """Checks Gmail for replies and moves tracker cards. Returns what happened.
    progress(done, total) is told as each email is read (shown on the page while it runs)."""
    result = {"checked": 0, "moved": [], "skipped": 0}
    if not gmail.can_read():
        raise RuntimeError("Reply detection needs Gmail read access: turn it on again on the Tracker page.")
    conn = db.connect()
    try:
        jobs = applications(conn)
        if not jobs:
            return result
        oldest = min(datetime.fromisoformat(j["applied_at"]).date() for j in jobs if j["applied_at"])
        days = max(1, min(LOOKBACK_DAYS, (date.today() - oldest).days + 1))
        seen: set[str] = set()
        emails = []
        known = lambda mid: mid in seen or db.reply_scanned(conn, mid)  # noqa: E731  read before: not downloaded
        for q in queries(jobs, days):
            for e in gmail.search(q, max_results=25, skip=known):
                seen.add(e["id"])
                emails.append(e)
        emails.sort(key=lambda e: e["received"])  # oldest first, so stages advance in order
        by_id = {j["job_id"]: j for j in jobs}
        todo = emails[:max_emails]
        for done, email in enumerate(todo):
            if progress:
                progress(done, len(todo))
            cands = candidates(email, jobs)
            received = datetime.fromtimestamp(email["received"]).isoformat(timespec="seconds")
            base = {"message_id": email["id"], "sender": email["from"][:200], "received_at": received}
            if not cands:
                db.save_reply_scan(conn, **base, job_id=None, stage="none", summary="")
                result["skipped"] += 1
                continue
            res = _classify(email, cands)
            result["checked"] += 1
            if res.get("left") is True:
                company = (by_id.get(res.get("job_id") or "") or cands[0])["company"]
                address = db.stop_emailing(conn, email["from"], f"said they no longer work at {company} or are not in this role")
                if address:
                    print(f"[replies] {address} said they are no longer at {company} or in this role: "
                          "AutoApply will not email them again.")
                    if res.get("stage") == "replied":
                        res["stage"] = "none"  # that answer is not the company replying about the application
            job = by_id.get(res.get("job_id") or "")
            stage = res.get("stage") if res.get("stage") in ORDER or res.get("stage") == "none" else "none"
            summary = str(res.get("summary") or "")[:200]
            if job is None or stage == "none":
                db.save_reply_scan(conn, **base, job_id=None, stage="none", summary=summary)
                continue
            db.save_reply_scan(conn, **base, job_id=job["job_id"], stage=stage, summary=summary)
            if should_move(job["stage"], stage):
                note = f"{datetime.fromtimestamp(email['received']):%d %b}, email: {summary}"
                notes = f"{job['notes']}\n{note}".strip() if job.get("notes") else note
                db.set_stage(conn, job["job_id"], stage, notes, source="email")
                job["stage"], job["notes"] = stage, notes
                result["moved"].append({"job_id": job["job_id"], "company": job["company"], "title": job["title"],
                                        "stage": stage, "summary": summary})
                notify.alert(f"Tracker: {job['title']} at {job['company']} moved to {stage.title()}. {summary}")
    finally:
        conn.close()
    _save_state(result)
    return result


# ---------- when it last ran (per user) ----------

def _state_file():
    return config.DATA_DIR / "reply_state.json"


def mark_checked(moved: int = 0, error: str = ""):
    _state_file().parent.mkdir(parents=True, exist_ok=True)
    _state_file().write_text(json.dumps({"last_checked": datetime.now().isoformat(timespec="seconds"),
                                         "moved": moved, "error": error[:200]}), encoding="utf-8")


def _save_state(result: dict):
    mark_checked(len(result["moved"]))


def last_state() -> dict:
    try:
        return json.loads(_state_file().read_text(encoding="utf-8"))
    except (FileNotFoundError, ValueError):
        return {}
