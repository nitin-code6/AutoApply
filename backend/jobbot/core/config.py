"""Configuration: settings.json, roles.json and profile.json, per user workspace.

Every user has a workspace folder (storage/users/...) holding their config, resumes, job database, Gmail login
and LinkedIn browser profile: storage/users/owner for the person who runs this installation,
storage/users/<id> for everyone else. Code always reads paths through this module (config.CONFIG_DIR, ...),
which resolve to the workspace of the user the current request or bot run belongs to.
"""
import contextlib
import json
import os
import re
import shutil
from contextvars import ContextVar
from dataclasses import dataclass, field
from pathlib import Path

PROJECT = Path(__file__).resolve().parents[3]  # repository root (backend/jobbot/core/config.py -> ../../../)
BACKEND = PROJECT / "backend"
FRONTEND = PROJECT / "frontend"
STORAGE = Path(os.getenv("JOBBOT_STORAGE") or PROJECT / "storage")  # a server keeps it on a persistent disk
APP_DATA = STORAGE / "app"                     # app-wide: accounts database, keys, Gmail app credentials
USERS_DIR = STORAGE / "users"                  # one workspace folder per account
OWNER_WORKSPACE = USERS_DIR / "owner"          # the person who runs this installation
ROOT = OWNER_WORKSPACE                         # default workspace (command line, scheduled tasks)
TEMPLATES = Path(__file__).resolve().parents[1] / "templates"

JOB_TYPES = {"internship": "I", "full_time": "F", "contract": "C", "part_time": "P"}
WORK_TYPES = {"onsite": "1", "remote": "2", "hybrid": "3"}

ENV_FILE = Path(os.getenv("JOBBOT_ENV_FILE") or PROJECT / ".env")  # app-wide settings (and the owner's original keys)

try:
    from dotenv import load_dotenv
    load_dotenv(ENV_FILE)
except ImportError:
    pass

# A hosted copy without a browser serves the website and accounts only: it has no Chrome or LinkedIn login,
# so it never starts the bot. The bot runs on the PC where AutoApply is installed.
WEB_ONLY = os.getenv("JOBBOT_WEB_ONLY", "").lower() in ("1", "true", "yes")

# The web version on a Linux server: Chrome runs on a virtual screen (Xvfb), Gmail is connected in the user's own
# browser, and nothing opens windows on the server itself.
SERVER_MODE = os.getenv("JOBBOT_SERVER", "").lower() in ("1", "true", "yes")

_workspace: ContextVar[Path] = ContextVar("workspace", default=ROOT)


def workspace() -> Path:
    return _workspace.get()


def set_workspace(path: Path):
    """Switches the current context (request or bot thread) to a user's workspace. Returns a reset token."""
    return _workspace.set(Path(path))


@contextlib.contextmanager
def using_workspace(path: Path):
    token = set_workspace(path)
    try:
        yield
    finally:
        _workspace.reset(token)


def __getattr__(name: str):
    """config.CONFIG_DIR / RESUME_DIR / DATA_DIR follow the current workspace."""
    ws = workspace()
    if name == "CONFIG_DIR":
        return ws / "config"
    if name == "RESUME_DIR":
        return ws / "resumes"
    if name == "DATA_DIR":
        return ws / "data"
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _config_dir() -> Path:
    return workspace() / "config"


def _resume_dir() -> Path:
    return workspace() / "resumes"


def create_workspace(path: Path):
    """A fresh workspace for a new user, from the templates."""
    for sub in ("config", "resumes", "data"):
        (path / sub).mkdir(parents=True, exist_ok=True)
    for name in ("profile.json", "roles.json", "settings.json"):
        target = path / "config" / name
        if not target.exists():
            shutil.copy(TEMPLATES / name, target)


# ---------- per-user keys and account settings (encrypted) ----------

USER_KEYS = ("APPLY_EMAIL", "LLM_PROVIDER", "GEMINI_API_KEY", "GROQ_API_KEY", "HUNTER_API_KEY",
             "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID")


