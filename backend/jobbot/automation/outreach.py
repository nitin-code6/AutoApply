"""After an Easy Apply: a short personal note to the people who can move the application forward.

Contacts come from jobbot.automation.contacts (job description, the job poster's profile, contact info and posts as
read by the AutoApply extension in the user's own Chrome, company site, Hunter.io).
Channels (settings.json -> outreach.channels):
  email     sent automatically to the best address found (never guessed addresses)
  whatsapp  phone numbers are saved with a ready-to-send WhatsApp message; you send it from the app
One message per person per job, capped per day.
"""
import random
import re
import time
from pathlib import Path
from datetime import datetime, timedelta

from jobbot.ai import llm
from jobbot.automation import contacts
from jobbot.core import config, db, runtime
from jobbot.integrations import gmail


DRAFT_PROMPT = """You write a short email from a job candidate to a recruiter or hiring manager about one of their jobs.
It must read like a real person typed it in two minutes: plain, specific and brief. A busy recruiter reads it in
ten seconds on a phone. Use ONLY facts from the resume, EDUCATION and profile; never invent skills, numbers or experience.

job_id: the company's own job / requisition ID if the description gives one, otherwise the LinkedIn job ID below.

The body: 60-90 words in three short paragraphs, plain text, no bullet points, no headings, no emojis.
1. Greeting: "Hi <first name>," when Recipient is a person, otherwise "Dear Hiring Team,".
2. First paragraph (two sentences): what happened, as SITUATION says, naming the role exactly as given under
   "Role (name it this way)" and the company, e.g. "I applied for the <role> role at <company> on LinkedIn."
   (never claim an application was submitted when SITUATION says it was not yet). Then who you are in one
   sentence: degree and college from EDUCATION ("final-year" when still studying, otherwise "a <year> graduate")
   and the current role or internship if the resume has one, with the one or two skills that matter most here.
3. Second paragraph (one or two sentences): the single strongest fact from the resume for this job (a project,
   a tool, a result with a number if the resume has one), then one plain reason this company or role, tied to
   something concrete in the job description. Then a simple ask in the same paragraph or on its own, such as
   "Could you take a look at my attached resume?" or "Would you be open to a quick call?".
4. "Best regards," on its own line, and nothing after it (the signature is added automatically).
Do not repeat the role, the company or the job ID anywhere else in the body: the subject already has them.
Write in the first person, short sentences, everyday words. Never use: "I hope this email finds you well",
"I am writing to", "I am eager", "eager to", "I am excited", "excites me", "thrilled", "passionate", "dynamic",
"leverage", "I would appreciate the opportunity", "I believe I would be a great fit", "strong foundation",
"hands-on experience", "I am confident", "align", "valuable", "contribute to your team".
Never mention a notice period, start date or salary.
Return JSON: {"subject": "", "body": "...", "job_id": "the job ID you used, or empty"}"""


def settings() -> dict:
    s = config.load_settings().get("outreach", {})
    return {"enabled": True, "daily_cap": 10, "channels": ["email", "whatsapp"], "company_website": True,
            "post_search": True, "hunter": True, "hunter_min_score": 80, "follow_up_days": 6, **s}


def signature(profile: dict) -> str:
    """Fixed email signature, so contact details and links are always present and correct."""
    p = profile.get("personal", {})
    phone = " ".join(filter(None, [p.get("phone_country_code"), p.get("phone")]))
    lines = [p.get("full_name"), phone, p.get("personal_email"),
             f"LinkedIn: {p['linkedin']}" if p.get("linkedin") else "",
             f"GitHub: {p['github']}" if p.get("github") else "",
             f"Portfolio: {p['portfolio']}" if p.get("portfolio") else ""]
    return "\n".join(line for line in lines if line)


def situation(job: dict) -> str:
    """Where the candidate stands with this job, so the note never claims more than is true."""
    if job.get("status") == "applied" and job.get("applied_by") == "you":
        return "The candidate applied on the company's careers website."
    if job.get("status") == "applied":
        return "The candidate just applied to this job on LinkedIn."
    where = "on LinkedIn" if job.get("apply_type") == "easy" else "on the company's careers website"
    return (f"The candidate has not applied yet: they are interested and are applying {where}. Ask to be "
            "considered, or to be referred or pointed to the right person.")


