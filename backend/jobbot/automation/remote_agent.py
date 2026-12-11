"""The Easy Apply agent for the Chrome extension: the extension shows each page of the Easy Apply form (a numbered
snapshot of its fields, see snapshot.py) and does the actions this returns, in the user's own Chrome and with
their own LinkedIn login. The decisions, saved answers and the job's record stay here on the server."""
import json
import re
import secrets
import threading
import time
from datetime import datetime

from jobbot.ai import answers
from jobbot.ai import llm
from jobbot.ai.unpaid import asks_about_unpaid
from jobbot.automation import snapshot
from jobbot.automation.agent import CONFIRM_WORDS, FILLING_RULES, SUBMIT_WORDS, Agent
from jobbot.core import config, db

TAB_CLOSED = "the LinkedIn tab was closed"  # what the extension reports when its tab goes away mid-application
LIMIT_FILE = "linkedin_limit.txt"  # in the account's data folder: the day LinkedIn's Easy Apply limit was reached


def mark_linkedin_limit():
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        (config.DATA_DIR / LIMIT_FILE).write_text(time.strftime("%Y-%m-%d"), encoding="utf-8")
    except OSError:
        pass


def linkedin_limit_today() -> bool:
    """True when LinkedIn said today that this account reached its daily Easy Apply limit."""
    try:
        return (config.DATA_DIR / LIMIT_FILE).read_text(encoding="utf-8").strip() == time.strftime("%Y-%m-%d")
    except OSError:
        return False

# A short prompt for LinkedIn Easy Apply forms only, so each step is quicker to answer; the filling rules are in
# agent.py.
EASY_APPLY_PROMPT = """You are filling out a LinkedIn Easy Apply form (a dialog with a few pages) for the candidate.
Each turn you get the dialog as a numbered list of interactive elements and its visible text. Reply with JSON only:

{"thought": "short reasoning", "memo": "short notes for yourself", "actions": [ ...1 to 12 actions... ]}

Actions (i = the element number):
  {"type": "fill", "i": 3, "value": "text"}          type into an input/textarea
  {"type": "select", "i": 5, "value": "Option text"}  a <select>, dropdown or typeahead
  {"type": "check", "i": 7}                           tick a checkbox or choose a radio button
  {"type": "uncheck", "i": 7}                         untick a checkbox (Follow company)
  {"type": "upload", "i": 9, "file": "resume"}        attach the resume ("photo": the candidate's profile photo)
  {"type": "click", "i": 12}                          click a button (Next, Review, Submit application, Done)
  {"type": "scroll", "direction": "down"}
  {"type": "ask_user", "i": 14, "question": "exact question text", "options": ["Yes", "No"]}
  {"type": "need_human", "reason": "..."}             stuck, CAPTCHA, broken page
  {"type": "done", "summary": "..."}                  ONLY when the dialog says the application was sent
  {"type": "failed", "reason": "..."}                 the job is closed or cannot be applied to

Fill every field you can on this page in one reply, then at most ONE click as the LAST action (Next / Review /
Submit application). Contact fields LinkedIn has already filled can stay as they are. If a resume with the
file name of the RESUME BEING SUBMITTED is listed, select it instead of uploading. Untick "Follow company" with uncheck (never click it).
A box with role "combobox" (Location, City and other typeaheads) takes a suggestion from its list: use select
with the city name only (e.g. "Bhopal"), never fill. A field with a maxlength gets a value no longer than that.
If you clicked Next and the same page came back, a field is still invalid or empty: look for "invalid": true,
required fields without a value, and error messages, and fix that field instead of clicking Next again.
Fix any error messages before clicking again.

""" + FILLING_RULES

FORM_CLOSED = "the Easy Apply form did not open"
SAME_PAGE_LIMIT = 8  # the same page of a form coming back this often: it does not accept the answers
NO_PHOTO = "This form asks for a photo: add a profile photo on the Profile page, and the job is tried again."

# What the extension can do in the page; everything else is handled here or refused.
CLIENT_ACTIONS = {"fill", "select", "check", "uncheck", "upload", "click", "press", "scroll", "wait"}
PAGE_CHANGING = {"click", "press"}
SESSION_MINUTES = 30  # a session left idle this long (Chrome closed mid-form) is forgotten
_sessions: dict[str, "RemoteAgent"] = {}
_lock = threading.Lock()