def _fernet():
    from cryptography.fernet import Fernet
    key = os.getenv("SECRET_KEY", "").encode()
    if key and len(key) != 44:  # any passphrase works: derive a valid Fernet key from it
        import base64
        import hashlib
        key = base64.urlsafe_b64encode(hashlib.sha256(key).digest())
    if not key:
        key_file = APP_DATA / "master.key"
        if not key_file.exists():
            APP_DATA.mkdir(parents=True, exist_ok=True)
            key_file.write_bytes(Fernet.generate_key())
        key = key_file.read_bytes()
    return Fernet(key)


def _secrets_file() -> Path:
    return workspace() / "secrets.enc"


def _load_secrets() -> dict:
    f = _secrets_file()
    if not f.exists():
        return {}
    return json.loads(_fernet().decrypt(f.read_bytes()))


def secret(name: str, default: str = "") -> str:
    """A user's key or account setting; the owner's workspace also falls back to the original .env."""
    store = _load_secrets()
    if store.get(name):
        return store[name]
    if name in store.get("_deleted", []):  # deleted on the Setup page: the .env copy does not come back either
        return default
    if workspace() == ROOT or name not in USER_KEYS:
        return os.getenv(name, default)
    return default


def read_env() -> dict:
    """The current user's keys and account settings (for the Setup page; never sent to the browser)."""
    return {k: secret(k) for k in USER_KEYS}


def set_env(updates: dict):
    """Saves keys / account settings for the current user (encrypted)."""
    store = _load_secrets()
    store.update({k: str(v) for k, v in updates.items()})
    deleted = [k for k in store.get("_deleted", []) if k not in updates]  # a key saved again is no longer deleted
    if deleted:
        store["_deleted"] = deleted
    else:
        store.pop("_deleted", None)
    _write_secrets(store)


def delete_secret(name: str):
    """Deletes one of the current user's saved keys (and keeps a key in .env from standing in for it)."""
    store = _load_secrets()
    store.pop(name, None)
    store["_deleted"] = sorted(set(store.get("_deleted", [])) | {name})
    _write_secrets(store)


def _write_secrets(store: dict):
    f = _secrets_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(_fernet().encrypt(json.dumps(store).encode()))


def save_json(name: str, data):
    (_config_dir() / name).write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


class ConfigError(Exception):
    pass


@dataclass
class Location:
    name: str
    work_types: list[str]
    distance_miles: int = 0  # LinkedIn's "within" radius around a city; 0 = LinkedIn's own default


MAX_CITIES = 10  # each city is its own search, so a run stays a reasonable length
# The radius choices offered for a city (km on the page), as LinkedIn's distance filter in miles.
DISTANCE_MILES = {0: 0, 15: 10, 40: 25, 80: 50, 160: 100}


@dataclass
class Role:
    name: str
    resume: str
    titles: list[str]
    job_types: list[str]
    min_years: int
    max_years: int
    locations: list[Location]
    posted_within_hours: int
    exclude_title_words: list[str] = field(default_factory=list)
    daily_limit: int = 0  # most applications per day with this resume; 0 = only the overall daily limit

    @property
    def resume_path(self) -> Path:
        return _resume_dir() / self.resume

    def linkedin_experience_codes(self) -> list[str]:
        """Maps job types and years to LinkedIn's f_E experience filter."""
        codes = set()
        if "internship" in self.job_types:
            codes.add("1")
        if any(t != "internship" for t in self.job_types):
            if self.min_years <= 1:
                codes.add("2")  # entry level
            if self.max_years >= 2 and self.min_years <= 4:
                codes.add("3")  # associate
            if self.max_years >= 5:
                codes.add("4")  # mid-senior
        return sorted(codes)

    def linkedin_job_type_codes(self) -> list[str]:
        return [JOB_TYPES[t] for t in self.job_types]


def _read_json(name: str) -> dict:
    path = _config_dir() / name
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise ConfigError(f"missing {path}")
    except json.JSONDecodeError as e:
        raise ConfigError(f"{path} is not valid JSON: {e}")


def load_settings() -> dict:
    return _read_json("settings.json")


def auto_apply(settings: dict | None = None) -> bool:
    """Apply automatically (on unless switched off): runs search and the extension applies. Off: runs only search and
    score; Easy Apply jobs wait on the Jobs page for you (and "Let the bot apply" on one job still works)."""
    return bool((settings or load_settings()).get("auto_apply", True))


def hourly_check(settings: dict | None = None) -> bool:
    """A small search every hour of the day for jobs just posted (on unless switched off)."""
    return bool((settings or load_settings()).get("hourly_check", True))