def linkedin_id(job: dict) -> str:
    """The LinkedIn job ID, from the job's LinkedIn link. Empty for jobs found elsewhere."""
    m = re.search(r"linkedin\.com/jobs/view/(\d+)", job.get("url") or "")
    return m.group(1) if m else ""


def greet(body: str, name: str, channel: str) -> str:
    """Makes sure the note opens with the person's first name, when their name is known."""
    first = (name or "").split()[0] if (name or "").strip() else ""
    if not first or re.search(rf"\b{re.escape(first)}\b", body.split("\n")[0], re.I):
        return body
    rest = re.sub(r"^(hi|hello|dear|hey)\b[^,!\n]*[,!]?\s*", "", body, flags=re.I)
    gap = "\n\n" if channel == "email" else " "
    return f"{'Dear' if channel == 'email' else 'Hi'} {first},{gap}{rest}"


RESUME_LINE = "My resume is attached."

# A listing written like a social post: "🚀 We're Hiring: ...", "Urgent opening - ...", "Looking for a ..."
_HIRING_PREFIX = re.compile(
    r"^(?:(?:we(?:'|’)?re|we\s+are|now|urgent(?:ly)?)\s+)?(?:hiring|opening|job\s+opening|requirement|vacancy)"
    r"(?:\s*[:!|\-–—]+\s*|\s+for\s+(?:an?\s+|the\s+)?)"
    r"|^(?:(?:we(?:'|’)?re|we\s+are)\s+)?looking\s+for\s+(?:an?\s+)?"
    r"|^join\s+(?:us|our\s+team)\s+as\s+(?:an?\s+)?", re.I)


def _plain(text: str) -> str:
    """Text without emojis and decorative symbols, with single spaces."""
    import unicodedata
    kept = "".join(ch for ch in text if unicodedata.category(ch) not in ("So", "Sk", "Cs", "Co", "Cf")
                   and not 0xFE00 <= ord(ch) <= 0xFE0F)
    return re.sub(r"\s+", " ", kept).strip()


def short_role(title: str, company: str = "") -> str:
    """The role as a person would say it. Emojis, a "We're hiring:" style opening, a listing's extras after
    " - ", " | " or " / ", and a trailing "at <company>" are left out
    ("🚀 We're Hiring: Founding Cloud Intern at Honest Cyber" -> "Founding Cloud Intern")."""
    plain = _plain(title or "")
    for _ in range(2):  # "Urgent hiring: We're hiring - X" has two openings
        plain = _HIRING_PREFIX.sub("", plain).strip(" :!-|–—")
    role = re.split(r"\s+[-/–—]\s+|\s*\|\s*", plain)[0].strip()
    role = re.sub(r"\s+@\s+.*$", "", role)                          # "Data Analyst @ Acme"
    name = _plain(company or "")
    if name:
        role = re.sub(rf"\s+(?:at|with)\s+{re.escape(name)}\b.*$", "", role, flags=re.I)
    role = role.strip(" .,:;!-")
    return role or _plain(title or "") or (title or "").strip()


def email_subject(job: dict, ref: str, profile: dict) -> str:
    """The subject a recruiter can sort by: the role, the job ID and who is writing, the same way every time.
    A very long role is shortened so the job ID is never cut off."""
    role = short_role(job.get("title"), job.get("company")) or "the open role"
    who = (profile.get("personal", {}).get("full_name") or "").strip()
    id_part = f" (Job ID {ref})" if ref else ""
    core = f"{role}{id_part}"
    for subject in (f"Application: {core} - {who}", f"{core} - {who}", core):
        subject = subject.removesuffix(" - ")
        if len(subject) <= 90:
            return subject
    room = 90 - len(id_part) - 1
    return f"{role[:room].rstrip()}…{id_part}"