class RemoteAgent(Agent):
    """One application, driven step by step by the extension."""

    def __init__(self, user_id: int, job: dict, settings: dict, resume_info: dict, profile: dict):
        self.user_id = user_id
        self.job = job
        self.job_key = str(job["job_id"])
        self.resume_path = str(config.RESUME_DIR / job["resume"])
        self.settings = settings
        self.resume_info = resume_info
        self.profile = profile
        self.history: list[dict] = []
        self.memo = ""
        self.submit_clicked = False
        self.email = config.secret("APPLY_EMAIL")
        self.step_no = 0
        self.notes: list[str] = []
        self.recent_sigs: list[str] = []
        self.last_actions: list[dict] = []
        self.last_url = ""
        self.touched = time.time()
        self.in_form = False      # the form has been seen open
        self.same_page = ("", 0)  # the page of the form last seen, and how often in a row
        self.dates_tried = {}     # a date field's label -> the values it was given
        self.conn = None  # opened for each request (requests run in different threads)

    def _system(self) -> str:
        """The Easy Apply prompt and rules, then the candidate's profile, pay facts and resume."""
        return EASY_APPLY_PROMPT + self._facts()

    # ---------- one step ----------

    def step(self, snap: dict, results: list[str]) -> dict:
        """The page as the extension sees it now, plus what its last actions did ->
        {"actions": [...]} to do next, or {"status": ..., "reason": ...} when this application is finished."""
        self.conn = db.connect()
        try:
            return self._step(snap, results)
        finally:
            if self.conn is not None:
                self.conn.close()
                self.conn = None

    def _step(self, snap: dict, results: list[str]) -> dict:
        self.touched = time.time()
        if self.last_actions:
            self.history.append({"step": self.step_no, "url": self.last_url, "actions": self.last_actions,
                                 "thought": "", "result": " | ".join(str(r) for r in results)[:600]})
            self.last_actions = []
        snap = _clean_snapshot(snap)
        lowered = snap["text"].lower()
        if self.submit_clicked and any(w in lowered for w in CONFIRM_WORDS):
            return self.finish("applied", "confirmation shown")
        if any(p in lowered for p in snapshot.CAPTCHA_PHRASES):
            return self.finish("needs_human", "LinkedIn showed a security check; finish it in Chrome")
        if (not self.submit_clicked and config.skip_unpaid(self.settings) and not self.job.get("priority")
                and not (self.job.get("reason") or "").startswith(db.CHOSEN_UNPAID)):
            for el in snap["elements"]:  # the post did not say so, but a question on its form does
                if el.get("tag") not in ("input", "select", "textarea"):
                    continue
                asked = " ".join(str(el.get(k) or "") for k in ("group", "label"))
                if asks_about_unpaid(asked):
                    return self.finish("filtered", f"unpaid: the form asks \"{asked.strip()[:120]}\"")
        stuck = self._stuck(snap)
        if stuck:
            return stuck
        for _ in range(3):  # a saved answer found for an ask_user is fed back without another round trip
            if self.step_no >= self.settings["agent_max_steps"]:
                return self.finish("failed", f"gave up after {self.settings['agent_max_steps']} steps")
            self.step_no += 1
            reply = llm.ask_json(self._system(), self._user(snap, self.step_no - 1, self.notes), purpose="form")
            self.notes = []
            if isinstance(reply, dict) and reply.get("memo"):
                self.memo = str(reply["memo"])[:800]
            actions = reply.get("actions") if isinstance(reply, dict) else reply
            if isinstance(actions, dict):
                actions = [actions]
            if not actions:
                self.notes.append("You returned no actions. Return at least one.")
                continue
            thought = str(reply.get("thought", ""))[:100] if isinstance(reply, dict) else ""
            print(f"  step {self.step_no}: {thought}")

            sig = snap["url"] + "|" + json.dumps(actions, sort_keys=True)
            seen = self.recent_sigs.count(sig)
            self.recent_sigs.append(sig)
            del self.recent_sigs[:-10]
            if seen == 1:
                self.notes.append("You already tried exactly these actions on this page and ended up back here. "
                                  "Do something different, or use need_human.")
            if seen >= 2:
                return self.finish("needs_human", "The bot went in circles on this form. " + thought)

            out, again = self._plan(actions[:12], snap, lowered)
            if isinstance(out, dict):  # finished
                return out
            if again or not out:  # nothing the extension can do yet: ask again with the notes
                continue
            self.last_actions, self.last_url = out, snap["url"]
            return {"actions": out}
        return {"actions": [{"type": "wait", "seconds": 1}]}

    def _stuck(self, snap: dict) -> dict | None:
        """The form never opened, or one of its pages keeps coming back: what to do without asking the AI again."""
        if snap["in_dialog"]:
            self.in_form = True
        elif not self.in_form:
            button = next((el for el in snap["elements"] if re.search(r"^\W*easy apply", f"{el.get('text', '')} {el.get('label', '')}".strip(), re.I)
                           and el.get("tag") in ("button", "a")), None)
            if button is not None:
                self.step_no += 1
                if self.step_no > 2:
                    return self.finish("failed", FORM_CLOSED)
                print("  the Easy Apply form is not open yet: clicking its button again")
                self.last_actions, self.last_url = [{"type": "click", "i": button["i"]}], snap["url"]
                return {"actions": self.last_actions}
        fields = [str(el.get("group") or el.get("label") or "") for el in snap["elements"] if el.get("tag") in ("input", "select", "textarea")]
        page = "|".join(sorted(fields)) if fields else ""
        self.same_page = (page, self.same_page[1] + 1 if page and page == self.same_page[0] else 1)
        if self.same_page[1] > SAME_PAGE_LIMIT:
            wrong = next((el.get("label") for el in snap["elements"] if el.get("invalid") and el.get("label")), "") or "; ".join(snap["errors"][:2])
            return self.finish("needs_human", "The form does not accept the answers on one of its pages" + (f": {wrong[:150]}" if wrong else "") + ". Apply to it yourself.")
        return None

    def _date(self, el: dict, value: str, refused: bool) -> str:
        """A date the form refused is given in the next way of writing it, never the same again."""
        shapes = ("%m/%d/%Y", "%d/%m/%Y", "%Y-%m-%d", "%d-%m-%Y", "%d %b %Y")
        tried = self.dates_tried.setdefault(str(el.get("label") or el.get("i")), [])
        day = _as_date(value)
        if refused and value in tried and (day or any(_as_date(v) for v in tried)):
            # 05/06/2026 can be read two ways: a value tried as 2026-06-05 settles it
            exact = next((v for v in tried if re.fullmatch(r"\d{4}-\d\d-\d\d", v)), None)
            day = _as_date(exact) if exact else day or next(_as_date(v) for v in tried if _as_date(v))
            value = next((day.strftime(s) for s in shapes if day.strftime(s) not in tried), value)
        tried.append(value)
        return value

    def _plan(self, actions: list[dict], snap: dict, lowered: str):
        """Turns the model's actions into the ones the extension does. Returns (actions or a finished result,
        ask_again)."""
        by_index = {el["i"]: el for el in snap["elements"]}
        out = []
        for a in actions:
            t = a.get("type")
            if t == "done":
                if self.submit_clicked or any(w in lowered for w in CONFIRM_WORDS):
                    return self.finish("applied", a.get("summary", "")), False
                self.notes.append("done rejected: no submission confirmation is visible yet")
                break
            if t == "failed":
                return self.finish("failed", a.get("reason", "")), False
            if t == "need_human":
                return self.finish("needs_human", a.get("reason", "")), False
            if t == "ask_user":
                question = (a.get("question") or "").strip()
                if not question:
                    self.notes.append("ask_user needs the question text")
                    break
                if config.PHOTO_WORDS.search(question) and _is_file_field(by_index.get(a.get("i"), {})):
                    # a photo is never a typed answer: it comes from the profile
                    if config.profile_photo() is None:
                        return self.finish("needs_human", NO_PHOTO), False
                    self.notes.append(f"[{a.get('i')}] asks for a photo: upload it with "
                                      f'{{"type": "upload", "i": {a.get("i")}, "file": "photo"}}.')
                    return out, not out
                saved = answers.find(self.conn, question)  # also when worded differently
                if saved:
                    self.notes.append(f"saved answer for {question!r}: {saved['answer']!r}. Use it.")
                    return out, not out  # do the fills so far, then the answer is used next step
                options = [str(o) for o in (a.get("options") or [])][:30]
                db.open_question(self.conn, question, options, self.job_key, self.job.get("company", ""))
                from jobbot.integrations import telegram_questions
                sent = telegram_questions.send(question, options, self.job)  # when Telegram is connected
                print(f"  new question for you{' (also sent to Telegram)' if sent else ''}: {question}")
                return self.finish("needs_answer", f"question: {question}"), False
            if t not in CLIENT_ACTIONS:
                self.notes.append(f"{t} is not available in an Easy Apply form")
                break
            if t == "upload" and a.get("file") == "photo" and config.profile_photo() is None:
                return self.finish("needs_human", NO_PHOTO), False
            if t == "upload" and a.get("file") not in ("cover_letter", "photo"):
                a = {**a, "file": "resume"}
            if t in ("fill", "select"):
                value = str(a.get("value", ""))
                if "PASSWORD}}" in value:
                    self.notes.append("Easy Apply never needs a password; leave that field.")
                    continue
                a = {**a, "value": value.replace("{{EMAIL}}", self.email)}
                el = by_index.get(a.get("i"), {})
                if t == "fill" and _is_typeahead(el):
                    # Location / City boxes only take a city picked from LinkedIn's suggestions: typed text alone
                    # leaves the field invalid and Next does nothing (the bot then went in circles on page 1).
                    t = "select"
                    a = {**a, "type": "select"}
                if t == "fill":
                    a = {**a, "value": self._date(el, a["value"], bool(el.get("invalid") or snap["errors"]))}
                limit = str(el.get("maxlength", ""))
                if t == "fill" and limit.isdigit() and int(limit) > 0 and len(a["value"]) > int(limit):
                    a = {**a, "value": a["value"][:int(limit)].rstrip(" ,;-")}  # never more than the field takes
            if t == "click" and _is_box(by_index.get(a.get("i"), {})):
                # A click on a checkbox only flips it: as check / uncheck it no longer ends the step, so the
                # Submit click after it still happens (clicking "Follow company" and Submit went in circles).
                t = "uncheck" if by_index[a["i"]].get("checked") else "check"
                a = {**a, "type": t}
            if t == "click":
                el = by_index.get(a.get("i"), {})
                label = " ".join(str(el.get(k, "")) for k in ("text", "label", "value"))
                if SUBMIT_WORDS.search(label):
                    self.submit_clicked = True  # submits automatically; nothing waits for approval
            out.append(a)
            if t in PAGE_CHANGING:
                break
        return out, False

    # ---------- the end of one application ----------

    def finish(self, status: str, reason: str = "") -> dict:
        said = reason
        """Records the result on the job, writes the log of every step, and forgets this session."""
        if self.conn is None:
            self.conn = db.connect()
        job = db.get(self.conn, self.job_key)
        if job is not None:
            if status in ("needs_human", "failed") and db.easy_apply_limit(reason):
                status = "scored"  # LinkedIn's daily limit, not this job: back in line, the try not counted
                mark_linkedin_limit()
                reason = ""
            elif status == "failed" and reason == TAB_CLOSED and (job["error"] or "") != TAB_CLOSED:
                status = "scored"  # the tab was closed while it worked (by you, or Chrome): not the job's fault, once
            elif status in ("needs_human", "failed") and db.post_gone(reason):
                status = "closed"  # the post is closed or deleted: nothing to help with, off the lists
            elif status == "needs_human" and db.linkedin_hiccup(reason):
                status = "failed"  # LinkedIn's own passing error: tried again on a later run (up to the retries)
                reason = f"LinkedIn could not take the application just then; it is tried again on a later run. ({reason[:200]})"
            attempts = job["attempts"] + (0 if status in ("needs_answer", "scored", "manual") else 1)
            if status == "failed" and attempts >= int(self.settings.get("max_retries_per_job") or 2):
                status = "given_up"  # failed on every try: off the lists, never tried again
            fields = {"status": status, "error": reason[:500], "attempts": attempts}
            if status == "applied":
                fields["applied_by"] = "bot"
            if status == "failed" and db.not_eligible(reason):
                fields["status"] = status = "filtered"
            if status == "filtered":
                fields["reason"] = reason[:300]  # shown on the Jobs page under Not a match
            if not (status == "scored" and not reason):  # put back by LinkedIn's daily limit: your pick stays
                fields["priority"] = None  # an "Apply now" is done either way
            db.update(self.conn, self.job_key, **fields)
        if status == "scored" and not reason and db.easy_apply_limit(said):
            print("  => LinkedIn's daily Easy Apply limit is reached: this job stays in line, and applying starts "
                  "again tomorrow.")
        else:
            print(f"  => {status}: {reason}")
        log = {"job": {k: self.job.get(k) for k in ("job_id", "title", "company", "url")}, "via": "chrome extension",
               "result": {"status": status, "reason": reason}, "history": self.history}
        logs = config.DATA_DIR / "logs"
        logs.mkdir(parents=True, exist_ok=True)
        (logs / f"{self.job_key}_{time.strftime('%Y%m%d_%H%M%S')}.json").write_text(
            json.dumps(log, indent=2, ensure_ascii=False), encoding="utf-8")
        self.conn.close()
        self.conn = None
        with _lock:
            for sid, s in list(_sessions.items()):
                if s is self:
                    del _sessions[sid]
        return {"status": status, "reason": reason}