def skip_unpaid(settings: dict | None = None) -> bool:
    """Leave out jobs and internships whose post says they are unpaid (on unless switched off)."""
    return bool((settings or load_settings()).get("skip_unpaid", True))


def stale_days(settings: dict | None = None) -> int:
    """Jobs not applied to leave the lists after this many days (they go to Removed, from where they can come back).
    0 keeps them."""
    try:
        return max(0, int((settings or load_settings()).get("remove_after_days", 7)))
    except (TypeError, ValueError):
        return 7


def daily_cap(settings: dict | None = None) -> int:
    """Most applications the bot sends today: your own limit, or the site owner's limit for your account if lower."""
    from jobbot.core import limits
    own = (settings or load_settings())["daily_application_cap"]
    admin = limits.current()["applications"]
    return min(own, admin) if admin else own


# ---------- profile: required fields and retired job-specific fields ----------

# Fields every application needs. Paths use "education[0]" for the first (main) education entry.
PROFILE_REQUIRED = [
    ("personal.first_name", "First name"),
    ("personal.last_name", "Last name"),
    ("personal.phone_country_code", "Country code"),
    ("personal.phone", "Phone number"),
    ("personal.personal_email", "Personal email"),
    ("personal.linkedin", "LinkedIn URL"),
    ("address.city", "City"),
    ("address.country", "Country"),
    ("education[0].school", "School / college"),
    ("education[0].degree", "Degree"),
    ("education[0].field", "Field of study"),
    ("education[0].end", "Graduation year"),
    ("work_preferences.earliest_start_date", "Earliest start date"),
    ("work_preferences.willing_to_relocate", "Willing to relocate"),
    ("authorization.authorized_to_work_in_india", "Authorized to work in India"),
    ("work_preferences.notice_period_days", "Notice period"),
    ("work_preferences.current_pay_per_month", "Current salary"),
    ("work_preferences.expected_salary_min_lpa", "Expected salary"),
]
# Required numbers where 0 does not count as filled in (nobody expects a salary of 0).

# Job-specific fields that used to live in the profile. Their values become saved answers, so the bot reuses
# them when a form asks, and anything new of this kind is asked once on the Questions page instead.
RETIRED_FIELDS = {
    ("personal", "leetcode_solved"): "How many LeetCode problems have you solved?",
    ("eeo", "ethnicity"): "What is your ethnicity?",
    ("eeo", "veteran"): "What is your veteran status?",
}


# Pay and notice period are numbers, so forms that want digits can be filled exactly; pay_facts() converts them.
WORK_NUMBERS = {  # "" = not filled in yet (required on the Profile page); 0 is a real answer
    "notice_period_days": "",         # 0 = can join on the earliest start date
    "expected_salary_min_lpa": "",    # full-time CTC range in lakhs per year
    "expected_salary_max_lpa": "",
    "salary_negotiable": True,
    "expected_stipend_per_month": 0,  # internships; 0 = as per company norms
    "current_pay_per_month": "",      # 0 = none (a fresher)
    "currency": "INR",
}
PAY_CONFIRM_MARK = "pay_fields_confirmed"  # file in config/: the one-time "please confirm these" step is done


def _number(text: str) -> float | None:
    m = re.search(r"\d[\d,]*(?:\.\d+)?", text or "")
    return float(m.group().replace(",", "")) if m else None