def education_line(profile: dict) -> str:
    """The main education entry, as a short fact for the note ("B.Tech Computer Science, XYZ College, 2026, still studying")."""
    edu = next((e for e in profile.get("education") or [] if isinstance(e, dict) and e.get("school")), None)
    if not edu:
        return "not given"
    parts = [" ".join(filter(None, [str(edu.get("degree") or "").strip(), str(edu.get("field") or "").strip()])),
             str(edu.get("school") or "").strip(), str(edu.get("end") or "").strip()]
    return ", ".join(filter(None, parts)) + (", still studying" if edu.get("currently_studying") else "")


def draft(job: dict, channel: str, recipient: str, resume_info: dict, profile: dict, name: str = "") -> dict:
    personal = profile.get("personal", {})
    lid = linkedin_id(job)
    user = (f"Channel: {channel}\nRecipient: {recipient}\nSITUATION: {situation(job)}\n"
            f"JOB: {job.get('title')} at {job.get('company')}\nRole (name it this way): {short_role(job.get('title'), job.get('company'))}\n"
            f"LinkedIn job ID: {lid or 'none'}\n"
            f"{(job.get('description') or '')[:3000]}\n\n"
            f"RESUME:\n{resume_info.get('text', '')[:4000]}\n\n"
            f"EDUCATION: {education_line(profile)}\n"
            f"Candidate: {personal.get('full_name')}, phone {personal.get('phone_country_code', '')} "
            f"{personal.get('phone', '')}, LinkedIn {personal.get('linkedin', '')}")
    reply = llm.ask_json(DRAFT_PROMPT, user, purpose="scoring")
    body = greet(str(reply.get("body", "")).strip(), name, channel)
    ref = str(reply.get("job_id") or "").strip() or lid
    subject = email_subject(job, ref, profile) if channel == "email" else ""   # the role and job ID live here
    # the resume is mentioned once: the AI's own words ("my resume (attached)") are kept, else one plain line
    if channel == "email" and not re.search(r"\bresume\b[^\n]*\battach|\battach[^\n]*\bresume\b", body, re.I):
        text, _, closing = body.rstrip().rpartition("\n\n") if "\n\n" in body.strip() else (body, "", "")
        body = "\n\n".join(filter(None, [text.rstrip(), RESUME_LINE, closing.strip()]))   # before "Best regards,"
    if channel == "email":
        # filler the AI sometimes writes anyway, and a blank line above the closing
        body = re.sub(r"\bI am writing to apply for\b", "I have applied for", body)
        body = re.sub(r"^(?:Hi|Hello|Hey) (Hiring Team|Team|Recruiter|Hiring Manager),", r"Dear \1,", body)
        body = re.sub(r"(?im)\n*^((?:best|kind|warm) regards|regards|thank you|thanks|sincerely),?\s*$", r"\n\n\1,", body, count=1)
        # the bullet points stand apart: a blank line before and after them
        body = re.sub(r"(?m)^(?!- )(.+)\n(?=- )", r"\1\n\n", body)
        body = re.sub(r"(?m)^(- .+)\n(?!- |\n)", r"\1\n\n", body)
        body = body.rstrip() + "\n\n" + signature(profile)
    elif channel == "whatsapp":
        links = profile.get("personal", {})
        extra = " ".join(filter(None, [links.get("linkedin"), links.get("portfolio")]))
        body = (body + ("\n" + extra if extra else ""))[:600]
    return {"subject": subject[:120], "body": body}


def whatsapp_text(job: dict, profile: dict, name: str = "") -> str:
    """The WhatsApp note: a few short lines a recruiter reads in one glance. Says only what is true (applied or
    still to apply), names the role and job ID, and offers the resume in the chat."""
    p = profile.get("personal", {})
    full = (p.get("full_name") or " ".join(filter(None, [p.get("first_name"), p.get("last_name")]))).strip()
    edu = next((e for e in profile.get("education") or [] if isinstance(e, dict) and e.get("school")), {})
    degree = str(edu.get("degree") or "").strip()  # the degree only ("B.Tech"), not the branch
    who = f"a {degree} {'student' if edu.get('currently_studying') else 'graduate'}" if degree else ""
    school = str(edu.get("school") or "").strip()
    about = f"{who} from {school}" if who and school else who or school
    ref = linkedin_id(job)
    role = f"the {short_role(job.get('title'), job.get('company')) or 'open'} role at {job.get('company') or 'your company'}" + (f" (Job ID {ref})" if ref else "")
    did = "have applied for" if job.get("status") == "applied" else "am interested in"
    first = (name or "").split()[0] if (name or "").strip() else ""
    intro = f"I'm {full}, {about}." if full and about else f"I'm {full}." if full else ""
    lines = [f"Hello {first}," if first else "Hello,",
             " ".join(filter(None, [intro, f"I {did} {role}."])),
             "I'd be glad to share my resume here or have a quick call, whichever suits you.",
             f"LinkedIn: {p['linkedin']}" if p.get("linkedin") else "",
             "Thank you," + (f"\n{full.split()[0]}" if full else "")]
    return "\n\n".join(line for line in lines if line)


