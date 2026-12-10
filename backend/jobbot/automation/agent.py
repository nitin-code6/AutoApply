"""What the Easy Apply agent tells the AI: the form-filling rules, the candidate's facts, and each page.

The agent itself is RemoteAgent (remote_agent.py): the Chrome extension shows it each page of a LinkedIn Easy Apply
form and does the actions it decides. This file holds the parts of its prompt that do not change per step.
"""
import json
import os
import re
from datetime import datetime

from jobbot.core import config, db
from jobbot.automation import snapshot

SUBMIT_WORDS = re.compile(r"\b(submit|send application|finish application|complete application|confirm and submit)\b", re.I)
CONFIRM_WORDS = ("thank you for applying", "thanks for applying", "application has been submitted",
                 "application submitted", "application was sent", "your application has been received",
                 "we have received your application", "we've received your application", "successfully submitted",
                 "application received", "thank you for your application", "thanks for your application",
                 "you have successfully applied")

FILLING_RULES = """Filling rules:
- Use ONLY facts from the candidate profile, resume, and SAVED ANSWERS. Never invent experience, skills,
  numbers, employers, degrees, visa status or salary.
- SAVED ANSWERS listed for fields on this page are the candidate's own answers: use them as given.
- If a REQUIRED question needs a fact you do not have (and it is not a motivation question), use ask_user
  with the exact question text and the visible options. Ask one question per turn, as the only action
  after the fills you can already do.
- Motivation questions ("Why do you want to join us?", "Why this role?", "What interests you about X?"):
  never ask_user; write 3-5 sentences tailored to THIS company and job description, using only resume facts.
- Self-ratings and opinions ("Rate your DSA skills 1-10", "How proficient are you in X?", "Your
  strongest skill?") are the candidate's own judgement: NEVER guess them. Use a SAVED ANSWER if one
  exists, otherwise ask_user.
- Pay and notice questions: take the number from PAY AND JOINING FACTS below, already converted to every
  unit. Match the unit the form asks for (LPA, per year, per month, days, weeks, months). Number-only
  fields get digits only (no commas, currency or words) unless the placeholder shows a format. If one
  number is needed for a range, use single_number. Text fields may say "Negotiable" when
  salary_negotiable is true and the field accepts text. If no pay figure is set, use a SAVED ANSWER or
  ask_user. If expected_ctc.undisclosed is true, never state an expected salary: text fields get "Negotiable",
  choices get the Negotiable / Not disclosed / As per company norms option, number-only fields get 0.
- Fields marked numeric take a plain number only (a whole number unless the hint allows decimals): days for
  notice or start (0 when immediate), hours as a number, pay as a number in the unit asked. A field's hint is its
  own error or limits, as are min, max, minlength, maxlength and pattern; a counter like "10/20" is characters used
  out of the most allowed. Dates follow the placeholder's format. When a field is invalid, read its hint and change
  the kind of value (a number instead of words, another date format), never retype a value it already rejected.
- "In how many days can you join?": days_until_earliest_start_date, or notice_period.days if that is
  larger. Do not round to a typical value.
- "Can you join immediately?" / "Are you an immediate joiner?" (Yes/No or a choice): always Yes / Immediately.
- Fill required fields first; leave optional fields you have no data for empty.
- Years of experience questions: overall -> profile.total_years_experience. For a specific skill use a
  SAVED ANSWER for that skill if one exists, else profile.total_years_experience. Do not round up.
- Yes/No screening questions: answer truthfully from the profile (authorization, sponsorship, relocation,
  notice period, willing to take assessments). Questions about skills the resume shows -> Yes.
- Demographic / EEO / diversity questions: use profile.eeo or a SAVED ANSWER if one exists; otherwise
  choose "Prefer not to say"/"Decline" when that option is offered, and ask_user only when it is not.
- Job-specific questions that are not in the profile (certifications, licences, software or tool proficiency,
  typing speed, platform ratings, test scores, and so on): use a SAVED ANSWER if one exists, otherwise ask_user.
  Never guess them.
- "How did you hear about us": use profile.misc.how_did_you_hear.
- Free-text "Why do you want to work here"/cover letter: 3-5 sentences in first person built only from the
  resume summary and highlights plus the company and job title. No clichés, no made-up facts.
- Phone fields: if there is a separate country-code control use the country code there and the number
  without it in the phone field.
- Dates: follow the field's format (placeholder) exactly.
- Dropdowns that search as you type (location, school, etc.): use select with the value; if the list shows
  options next turn, pick the best matching one.
- If the page has validation errors, fix them before clicking Next/Submit again.
- Uncheck "follow company" / marketing newsletter boxes if they are pre-ticked; you may leave others.
- LinkedIn Easy Apply resume step: if a saved resume with exactly the file name of the RESUME BEING
  SUBMITTED is listed, select it (click it) instead of uploading again; upload only if it is not listed.
- A field asking for a photo, picture or headshot: upload the candidate's profile photo with
  {"type": "upload", "i": n, "file": "photo"}. Never ask_user for a photo.
- If the job says it is closed / no longer accepting applications, return failed.
- Return done ONLY after you see a confirmation message such as "Thank you for applying".
"""