def _old_pay_to_numbers(wp: dict) -> bool:
    """Converts the old free-text pay and notice fields into WORK_NUMBERS. Returns True if anything changed."""
    changed = False
    text = wp.pop("notice_period", None)
    if text is not None:
        changed = True
        low = str(text).lower()
        m = re.search(r"(\d+)\s*(day|week|month)", low)
        if m:
            wp["notice_period_days"] = int(m.group(1)) * {"day": 1, "week": 7, "month": 30}[m.group(2)]
    text = wp.pop("expected_salary_full_time", None)
    if text is not None:
        changed = True
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:-|to|–)\s*(\d+(?:\.\d+)?)\s*(?:lpa|lakh)", str(text), re.I)
        one = re.search(r"(\d+(?:\.\d+)?)\s*(?:lpa|lakh)", str(text), re.I)
        if m:
            wp["expected_salary_min_lpa"], wp["expected_salary_max_lpa"] = float(m.group(1)), float(m.group(2))
        elif one:
            wp["expected_salary_min_lpa"] = wp["expected_salary_max_lpa"] = float(one.group(1))
        wp["salary_negotiable"] = "negotiable" in str(text).lower() or not (m or one)
    text = wp.pop("expected_stipend_internship", None)
    if text is not None:
        changed = True
        n = _number(str(text))
        if n and n >= 1000:
            wp["expected_stipend_per_month"] = n
    text = wp.pop("current_salary", None)
    if text is not None:
        changed = True
        n, low = _number(str(text)), str(text).lower()
        if n:
            if "lpa" in low or "lakh" in low:
                n = n * 100000 / 12
            elif "year" in low or "annum" in low:
                n = n / 12
            wp["current_pay_per_month"] = round(n)
    for key, default in WORK_NUMBERS.items():
        if key not in wp:
            wp[key] = default
            changed = True
    for key in WORK_NUMBERS:
        if isinstance(wp[key], float) and wp[key].is_integer():
            wp[key] = int(wp[key])
    # Profiles made before these fields were required held 0 by default, and 0 was sent on forms. Clear those
    # zeros once so the user confirms them (typing 0 afterwards is kept).
    mark = _config_dir() / PAY_CONFIRM_MARK
    if not mark.exists():
        for key in ("notice_period_days", "current_pay_per_month", "expected_salary_min_lpa", "expected_salary_max_lpa"):
            if wp.get(key) in (0, 0.0, "0"):
                wp[key] = ""
                changed = True
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.write_text("1", encoding="utf-8")
    return changed


def pay_facts(profile: dict) -> dict:
    """Pay and joining facts in every unit a form may ask for, so the agent never has to convert."""
    from datetime import date
    wp = profile.get("work_preferences", {})
    lo, hi = float(wp.get("expected_salary_min_lpa") or 0), float(wp.get("expected_salary_max_lpa") or 0)
    notice_set = str(wp.get("notice_period_days", "")).strip() != ""  # only figures the user entered are used
    current_set = str(wp.get("current_pay_per_month", "")).strip() != ""
    hi = hi or lo
    cur = float(wp.get("current_pay_per_month") or 0)
    stipend = float(wp.get("expected_stipend_per_month") or 0)
    days_to_start = None
    try:
        days_to_start = max(0, (date.fromisoformat(wp.get("earliest_start_date", "")) - date.today()).days)
    except ValueError:
        pass
    notice = int(float(wp.get("notice_period_days") or 0))
    facts = {
        "currency": wp.get("currency", "INR"),
        "salary_negotiable": bool(wp.get("salary_negotiable", True)),
        "days_until_earliest_start_date": days_to_start,
    }
    if notice_set:
        facts["notice_period"] = {"days": notice, "weeks": round(notice / 7, 1), "months": round(notice / 30, 1)}
    if lo:
        facts["expected_ctc"] = {
            "lpa": {"min": lo, "max": hi, "single_number": lo},
            "per_year": {"min": round(lo * 100000), "max": round(hi * 100000), "single_number": round(lo * 100000)},
            "per_month": {"min": round(lo * 100000 / 12), "max": round(hi * 100000 / 12),
                          "single_number": round(lo * 100000 / 12)},
        }
    if str(wp.get("expected_salary_min_lpa", "")).strip() != "" and not lo:
        facts["expected_ctc"] = {"undisclosed": True, "note": "the user entered 0: never state an expected salary figure"}
    if stipend:
        facts["expected_stipend"] = {"per_month": round(stipend), "per_year": round(stipend * 12)}
    if current_set and not cur:
        facts["current_pay"] = {"per_month": 0, "per_year": 0, "lpa": 0, "note": "no current salary (the user entered 0)"}
    if cur:
        facts["current_pay"] = {"per_month": round(cur), "per_year": round(cur * 12), "lpa": round(cur * 12 / 100000, 2)}
    return facts


def _path_value(profile: dict, path: str):
    obj = profile
    for part in path.split("."):
        name, _, index = part.partition("[")
        obj = obj.get(name) if isinstance(obj, dict) else None
        if index:
            i = int(index.rstrip("]"))
            obj = obj[i] if isinstance(obj, list) and len(obj) > i else None
        if obj is None:
            return None
    return obj