def job_resume(job: dict):
    """The resume file to send for this job: the one chosen for it, or your only resume. None if unclear."""
    chosen = config.RESUME_DIR / Path(job.get("resume") or "").name  # only a file in your resumes folder
    if job.get("resume") and chosen.is_file():
        return chosen
    files = config.resume_files()
    return files[0] if len(files) == 1 else None


def after_apply(page, job: dict, resume_info: dict, profile: dict, linkedin_pages: dict | None = None) -> dict:
    """Contacts the hiring team for a job just applied to. Never raises: outreach must not break applying.
    linkedin_pages: what the user's own Chrome read on LinkedIn (see contacts.find).
    Returns {"outcome": "sent" | "already" | "none" | "phone" | "no_gmail" | "limit" | "no_resume" | "failed" | "off",
    "message": one line for the user}."""
    opts = settings()
    company = job.get("company") or "this company"
    if not opts["enabled"]:
        return {"outcome": "off", "message": "Recruiter emails are off (Settings, Recruiter emails)."}
    conn = db.connect()
    try:
        return _run(page, job, resume_info, profile, opts, conn, linkedin_pages)
    except Exception as e:
        print(f"  [outreach] stopped: {type(e).__name__}: {e}")
        return {"outcome": "failed", "message": f"The recruiter search for {company} stopped: {e}"[:300]}
    finally:
        conn.close()


def _run(page, job, resume_info, profile, opts, conn, linkedin_pages=None):
    from jobbot.automation import contacts as finder

    print("  [outreach] looking for HR / recruiter contact details ...")
    found = finder.find(page, job, use_company_site=opts.get("company_website", True),
                        use_post_search=opts.get("post_search", True),
                        hunter_min_score=opts.get("hunter_min_score", 80) if opts.get("hunter", True) else None,
                        linkedin_pages=linkedin_pages)
    # Contacts saved earlier for this job (for example read by the extension right after applying) count too,
    # so Find recruiter later still knows them even though this server cannot see LinkedIn.
    known = {(c["kind"], c["value"]) for c in found}
    for row in db.contacts_for(conn, job["job_id"]):
        if (row["kind"], row["value"]) not in known:
            found.append({"kind": row["kind"], "value": row["value"], "source": row["source"] or "saved earlier",
                          "name": row["name"] or "", "title": row["title"] or "",
                          "auto_send": bool(row["auto_send"]) if row["auto_send"] is not None else True,
                          "url": row["source_url"] or ""})
    for c in found:
        db.save_contact(conn, job_id=job["job_id"], company=job.get("company"), name=c["name"], title=c["title"],
                        kind=c["kind"], value=c["value"], source=c["source"], auto_send=int(c.get("auto_send", True)),
                        source_url=c.get("url", ""))
    blocked = db.no_email_list(conn)  # people who said they left the company or the role
    emails = [c for c in found if c["kind"] == "email" and c.get("auto_send", True)  # verified / published only
              and c["value"].lower() not in blocked]
    phones = [c for c in found if c["kind"] == "phone"]
    posters = [c for c in found if c["kind"] == "linkedin"]
    print(f"  [outreach] found {len(emails)} email(s), {len(phones)} phone number(s), {len(posters)} recruiter profile(s)")

    def record(channel, recipient, info, note, status, error=None):
        db.log_outreach(conn, job_id=job["job_id"], company=job.get("company"), channel=channel, recipient=recipient,
                        recipient_info=info, subject=note.get("subject", ""), body=note.get("body", ""),
                        status=status, error=error)

    company = job.get("company") or "this company"
    result = {"outcome": "none", "message": f"No hiring contact found for {company}. You can apply on their site, "
                                            "or try Find recruiter again later."}

    # 1. Email: send to the best address found, with the resume chosen for this job attached. The others found stay
    # on HR contacts and the job's details, where you can send to them too.
    if "email" in opts["channels"] and emails:
        result = send_email(conn, job, emails[0], resume_info, profile, opts)

    # 2. Phone: prepare a WhatsApp message for you to send from the app.
    if "whatsapp" in opts["channels"] and phones:
        best = phones[0]
        if not db.already_contacted(conn, job["job_id"], best["value"]):
            who = best["name"] or f"the recruiter at {job.get('company')}"
            note = {"subject": "", "body": whatsapp_text(job, profile, best["name"])}
            record("whatsapp", best["value"], best["source"], note, "ready")
            print(f"  [outreach] phone {best['value']} saved with a WhatsApp message ready in the app")
        if result["outcome"] == "none":
            result = {"outcome": "phone", "message": f"No email for {company}, but a phone number is saved with a "
                                                     "WhatsApp message ready on HR contacts."}
    print(f"  [outreach] {result['message']}")
    return result


