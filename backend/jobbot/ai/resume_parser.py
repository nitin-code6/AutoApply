"""Builds resumes/index.json: a short summary of each resume for scoring and form filling.

Resumes are Word files (.docx); their text is read straight from the document XML. PDFs also work.
New resumes with no entry in roles.json get suggested titles, added to roles.json
as a disabled role, and you are alerted to review and enable them. Contact details, education and experience
found in a resume fill the profile fields that are still empty (never overwriting what you typed).
"""
import html
import json
import re
import zipfile

from jobbot.core import config
from jobbot.ai import llm
from jobbot.integrations import notify

def index_path():
    return config.RESUME_DIR / "index.json"

PARSE_PROMPT = """You read resumes. Return JSON only:
{
  "role": "the role this resume targets, in its own field, e.g. Mechanical Design Engineer, Financial Analyst or Data Scientist",
  "summary": "3-sentence pitch in first person, using only facts in the resume",
  "skills": ["..."],
  "keywords": ["job-search keywords this resume fits"],
  "suggested_titles": ["5-7 LinkedIn job titles to search for, in the resume's own field (any field, not only tech)"],
  "years_experience": number of years of full-time work (internships count as 0 unless longer than 12 months),
  "highlights": ["the 5 strongest, most concrete achievements, copied faithfully"],
  "profile": {
    "first_name": "", "middle_name": "", "last_name": "",
    "phone_country_code": "e.g. +91, only if shown", "phone": "number without the country code",
    "email": "", "linkedin": "full URL", "github": "full URL", "portfolio": "full URL",
    "city": "", "state": "", "country": "",
    "education": [{"school": "", "degree": "", "field": "", "start": "YYYY", "end": "YYYY", "grade": ""}],
    "experience": [{"company": "", "title": "", "start": "YYYY-MM", "end": "YYYY-MM or present", "location": ""}]
  }
}
For "profile" copy only what the resume states; use "" for anything it does not show. Never guess."""

PROFILE_FIELDS = {  # resume key -> (profile section, profile key)
    "first_name": ("personal", "first_name"), "middle_name": ("personal", "middle_name"),
    "last_name": ("personal", "last_name"), "phone_country_code": ("personal", "phone_country_code"),
    "phone": ("personal", "phone"), "email": ("personal", "personal_email"),
    "linkedin": ("personal", "linkedin"), "github": ("personal", "github"), "portfolio": ("personal", "portfolio"),
    "city": ("address", "city"), "state": ("address", "state"), "country": ("address", "country"),
}


def _blank(value) -> bool:
    return value is None or (isinstance(value, str) and (not value.strip() or "TODO" in value))


def _usable(value) -> bool:
    return isinstance(value, str) and value.strip() and not value.strip().lower().startswith(("e.g.", "full url", "yyyy"))


def merge_into_profile(profile: dict, found: dict) -> list[str]:
    """Copies details from a resume into the profile fields that are still empty. Returns what was filled."""
    filled = []
    for src, (section, key) in PROFILE_FIELDS.items():
        value = found.get(src)
        part = profile.setdefault(section, {})
        if _usable(value) and _blank(part.get(key)):
            part[key] = value.strip()
            filled.append(f"{section}.{key}")
    for key in ("education", "experience"):
        entries = [e for e in found.get(key) or [] if isinstance(e, dict) and any(_usable(v) for v in e.values())]
        current = profile.get(key) or []
        if entries and all(all(_blank(v) for k, v in e.items() if not isinstance(v, bool)) for e in current):
            template = current[0] if current else {}
            profile[key] = [{**{k: (False if isinstance(v, bool) else "") for k, v in template.items()},
                             **{k: v.strip() for k, v in e.items() if _usable(v)}} for e in entries]
            filled.append(key)
    return filled


def fill_profile_from(name: str, parsed: dict):
    """Fills empty profile fields from one parsed resume and says what changed."""
    found = parsed.get("profile")
    if not isinstance(found, dict):
        return
    try:
        profile = config.load_profile()
    except config.ConfigError:
        return
    filled = merge_into_profile(profile, found)
    if filled:
        config.tidy_profile(profile)
        config.save_json("profile.json", profile)
        print(f"Filled {len(filled)} empty profile field(s) from {name}: {', '.join(filled)}")


def resume_text(path) -> str:
    """Plain text of a .docx (read from the Word XML) or .pdf resume."""
    path = config.Path(path)
    if path.suffix.lower() == ".docx":
        xml = zipfile.ZipFile(path).read("word/document.xml").decode("utf-8", "replace")
        xml = xml.replace("</w:p>", "\n").replace("<w:tab/>", "\t")
        text = html.unescape(re.sub(r"<[^>]+>", "", xml))
        return "\n".join(line for line in text.splitlines() if line.strip())
    from pypdf import PdfReader
    return "\n".join(page.extract_text() or "" for page in PdfReader(str(path)).pages)


def load_index() -> dict:
    if index_path().exists():
        return json.loads(index_path().read_text(encoding="utf-8"))
    return {}


def build_index(force: bool = False) -> dict:
    index = load_index()
    changed = False
    for file in config.resume_files():
        mtime = file.stat().st_mtime
        entry = index.get(file.name)
        if entry and entry.get("mtime") == mtime and not force:
            continue
        print(f"Reading {file.name} ...")
        text = resume_text(file)
        try:
            parsed = llm.ask_json(PARSE_PROMPT, text[:12000], purpose="scoring")
        except llm.LLMError as e:
            print(f"  could not summarise {file.name} yet: {e}")
            parsed = {"error": str(e)}
        parsed["mtime"] = mtime
        parsed["text"] = text[:6000]
        fill_profile_from(file.name, parsed)
        parsed.pop("profile", None)  # contact details live in the profile, not in the index
        index[file.name] = parsed
        changed = True
    for name in list(index):
        if not (config.RESUME_DIR / name).exists():
            del index[name]
            changed = True
    if changed:
        index_path().write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    _register_new_resumes(index)
    return index


def _register_new_resumes(index: dict):
    """Adds a disabled role for each resume that roles.json doesn't mention yet."""
    new = config.unassigned_resumes()
    if not new:
        return
    path = config.CONFIG_DIR / "roles.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for file in new:
        info = index.get(file.name, {})
        titles = info.get("suggested_titles") or [info.get("role") or file.stem.replace("_", " ")]
        data["roles"].append({
            "name": file.stem.lower(),
            "enabled": False,
            "resume": file.name,
            "titles": titles,
        })
        notify.alert(
            f"New resume found: {file.name}\nSuggested titles: {', '.join(titles)}\n"
            f"Review it on the Resumes page and switch it on to start applying with it."
        )
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def print_index():
    """Re-reads every resume and prints what the AI understood."""
    idx = build_index(force=True)
    for name, info in idx.items():
        print(f"\n=== {name} ===")
        print(f"role: {info.get('role')}  |  years: {info.get('years_experience')}")
        print(f"summary: {info.get('summary')}")
        print(f"skills: {', '.join(info.get('skills', [])[:20])}")
        print(f"suggested titles: {', '.join(info.get('suggested_titles', []))}")


if __name__ == "__main__":
    print_index()