# The profile photo, for forms that ask for one: a JPG or PNG in the account's own folder.
PHOTO_TYPES = {".jpg": "image/jpeg", ".png": "image/png"}
PHOTO_LABEL = "Profile photo"
PHOTO_WORDS = re.compile(r"\b(photo|photograph|picture|headshot|selfie|passport[- ]size)", re.I)


def profile_photo() -> Path | None:
    for ext in PHOTO_TYPES:
        path = workspace() / f"photo{ext}"
        if path.is_file():
            return path
    return None


def profile_missing(profile: dict | None = None) -> list[str]:
    """Labels of required profile fields that are still empty (the profile photo included)."""
    profile = load_profile() if profile is None else profile
    missing = []
    for path, label in PROFILE_REQUIRED:
        value = _path_value(profile, path)
        if value is None or (isinstance(value, str) and (not value.strip() or "TODO" in value)):
            missing.append(label)
    if profile_photo() is None:
        missing.append(PHOTO_LABEL)
    return missing


def tidy_profile(profile: dict) -> bool:
    """Moves retired fields into saved answers and keeps full_name in step with the name fields.
    Returns True if the profile changed."""
    from jobbot.core import db
    changed, answers = False, []
    for (section, key), question in RETIRED_FIELDS.items():
        part = profile.get(section)
        if isinstance(part, dict) and key in part:
            value = part.pop(key)
            if isinstance(value, str) and value.strip() and value.strip() != "Prefer not to say" and "TODO" not in value:
                answers.append((question, value.strip()))
            changed = True
    skills = profile.pop("skill_years", None)
    if skills is not None:
        changed = True
        for skill, years in skills.items():
            if not skill.startswith("_") and years not in ("", None):
                answers.append((f"How many years of experience do you have with {skill}?", str(years)))
    wp = profile.get("work_preferences")
    if isinstance(wp, dict) and _old_pay_to_numbers(wp):
        changed = True
    personal = profile.get("personal")
    if isinstance(personal, dict):
        full = " ".join(personal.get(k, "").strip() for k in ("first_name", "middle_name", "last_name")
                        if personal.get(k, "").strip())
        if full and personal.get("full_name") != full:
            personal["full_name"] = full
            changed = True
    if answers:
        conn = db.connect()
        try:
            for question, answer in answers:
                if not db.find_answer(conn, question):
                    db.save_answer(conn, question, answer)
        finally:
            conn.close()
    return changed


def load_profile() -> dict:
    profile = _read_json("profile.json")
    if tidy_profile(profile):
        save_json("profile.json", profile)
    return profile


def load_roles(only_enabled: bool = True) -> list[Role]:
    data = _read_json("roles.json")
    defaults = data.get("defaults", {})
    roles = []
    for raw in data.get("roles", []):
        if only_enabled and not raw.get("enabled", True):
            continue
        merged = {**defaults, **raw}
        name = merged.get("name") or merged.get("resume", "?")
        exp = merged.get("experience", {})

        job_types = merged.get("job_types", [])
        bad = [t for t in job_types if t not in JOB_TYPES]
        if bad or not job_types:
            raise ConfigError(f"role {name}: job_types must be from {list(JOB_TYPES)}, got {job_types}")

        locations = []
        for loc in merged.get("locations", []):
            wt = loc.get("work_types", list(WORK_TYPES))
            bad = [w for w in wt if w not in WORK_TYPES]
            if bad:
                raise ConfigError(f"role {name}: work_types must be from {list(WORK_TYPES)}, got {wt}")
            cities = [str(x).strip() for x in loc.get("cities") or [] if str(x).strip()]
            if len(cities) > MAX_CITIES:
                raise ConfigError(f"role {name}: at most {MAX_CITIES} cities per place (each one is a separate search)")
            km = int(loc.get("distance_km") or 0)
            if km not in DISTANCE_MILES:
                raise ConfigError(f"role {name}: distance must be one of {sorted(DISTANCE_MILES)} km")
            if not cities:  # the whole country or region, as before
                locations.append(Location(loc["name"], wt))
            for city in cities:  # "Pune, Maharashtra" under India -> "Pune, Maharashtra, India"
                country = str(loc["name"]).strip()
                full = city if country.lower() in city.lower() else f"{city}, {country}"
                locations.append(Location(full, wt, DISTANCE_MILES[km]))
        if not locations:
            raise ConfigError(f"role {name}: at least one location is required")

        if not merged.get("titles"):
            raise ConfigError(f"role {name}: titles list is empty")

        role = Role(
            name=name,
            resume=merged["resume"],
            titles=merged["titles"],
            job_types=job_types,
            min_years=int(exp.get("min_years", 0)),
            max_years=int(exp.get("max_years", 1)),
            locations=locations,
            posted_within_hours=int(merged.get("posted_within_hours", 168)),
            exclude_title_words=[w.lower() for w in merged.get("exclude_title_words", [])],
            daily_limit=max(0, int(merged.get("daily_limit") or 0)),
        )
        if role.min_years > role.max_years:
            raise ConfigError(f"role {name}: min_years is greater than max_years")
        if Path(role.resume).name != role.resume or not role.resume_path.is_file():  # a file in your resumes folder, never a path
            raise ConfigError(f"role {name}: resume {role.resume} not found")
        roles.append(role)
    return roles