def _as_date(value: str) -> datetime | None:
    for shape in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y", "%d %b %Y", "%d %B %Y"):
        try:
            return datetime.strptime(value.strip(), shape)
        except ValueError:
            continue
    return None


def _is_file_field(el: dict) -> bool:
    """A file field, or the Upload button in front of one (not a Yes/No question that mentions a photo)."""
    return (el.get("type") == "file" or "image" in str(el.get("accept", ""))
            or "upload" in f"{el.get('label', '')} {el.get('text', '')}".lower())


def _is_typeahead(el: dict) -> bool:
    """A text box that only accepts a choice from its own suggestion list (LinkedIn's Location / City box)."""
    return el.get("tag") == "input" and (el.get("role") == "combobox" or "expanded" in el)


def _is_box(el: dict) -> bool:
    """A checkbox, radio button or switch in the snapshot."""
    return el.get("type") in ("checkbox", "radio") or el.get("role") in ("checkbox", "radio", "switch")


def _clean_snapshot(snap: dict) -> dict:
    """The snapshot comes from the extension: keep only the expected fields, with sane sizes."""
    elements = []
    for el in (snap.get("elements") or [])[:200]:
        if isinstance(el, dict) and isinstance(el.get("i"), int):
            elements.append({k: v for k, v in el.items() if isinstance(v, (str, int, bool, list))})
    return {"url": str(snap.get("url", ""))[:500], "title": str(snap.get("title", ""))[:200],
            "in_dialog": bool(snap.get("in_dialog")), "elements": elements,
            "errors": [str(e)[:250] for e in (snap.get("errors") or [])][:10], "text": str(snap.get("text", ""))[:4000]}


# ---------- sessions ----------

def start(user_id: int, job: dict, settings: dict, resume_info: dict, profile: dict) -> str:
    agent = RemoteAgent(user_id, job, settings, resume_info, profile)
    sid = secrets.token_urlsafe(16)
    with _lock:
        _expire()
        _sessions[sid] = agent
    return sid


def get(sid: str, user_id: int) -> RemoteAgent | None:
    with _lock:
        _expire()
        agent = _sessions.get(sid)
    return agent if agent is not None and agent.user_id == user_id else None


def busy_jobs(user_id: int) -> set[str]:
    with _lock:
        return {a.job_key for a in _sessions.values() if a.user_id == user_id}


def _expire():
    cutoff = time.time() - SESSION_MINUTES * 60
    for sid, a in list(_sessions.items()):
        if a.touched < cutoff:  # Chrome closed mid-form: the job stays queued
            del _sessions[sid]