FOLLOW_UP_GAP = 180   # seconds between two follow-ups (and a little more, at random): steady, never a burst
# (an email after applying needs no pause: applications are minutes apart, and it holds the shared browser)


def seconds_since_last_email(conn) -> float:
    row = conn.execute("SELECT MAX(created_at) FROM outreach WHERE channel='email' AND status='sent'").fetchone()
    if not row or not row[0]:
        return float("inf")
    return (datetime.now() - datetime.fromisoformat(row[0])).total_seconds()


def space_out(conn, gap: float):
    """Waits until `gap` seconds (plus up to a third more, at random) have passed since the last email sent: a
    personal Gmail account sending emails seconds apart looks like a bulk sender to spam filters."""
    wait = gap * random.uniform(1, 1.33) - seconds_since_last_email(conn)
    if wait > 0:
        runtime.wait(wait)


def send_email(conn, job: dict, contact: dict, resume_info: dict, profile: dict, opts: dict) -> dict:
    """Emails one found contact a note for this job, with the job's resume attached. Once per address per job.
    Returns {"outcome": "sent" | "already" | "no_resume" | "no_gmail" | "limit" | "failed", "message"}."""
    company = job.get("company") or "this company"
    to = contact["value"]
    resume = job_resume(job)
    if db.already_contacted(conn, job["job_id"], to):
        return {"outcome": "already", "message": f"{to} at {company} was already emailed for this job."}
    left = db.no_email_reason(conn, to)
    if left:
        print(f"  [outreach] not emailing {to}: they {left}")
        return {"outcome": "left", "message": f"Not sent: {to} {left}, so AutoApply does not email them."}
    if resume is None:
        print("  [outreach] no resume chosen for this job, so no email was sent (the contact is saved)")
        return {"outcome": "no_resume", "message": f"Found {to} at {company}, but no resume is chosen for this job, "
                                                   "so nothing was sent."}
    if not gmail.can_send():
        print("  [outreach] Gmail sending is not allowed yet (Setup -> Connect Gmail); email saved in Contacts")
        return {"outcome": "no_gmail", "message": f"Found {to} at {company}, but Gmail cannot send yet: connect it on Setup."}
    if db.outreach_sent_today(conn) >= opts["daily_cap"]:
        print(f"  [outreach] daily limit of {opts['daily_cap']} messages reached")
        return {"outcome": "limit", "message": f"Found {to} at {company}, but today's email limit of {opts['daily_cap']} "
                                               "is reached. Try again tomorrow, or raise it in Settings."}
    note = earlier_email(conn, job["job_id"], contact)
    if note is None:
        who = f"{contact['name']} ({contact['title']})" if contact.get("name") else to
        note = draft(job, "email", who, resume_info, profile, name=contact.get("name", ""))

    def record(status, error=None, sent=None):
        db.log_outreach(conn, job_id=job["job_id"], company=job.get("company"), channel="email", recipient=to,
                        recipient_info=contact.get("source"), subject=note.get("subject", ""), body=note.get("body", ""),
                        status=status, error=error, gmail_thread=(sent or {}).get("thread_id"),
                        message_id=(sent or {}).get("message_id"))

    try:
        sent = gmail.send_email(to, note["subject"], note["body"], attachments=[resume])
    except Exception as e:
        record("failed", str(e)[:300])
        print(f"  [outreach] email to {to} failed: {e}")
        return {"outcome": "failed", "message": f"Email to {to} failed: {e}"[:300]}
    record("sent", sent=sent)
    print(f"  [outreach] email sent to {to} (found in {contact.get('source')})")
    return {"outcome": "sent", "message": f"Email sent to {to} at {company}, with {resume.name} attached."}


