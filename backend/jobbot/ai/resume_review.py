"""Resume check: a score, strengths, the top fixes, stronger rewrites of weak lines, and the skills the user's own
best-matching jobs ask for that the resume doesn't show.

The AI judges the writing; everything that can be counted is counted here, so the numbers are real: how many matching
jobs mention a skill, whether contact details are there, how long the resume is. Rewrites are kept only when the
original line really is in the resume, and nothing is ever written into the resume file itself.
Reviews are saved in resumes/reviews.json and reused until the resume file changes.
"""
import json
import re
import time

from jobbot.ai import llm, resume_parser
from jobbot.core import config, db

REVIEW_PROMPT = """You are a senior recruiter reviewing one resume for the jobs this person is applying to (any field:
engineering, finance, sales, design, tech...). Be specific, kind and practical. Use only facts in the resume: never invent
experience, numbers, employers or skills. Where a number would help but is not in the resume, write [number] for the person to fill in.

Return JSON only:
{
  "verdict": "one short sentence: how this resume reads to a recruiter for these jobs",
  "scores": {"content": 0-100, "keywords": 0-100, "format": 0-100},
  "strengths": ["2-3 short things that already work, each under 15 words"],
  "fixes": [{"title": "the fix, under 10 words", "why": "why it matters, one sentence", "example": "a concrete example for THIS resume, or \\"\\""}],
  "rewrites": [{"before": "a weak line copied EXACTLY from the resume", "after": "the same fact, stronger: action verb, scope, result"}],
  "missing_skills": ["skills or tools the jobs below ask for that the resume does not mention, short names like Power BI or AutoCAD"]
}
Give at most 5 fixes, most important first, and 3-4 rewrites of the weakest lines.
content = clear, specific achievements with results; keywords = matches what the jobs ask for; format = easy to scan, right length, contact details."""

MAX_JOBS = 30


def reviews_path():
    return config.RESUME_DIR / "reviews.json"