RESUME_EXTS = (".docx", ".pdf")


def resume_files() -> list[Path]:
    """Resumes in resumes/ (Word files; a PDF only when there is no .docx with the same name)."""
    _resume_dir().mkdir(parents=True, exist_ok=True)
    files = [p for p in _resume_dir().iterdir() if p.suffix.lower() in RESUME_EXTS and not p.name.startswith("~$")]
    docx_stems = {p.stem for p in files if p.suffix.lower() == ".docx"}
    return sorted(p for p in files if p.suffix.lower() == ".docx" or p.stem not in docx_stems)


def unassigned_resumes() -> list[Path]:
    """Resumes in resumes/ that no role in roles.json uses yet."""
    data = _read_json("roles.json")
    used = {r.get("resume") for r in data.get("roles", [])}
    return [p for p in resume_files() if p.name not in used]


def profile_todos(obj=None, path="") -> list[str]:
    """Paths of profile fields that still contain TODO."""
    if obj is None:
        obj = load_profile()
    found = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if not k.startswith("_"):
                found += profile_todos(v, f"{path}.{k}" if path else k)
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            found += profile_todos(v, f"{path}[{i}]")
    elif isinstance(obj, str) and "TODO" in obj:
        found.append(path)
    return found


def missing_env() -> list[str]:
    needed = ["APPLY_EMAIL", "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID"]
    provider = secret("LLM_PROVIDER", "gemini")
    if provider == "gemini":
        needed.append("GEMINI_API_KEY")
    elif provider == "groq":
        needed.append("GROQ_API_KEY")
    missing = [k for k in needed if not secret(k)]
    if not (APP_DATA / "credentials.json").exists():
        missing.append("credentials.json (Gmail API)")
    return missing


def print_report():
    """Prints what is configured and what is still missing."""
    settings = load_settings()
    roles = load_roles()
    print(f"Settings: cap {settings['daily_application_cap']}/day, "
          f"min score {settings['min_match_score']}, "
          "submits automatically\n")
    for r in roles:
        locs = ", ".join(f"{l.name} ({'/'.join(l.work_types)})" for l in r.locations)
        print(f"[{r.name}] resume={r.resume}")
        print(f"  titles:     {', '.join(r.titles)}")
        print(f"  job types:  {', '.join(r.job_types)}  |  experience {r.min_years}-{r.max_years} yrs")
        print(f"  locations:  {locs}")
        print(f"  LinkedIn filters: f_JT={','.join(r.linkedin_job_type_codes())} "
              f"f_E={','.join(r.linkedin_experience_codes())}\n")

    extra = unassigned_resumes()
    if extra:
        print("Resumes with no role yet (the bot will suggest titles for these):")
        for p in extra:
            print(f"  - {p.name}")
        print()

    todos = profile_todos()
    print(f"profile.json fields still TODO ({len(todos)}):")
    for t in todos:
        print(f"  - {t}")

    env = missing_env()
    print(f"\nMissing secrets/files ({len(env)}):")
    for e in env:
        print(f"  - {e}")


if __name__ == "__main__":
    print_report()