def earlier_email(conn, job_id: str, contact: dict) -> dict | None:
    """The email already sent for this job, so a second HR of the company gets the same note. Only its greeting
    changes, to this person's name (from the contact, or a first.last address) or the hiring team. None if none."""
    row = conn.execute("SELECT subject, body FROM outreach WHERE job_id=? AND channel='email' AND status='sent' "
                       "ORDER BY id LIMIT 1", (job_id,)).fetchone()
    if row is None or not row["body"]:
        return None
    name = (contact.get("name") or "").strip()
    parts = re.split(r"[._-]", contact["value"].split("@")[0])
    if not name and len(parts) == 2 and all(re.fullmatch(r"[A-Za-z]{2,}", x) for x in parts):
        name = " ".join(x.capitalize() for x in parts)
    first, _, rest = row["body"].partition("\n")
    if re.match(r"(dear|hi|hello)\b", first.strip(), re.I) and first.rstrip().endswith(","):
        body = f"Dear {name or 'Hiring Team'},\n{rest}"
    else:
        body = row["body"]
    return {"subject": row["subject"] or "", "body": body}


def send_to(job_id: str, address: str) -> dict:
    """You chose one of the emails found for a job (HR contacts or the job's details): it gets the same note and
    resume. Only addresses saved for this job are accepted, so nothing is ever sent to a typed or guessed address."""
    from jobbot.ai import resume_parser

    conn = db.connect()
    try:
        row = db.get(conn, job_id)
        if row is None:
            return {"outcome": "failed", "message": "Job not found."}
        contact = next((dict(c) for c in db.contacts_for(conn, job_id)
                        if c["kind"] == "email" and c["value"].lower() == address.strip().lower()), None)
        if contact is None:
            return {"outcome": "failed", "message": f"{address} is not a contact found for this job."}
        job = dict(row)
        resume_info = resume_parser.load_index().get(job.get("resume") or "", {})
        return send_email(conn, job, contact, resume_info, config.load_profile(), settings())
    finally:
        conn.close()


# ---------- emails that could not be delivered ----------

# Gmail's "Address not found" and other servers' permanent failures. A delay ("will keep trying") is not one.
HARD_BOUNCE = re.compile(r"address not found|does(?: not|n.t) exist|user unknown|unknown user|no such user|"
                         r"mailbox (?:unavailable|not found|does not exist)|recipient address rejected|invalid recipient|"
                         r"wasn.t delivered|couldn.t be delivered|could not be delivered|undeliverable|\b550\b", re.I)
SOFT_BOUNCE = re.compile(r"\(delay\)|will (?:keep )?try|temporar|has not yet been delivered", re.I)
ADDRESS = re.compile(r"[\w.+'-]+@[\w-]+(?:\.[\w-]+)+")
BOUNCED = "could not be reached: an email to them bounced (the address does not exist or refuses mail)"