def load_reviews() -> dict:
    try:
        return json.loads(reviews_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def saved(name: str) -> dict | None:
    """The saved review of this resume, if the file hasn't changed since."""
    file = config.RESUME_DIR / name
    review = load_reviews().get(name)
    if review and file.exists() and review.get("mtime") == file.stat().st_mtime:
        return review
    return None


def _norm(text: str) -> str:
    return re.sub(r"[^a-z0-9%+#.]+", " ", text.lower()).strip()


def mentions(text: str, skill: str) -> bool:
    """Whether a skill name appears in a text as a whole word or phrase (case and punctuation ignored)."""
    s = _norm(skill)
    return bool(s) and re.search(rf"(?<![a-z0-9]){re.escape(s)}(?![a-z0-9])", _norm(text)) is not None


def matching_jobs(name: str) -> list[dict]:
    """The scored jobs this resume was picked for, best first."""
    conn = db.connect()
    try:
        rows = conn.execute("SELECT title, company, description, score FROM jobs WHERE resume = ? AND score IS NOT NULL "
                            "AND description <> '' ORDER BY score DESC LIMIT ?", (name, MAX_JOBS)).fetchall()
    finally:
        conn.close()
    return [dict(r) for r in rows]


def target_titles(name: str) -> list[str]:
    try:
        roles = json.loads((config.CONFIG_DIR / "roles.json").read_text(encoding="utf-8")).get("roles", [])
    except (OSError, ValueError):
        return []
    return next((r.get("titles") or [] for r in roles if r.get("resume") == name), [])


def checks(text: str, file) -> list[dict]:
    """Facts anyone can verify: contact details, length, results with numbers."""
    words = len(text.split())
    lines = [l.strip() for l in text.splitlines() if len(l.split()) >= 5]
    with_numbers = sum(1 for l in lines if re.search(r"\d", l))
    out = [
        {"ok": bool(re.search(r"[\w.+-]+@[\w-]+\.[\w.]+", text)), "text": "Email address"},
        {"ok": bool(re.search(r"(?:\+?\d[\d\s-]{8,}\d)", text)), "text": "Phone number"},
        {"ok": "linkedin.com/" in text.lower(), "text": "LinkedIn profile link"},
        {"ok": 250 <= words <= 900, "text": f"Length: {words} words" + ("" if 250 <= words <= 900 else
                                                                      " (aim for 250 to 900, about 1 to 2 pages)")},
        {"ok": bool(lines) and with_numbers / len(lines) >= 0.25,
         "text": f"Results with numbers: {with_numbers} of {len(lines)} lines" + ("" if lines and with_numbers / len(lines) >= 0.25
                                                                                else " (add %, ₹, counts or time saved)")},
    ]
    if file.suffix.lower() == ".pdf":
        out.append({"ok": words >= 100, "text": "Text can be read by application systems" if words >= 100
                    else "Little text could be read: the PDF may be an image. Use a Word file or a text PDF."})
    return out


def _find_line(text: str, line: str) -> str | None:
    """The resume's own wording of a line the AI quoted, or None when the AI made it up."""
    target = _norm(line)
    if len(target) < 12:
        return None
    for original in text.splitlines():
        if re.search(r"@|https?://|linkedin\.com|\+?\d[\d\s-]{8,}\d", original):
            continue  # contact details are not lines to rewrite
        if target in _norm(original) or (len(_norm(original)) >= 12 and _norm(original) in target):
            return original.strip(" •-–\t")
    return None


def review(name: str) -> dict:
    """Reviews one resume with the AI and saves the result."""
    file = config.RESUME_DIR / name
    if not file.exists():
        raise FileNotFoundError(name)
    text = resume_parser.resume_text(file)
    if len(text.split()) < 40:
        raise ValueError("Too little text could be read from this resume. Upload a Word file or a text-based PDF.")
    titles = target_titles(name)
    jobs = matching_jobs(name)
    digest = "\n\n".join(f"- {j['title']} at {j['company']}: {(j['description'] or '')[:700]}" for j in jobs[:12])
    user = (f"Target job titles: {', '.join(titles) or 'not set'}\n\n"
            f"JOBS THIS RESUME IS APPLYING TO ({len(jobs)} found, the best {min(len(jobs), 12)} shown):\n{digest or 'none yet'}\n\n"
            f"RESUME:\n{text[:9000]}")
    raw = llm.ask_json(REVIEW_PROMPT, user, purpose="agent")

    rewrites = []
    for r in raw.get("rewrites") or []:
        before = _find_line(text, str(r.get("before", "")))
        after = str(r.get("after", "")).strip()
        if before and after and _norm(after) != _norm(before):
            rewrites.append({"before": before, "after": after})
    skills = []
    for s in raw.get("missing_skills") or []:
        s = str(s).strip()
        if not s or mentions(text, s) or any(x["skill"].lower() == s.lower() for x in skills):
            continue
        count = sum(1 for j in jobs if mentions(j["description"] or "", s))
        if count or not jobs:
            skills.append({"skill": s, "jobs": count})
    skills.sort(key=lambda x: -x["jobs"])

    facts = checks(text, file)
    scores = {k: max(0, min(100, int(raw.get("scores", {}).get(k) or 0))) for k in ("content", "keywords", "format")}
    # Format is mostly checkable: blend the AI's view with the facts above.
    scores["format"] = round(scores["format"] * 0.5 + 100 * sum(c["ok"] for c in facts) / len(facts) * 0.5)
    overall = round(scores["content"] * 0.45 + scores["keywords"] * 0.35 + scores["format"] * 0.2)
    result = {
        "file": name, "mtime": file.stat().st_mtime, "reviewed_at": time.strftime("%Y-%m-%d %H:%M"),
        "score": overall, "scores": scores, "verdict": str(raw.get("verdict", "")).strip(),
        "strengths": [str(s).strip() for s in raw.get("strengths") or [] if str(s).strip()][:3],
        "fixes": [{"title": str(f.get("title", "")).strip(), "why": str(f.get("why", "")).strip(),
                   "example": str(f.get("example", "")).strip()} for f in raw.get("fixes") or []
                  if isinstance(f, dict) and str(f.get("title", "")).strip()][:5],
        "rewrites": rewrites[:4], "missing_skills": skills[:10], "checks": facts,
        "jobs_compared": len(jobs), "titles": titles,
    }
    reviews = load_reviews()
    reviews[name] = result
    reviews_path().write_text(json.dumps(reviews, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Resume check for {name}: {overall}/100 (compared with {len(jobs)} matching jobs)")
    return result


def forget(name: str):
    reviews = load_reviews()
    if reviews.pop(name, None) is not None:
        reviews_path().write_text(json.dumps(reviews, indent=2, ensure_ascii=False), encoding="utf-8")
