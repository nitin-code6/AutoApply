"""Filters jobs cheaply in Python, then scores the survivors with the LLM in batches."""
import re

from jobbot.ai import llm
from jobbot.core import runtime

BATCH_SIZE = 5

SCORE_PROMPT = """You screen job postings for one candidate who has several resumes.
For each job, decide how well the candidate fits and which resume to send.

Rules:
- required_years: the minimum years of professional experience the posting demands. Read the WHOLE
  posting, including lines like "Total Work Experience: 6+ years" or "4 years minimum". If several
  numbers are given for overall experience, use the overall minimum. 0 only for internships,
  new-grad/fresher/entry-level roles, or when nothing is said. Titles with Senior, Lead, Staff,
  Principal, Architect, Head, Director or level II/III imply at least 3 even if no number is written.
  "Manager" depends on the field: Relationship Manager, Assistant Manager, Sales Manager or Management
  Trainee are often entry-level in banking, sales, retail and operations, so judge by the description.
- match_score: 0-100. 80+ strong fit, 60-79 reasonable, below 60 poor. If required_years is more than
  the candidate's experience, match_score MUST be below 50. Also penalise heavily when the job needs
  skills, degrees, clearances, citizenship or seniority the candidate clearly lacks.
- Any field counts the same (engineering of every branch, finance, sales, design, healthcare, operations,
  teaching, ...): judge the fit on the job's own requirements, not on whether it is a tech job.
- Degree branch: if the posting accepts only specific branches or degrees (e.g. "Computer Science only",
  "Mechanical/Production only", "B.Com or CA only", "B.Pharm required") and the candidate's field of study is
  different, match_score MUST be below 50.
- Language: if the posting is written in a language other than English, or requires fluency in a language
  (German, Japanese, French, ...) that the resumes do not show, match_score MUST be below 50.
- best_resume: exactly one of the resume file names given: the one whose skills, projects and experience match
  this posting's actual requirements best. When two resumes target similar titles, decide on the requirements
  in the description (tools, domain, degree), not on the job title alone.
- reason: one short sentence.

Return JSON: {"results": [{"job_id": "...", "required_years": n, "match_score": n,
"best_resume": "file.docx", "reason": "..."}]}"""

_YEARS = re.compile(  # "3+ years of relevant experience"
    r"(\d{1,2})\s*(?:\+|plus)?\s*(?:-|–|to)?\s*(?:\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b[^.\n]{0,40}?"
    r"(?:experience|exp\b|work|industry|professional|relevant|hands-on)",
    re.I,
)
_YEARS_AFTER = re.compile(  # "Total Work Experience: 6+ years", "Experience - 3 to 5 yrs"
    r"experience\s*(?:required)?\s*[:\-–]\s*(?:minimum\s*|at least\s*)?(\d{1,2})\s*(?:\+|plus)?\s*"
    r"(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*(?:years?|yrs?)\b",
    re.I,
)


def min_years_mentioned(description: str) -> int | None:
    """Smallest 'N years of experience' in the text, or None."""
    text = description or ""
    found = [int(m.group(1)) for rx in (_YEARS, _YEARS_AFTER) for m in rx.finditer(text)]
    found = [n for n in found if n < 25]
    return min(found) if found else None


def load_blocklist(path) -> list[str]:
    if not path.exists():
        return []
    return [l.strip().lower() for l in path.read_text(encoding="utf-8").splitlines()
            if l.strip() and not l.startswith("#")]


# Words that mark a senior title. They screen out titles only when a role looks for under 3 years of experience,
# so an experienced search keeps its senior jobs (the AI score and the years check still judge every job).
SENIORITY_WORDS = {"senior", "sr", "sr.", "lead", "principal", "principle", "staff", "director", "head", "head of",
                   "architect", "vp", "mid-level", "mid level", "experienced", "ii", "iii", "iv", "manager"}
