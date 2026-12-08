"""AI help for one job, written from the job description, the resume picked for it and your profile:
ready-to-paste answers (company-site jobs), how well your resume fits, and interview preparation."""
import json

from jobbot.ai import llm, resume_parser
from jobbot.core import config, db

PREPARE_PROMPT = """You help a candidate apply to one job on the company's own website.
Write, using ONLY facts from the resume and profile (never invent anything):
- why_company: 3-5 sentences answering "Why do you want to join us / this role?", specific to this company
  and job description.
- cover_note: a short cover letter (120-180 words), first person, specific to this job.
- key_points: 3-5 resume facts that best match this job's requirements.
- watch_out: requirements in the posting the candidate may not meet (empty list if none).
SAVED ANSWERS are the candidate's own answers to application questions: use them where they apply.
Return JSON: {"why_company": "...", "cover_note": "...", "key_points": ["..."], "watch_out": ["..."]}"""

FIT_PROMPT = """Compare one job posting with the candidate's resume, for any field of work.
- summary: one sentence on how well the resume fits this job and the main reason.
- matched: 3-6 of the posting's requirements the resume clearly shows, each with the resume evidence in a few words.
- missing: requirements the posting asks for that the resume does not show (skills, tools, degree, years, certificates,
  languages). Most important first. Empty list if none.
- keywords: up to 8 exact terms from the posting that an applicant tracking system would look for and that are missing
  from the resume text. Only terms the candidate could truthfully add, given the rest of the resume and profile.
- resume_tips: 2-4 concrete edits to this resume for this job (which line to strengthen, what to move up, what to
  rephrase in the posting's words). Never suggest claiming experience the candidate does not have.
Return JSON: {"summary": "...", "matched": ["..."], "missing": ["..."], "keywords": ["..."], "resume_tips": ["..."]}"""

INTERVIEW_PROMPT = """Prepare a candidate for an interview for one job, in any field of work.
Use the job posting and the candidate's resume and profile. Never invent facts about the candidate.
- company_brief: 2-4 sentences on what the company and this team do, from the posting. Add widely known facts about
  the company only if you are sure of them.
- focus: 3-5 things the interviewers will most likely test, from the posting's requirements.
- questions: 8-10 likely interview questions, a mix of role-specific and behavioural. For each: "question", and
  "answer_hint": how this candidate should answer, naming the resume experience or project to use (1-2 sentences).
- ask_them: 3-4 thoughtful questions the candidate can ask the interviewer about this role.
- brush_up: 3-6 topics to revise before the interview, most important first.
Return JSON: {"company_brief": "...", "focus": ["..."], "questions": [{"question": "...", "answer_hint": "..."}],
"ask_them": ["..."], "brush_up": ["..."]}"""


# The shape of each kind of help: text fields and list fields (interview questions are {question, answer_hint}).
SHAPES = {"prepare": (("why_company", "cover_note"), ("key_points", "watch_out")),
          "fit": (("summary",), ("matched", "missing", "keywords", "resume_tips")),
          "interview": (("company_brief",), ("focus", "ask_them", "brush_up"))}


def clean(what: str, reply) -> dict:
    """The AI's reply in the expected shape: text as text, lists as lists of text; anything else is dropped."""
    reply = reply if isinstance(reply, dict) else {}
    text = lambda v: v.strip() if isinstance(v, str) else ""
    items = lambda v: [text(x) for x in (v if isinstance(v, list) else [v]) if text(x)]
    texts, lists = SHAPES[what]
    out = {k: text(reply.get(k)) for k in texts} | {k: items(reply.get(k)) for k in lists}
    if what == "interview":
        out["questions"] = [{"question": text(q.get("question")), "answer_hint": text(q.get("answer_hint"))}
                            for q in reply.get("questions") or [] if isinstance(q, dict) and text(q.get("question"))]
    return out


def _context(job: dict, saved: bool = False) -> str:
    index = resume_parser.load_index()
    resume = index.get(job.get("resume") or "", {})
    profile = {k: v for k, v in config.load_profile().items() if not k.startswith("_")}
    text = (f"JOB: {job.get('title')} at {job.get('company')} ({job.get('location') or ''})\n"
            f"{(job.get('description') or '')[:5000]}\n\n"
            f"RESUME ({job.get('resume')}):\n{resume.get('text', '')[:5000]}\n\n"
            f"PROFILE:\n{json.dumps(profile, ensure_ascii=False)[:3000]}")
    if saved:
        conn = db.connect()
        try:
            answers = "\n".join(f"- {r['question']}: {r['answer']}" for r in list(db.all_answers(conn))[:40])
        finally:
            conn.close()
        text += f"\n\nSAVED ANSWERS:\n{answers or 'none'}"
    return text


def prepare(job: dict) -> dict:
    return llm.ask_json(PREPARE_PROMPT, _context(job, saved=True), purpose="agent")


def fit(job: dict) -> dict:
    return llm.ask_json(FIT_PROMPT, _context(job), purpose="agent")


def interview(job: dict) -> dict:
    return llm.ask_json(INTERVIEW_PROMPT, _context(job), purpose="agent")