class Agent:
    """The prompt-writing half of the form-filling agent. RemoteAgent provides what these methods read:
    profile, resume_info, resume_path, job, settings, history, memo and an open database connection (conn)."""

    def _facts(self) -> str:
        """The candidate's facts, added after the rules in the system prompt: profile, pay figures, the resume."""
        profile = {k: v for k, v in self.profile.items() if not k.startswith("_")}
        resume = {k: self.resume_info.get(k) for k in ("role", "summary", "skills", "highlights")}
        return (f"\n\nCANDIDATE PROFILE:\n{json.dumps(profile, ensure_ascii=False)}"
                f"\n\nPAY AND JOINING FACTS:\n{json.dumps(config.pay_facts(self.profile), ensure_ascii=False)}"
                f"\n\nRESUME BEING SUBMITTED ({os.path.basename(self.resume_path)}):\n{json.dumps(resume, ensure_ascii=False)}"
                f"\n\nRESUME TEXT:\n{self.resume_info.get('text', '')[:4000]}")

    def _user(self, snap: dict, step: int, notes: list[str]) -> str:
        """The message for one step: the job, saved answers for this page, the agent's memo, what its last actions
        did, notes from the code, and the page itself."""
        recent = self.history[-10:]
        hist = "\n".join(f"step {h['step']}: {json.dumps(h['actions'], ensure_ascii=False)[:400]} -> {h['result'][:300]}"
                         for h in recent) or "none yet"
        note_text = "\n".join(f"- {n}" for n in notes) or "none"
        description = (self.job.get("description") or "")[:1500] or "(not available)"
        return (f"TODAY: {datetime.now():%Y-%m-%d (%A)}\n"
                f"JOB: {self.job.get('title')} at {self.job.get('company')} ({self.job.get('location', '')})\n"
                f"Job description (trimmed): {description}\n\n"
                f"Step {step + 1} of {self.settings['agent_max_steps']}.\n\n"
                f"SAVED ANSWERS for fields on this page:\n{self._saved_answers(snap)}\n\n"
                f"YOUR MEMO (from your previous steps):\n{self.memo or 'empty'}\n\n"
                f"Recent actions:\n{hist}\n\nNotes from the system:\n{note_text}\n\n"
                f"PAGE NOW:\n{snapshot.describe(snap)}")

    def _saved_answers(self, snap: dict) -> str:
        """Saved answers for the questions on this page, as "[element number] question -> answer" lines."""
        lines, seen = [], set()
        for el in snap["elements"]:
            question = el.get("group") or el.get("label")
            is_field = el["tag"] in ("input", "select", "textarea") or el.get("role") in ("combobox", "textbox", "radio")
            if not question or not is_field or question in seen or el.get("type") in ("file", "password"):
                continue
            seen.add(question)
            row = db.find_answer(self.conn, question)
            if row:
                db.mark_answer_used(self.conn, row["id"])
                lines.append(f"[{el['i']}] {question!r} -> {row['answer']!r}")
        return "\n".join(lines) or "none"