# Skipped on their own for every search under 3 years, so nobody has to list them. "Manager" and a bare "head" are
# left out: Relationship Manager Trainee or Head Chef Trainee can be entry-level.
AUTO_SENIOR_WORDS = ("senior", "sr", "sr.", "lead", "principal", "principle", "staff", "director", "head of", "architect", "vp",
                     "mid-level", "mid level", "experienced", "ii", "iii", "iv")


def prefilter(title: str, company: str, role, blocklist: list[str]) -> str | None:
    """Returns a reason to drop the job without spending an LLM call, or None to keep it."""
    t = (title or "").lower()
    c = (company or "").lower()
    experienced = role.max_years >= 3
    words = list(role.exclude_title_words) + ([] if experienced else [w for w in AUTO_SENIOR_WORDS if w not in role.exclude_title_words])
    for word in words:
        if experienced and word in SENIORITY_WORDS:
            continue
        if re.search(rf"(?<![a-z]){re.escape(word)}(?![a-z])", t):
            return f"title contains '{word}'"
    for blocked in blocklist:
        if blocked and blocked in c:
            return f"company blocklisted ({blocked})"
    return None


_YEARS_TITLE = re.compile(r"(\d{1,2})\s*(?:\+|plus|-|–|to)?\s*(?:\d{1,2})?\s*\+?\s*(?:years?|yrs?)\b", re.I)


def years_filter(description: str, role, title: str = "") -> str | None:
    found = [int(m.group(1)) for m in _YEARS_TITLE.finditer(title or "") if int(m.group(1)) < 25]
    in_text = min_years_mentioned(description)
    if in_text is not None:
        found.append(in_text)
    n = min(found) if found else None
    if n is not None and n > role.max_years:
        return f"asks for {n}+ years"
    return None


def score_jobs(jobs: list[dict], resume_index: dict, allowed_resumes: list[str], candidate_note: str = "") -> dict:
    """jobs: [{job_id, title, company, location, description}]. Returns {job_id: result}."""
    resumes = []
    for name in allowed_resumes:
        info = resume_index.get(name, {})
        resumes.append(f"- {name}: targets {info.get('role')}. {info.get('summary')} "
                       f"Skills: {', '.join(info.get('skills', [])[:25])}")
    resume_block = "\n".join(resumes)
    out = {}
    for i in range(0, len(jobs), BATCH_SIZE):
        runtime.check_stop()
        batch = jobs[i:i + BATCH_SIZE]
        postings = "\n\n".join(
            f"### job_id: {j['job_id']}\nTitle: {j['title']}\nCompany: {j['company']}\n"
            f"Location: {j['location']}\n{(j['description'] or '')[:4500]}"
            for j in batch
        )
        about = f"Candidate: {candidate_note}\n\n" if candidate_note else ""  # experience, so seniority can be judged
        user = f"{about}Candidate resumes:\n{resume_block}\n\nJob postings:\n{postings}"
        try:
            reply = llm.ask_json(SCORE_PROMPT, user, purpose="scoring")
        except llm.QuotaExhausted as e:
            left = len(jobs) - i
            print(f"[scorer] stopping: {e}." + (f" The other {left} jobs are scored on the next run." if isinstance(e, llm.Busy) else ""))
            break
        except llm.KeyInvalid as e:  # every other batch would be refused the same way
            print(f"[scorer] stopping: {e} The {len(jobs) - i} jobs found are scored once the key works.")
            break
        except llm.LLMError as e:
            print(f"[scorer] batch failed: {e}")
            continue
        own = {str(j["job_id"]): j.get("resume") for j in batch}
        for r in reply.get("results", []) if isinstance(reply, dict) else reply:
            jid = str(r.get("job_id", ""))
            if r.get("best_resume") not in allowed_resumes:  # a name the AI made up: the resume that found the job
                r["best_resume"] = own.get(jid) if own.get(jid) in allowed_resumes else allowed_resumes[0]
            out[jid] = r
    return out