def check_bounces(days: int = 30) -> list[str]:
    """Reads Gmail's delivery-failure messages (each once). An address AutoApply emailed that failed for good goes on
    the do-not-email list: no follow-up, nothing for another job. Returns the addresses added."""
    if not gmail.can_read():
        return []
    added = []
    conn = db.connect()
    try:
        sent = {r[0].lower() for r in conn.execute(
            "SELECT DISTINCT recipient FROM outreach WHERE channel='email' AND status='sent'") if r[0]}
        if not sent:
            return []
        # read once each, under their own key: the reply check may have looked at the same message already
        known = lambda mid: db.reply_scanned(conn, f"bounce:{mid}")  # noqa: E731
        for e in gmail.search(f"from:(mailer-daemon OR postmaster) newer_than:{days}d", max_results=25, skip=known):
            text = f"{e['subject']} {e['text'][:4000]}"
            hard = HARD_BOUNCE.search(text) and not SOFT_BOUNCE.search(text)
            hit = sorted({a.lower() for a in ADDRESS.findall(text)} & sent) if hard else []
            for address in hit:
                if not db.no_email_reason(conn, address):
                    db.stop_emailing(conn, address, BOUNCED)
                    added.append(address)
                    print(f"  [outreach] the email to {address} bounced: AutoApply will not email that address again.")
            received = datetime.fromtimestamp(e["received"]).isoformat(timespec="seconds")
            db.save_reply_scan(conn, message_id=f"bounce:{e['id']}", sender=e["from"][:200], received_at=received, job_id=None,
                               stage="none", summary=f"delivery failure: {', '.join(hit)}"[:200] if hit else "")
    finally:
        conn.close()
    return added


# ---------- one follow-up when nobody answered ----------

FOLLOW_UP_WINDOW = 30  # emails older than this many days are not followed up any more


def follow_ups_due(conn, days: int) -> list[dict]:
    """Recruiter emails sent at least `days` days ago, for jobs still at Applied (no reply, interview or
    rejection seen), that were not followed up yet. One follow-up per email, never a second."""
    now = datetime.now()
    rows = conn.execute(
        "SELECT o.*, j.title FROM outreach o JOIN jobs j ON j.job_id = o.job_id "
        "WHERE o.channel='email' AND o.status='sent' AND o.follow_up_of IS NULL "
        "AND o.created_at <= ? AND o.created_at >= ? AND j.status='applied' AND COALESCE(j.stage, 'applied')='applied' "
        "AND NOT EXISTS (SELECT 1 FROM outreach f WHERE f.follow_up_of = o.id AND f.status IN ('sent', 'skipped')) "
        "ORDER BY o.id",
        ((now - timedelta(days=days)).isoformat(timespec="seconds"),
         (now - timedelta(days=FOLLOW_UP_WINDOW)).isoformat(timespec="seconds"))).fetchall()
    return [dict(r) for r in rows]


def follow_up_note(original: dict, profile: dict) -> dict:
    """A short reminder answering the first email: same greeting, the role, the date it was sent."""
    first = (original.get("body") or "").split("\n", 1)[0].strip()
    greeting = first if re.match(r"(dear|hi|hello)\b", first, re.I) and first.endswith(",") else "Dear Hiring Team,"
    sent_on = datetime.fromisoformat(original["created_at"]).strftime("%d %B")
    subject = original.get("subject") or f"Application for {original.get('title') or 'the role'}"
    body = (f"{greeting}\n\nI wanted to follow up on my email of {sent_on} about the {original.get('title') or 'open'} "
            f"role at {original.get('company') or 'your company'}. I am still very interested and would be glad to "
            "share anything else that helps. My resume is attached to my earlier email.\n\nThank you for your time.\n\n"
            f"Best regards,\n\n{signature(profile)}")
    return {"subject": subject if subject.lower().startswith("re:") else f"Re: {subject}", "body": body}


def send_follow_ups() -> list[str]:
    """Sends the follow-ups that are due, within today's email limit. Only runs with reply detection (Gmail read
    access): without it a reply would go unnoticed and they would be reminded after answering."""
    opts = settings()
    days = int(opts.get("follow_up_days") or 0)
    if not opts["enabled"] or days <= 0 or not gmail.can_send() or not gmail.can_read():
        return []
    profile = config.load_profile()
    done = []
    conn = db.connect()
    try:
        reminded = {r[0] for r in conn.execute("SELECT DISTINCT job_id FROM outreach WHERE follow_up_of IS NOT NULL "
                                               "AND status='sent'")}
        for original in follow_ups_due(conn, days):
            if db.outreach_sent_today(conn) >= opts["daily_cap"]:
                print(f"  [outreach] daily limit of {opts['daily_cap']} reached; the other follow-ups wait")
                break
            # One reminder per job, and only to a hiring inbox or a person (never info@, brands@, a job board ...)
            left = db.no_email_reason(conn, original["recipient"])
            why_not = (f"they {left}" if left
                       else "a reminder already went to another address for this job" if original["job_id"] in reminded
                       else "not a hiring contact" if not (contacts.emails_in(original["recipient"])
                                                            and contacts.is_job_contact(original["recipient"])) else "")
            if why_not:
                db.log_outreach(conn, job_id=original["job_id"], company=original["company"], channel="email",
                                recipient=original["recipient"], recipient_info="follow-up", status="skipped",
                                subject=follow_up_note(original, profile)["subject"], error=why_not,
                                follow_up_of=original["id"])
                print(f"  [outreach] no follow-up to {original['recipient']}: {why_not}")
                continue
            if not (original.get("gmail_thread") and original.get("message_id")):
                # sent before AutoApply kept the thread: find it in Sent, so the follow-up still answers it
                try:
                    found = gmail.find_sent(original["recipient"], original.get("subject") or "")
                except Exception as e:
                    print(f"  [outreach] could not look in Sent for the email to {original['recipient']}: {e}")
                    continue  # try again on the next check
                if not found:
                    db.log_outreach(conn, job_id=original["job_id"], company=original["company"], channel="email",
                                    recipient=original["recipient"], recipient_info="follow-up", status="skipped",
                                    subject=follow_up_note(original, profile)["subject"],
                                    error="the first email is not in Gmail Sent, so a follow-up would arrive as a new email",
                                    follow_up_of=original["id"])
                    print(f"  [outreach] no follow-up to {original['recipient']}: the first email is not in Gmail Sent")
                    continue
                conn.execute("UPDATE outreach SET gmail_thread=?, message_id=? WHERE id=?",
                             (found["thread_id"], found["message_id"], original["id"]))
                conn.commit()
                original.update(gmail_thread=found["thread_id"], message_id=found["message_id"])
            try:
                answered = gmail.heard_back(original.get("gmail_thread") or "", original["recipient"], original["created_at"])
            except Exception as e:
                print(f"  [outreach] could not check Gmail for a reply from {original['recipient']}: {e}")
                continue  # never remind without being sure nobody answered: try again on the next check
            if answered:
                db.log_outreach(conn, job_id=original["job_id"], company=original["company"], channel="email",
                                recipient=original["recipient"], recipient_info="follow-up", status="skipped",
                                subject=follow_up_note(original, profile)["subject"],
                                error="they already answered, so no reminder", follow_up_of=original["id"])
                job = db.get(conn, original["job_id"])
                if job is not None and (job["stage"] or "applied") == "applied":
                    db.set_stage(conn, original["job_id"], "replied", source="email")  # the Tracker shows it
                print(f"  [outreach] no follow-up to {original['recipient']}: they already answered")
                continue
            note = follow_up_note(original, profile)
            space_out(conn, FOLLOW_UP_GAP)
            fields = dict(job_id=original["job_id"], company=original["company"], channel="email",
                          recipient=original["recipient"], recipient_info="follow-up", subject=note["subject"],
                          body=note["body"], follow_up_of=original["id"])
            try:
                sent = gmail.send_email(original["recipient"], note["subject"], note["body"],
                                        thread_id=original["gmail_thread"], in_reply_to=original["message_id"])
            except Exception as e:
                db.log_outreach(conn, **fields, status="failed", error=str(e)[:300])
                print(f"  [outreach] follow-up to {original['recipient']} failed: {e}")
                continue
            db.log_outreach(conn, **fields, status="sent", gmail_thread=sent.get("thread_id"),
                            message_id=sent.get("message_id"))
            print(f"  [outreach] follow-up sent to {original['recipient']} ({original['title']} at {original['company']})")
            done.append(original["recipient"])
            reminded.add(original["job_id"])
    finally:
        conn.close()
    return done
