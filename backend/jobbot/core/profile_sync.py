"""Answers to application questions also fill the matching profile field.

When a form asks something the profile does not have yet (expected CTC, notice period, start date, relocation, ...)
and you answer it, that answer is converted to the field's format and saved in your profile, so every form after
that can use it. Only empty fields are filled: anything you entered yourself is never overwritten. Questions that
do not clearly match a field, or answers that cannot be read, change nothing.
"""
import re
from datetime import date, datetime

from jobbot.core import config

YES = {"yes", "y", "yeah", "yep", "sure", "ok", "okay", "true", "willing", "open to it", "i am", "i do"}
NO = {"no", "n", "nope", "false", "not willing", "i am not", "i do not", "i don't"}
MONTHS = {m: i for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], 1)}


def _yes_no(answer: str) -> str | None:
    a = answer.strip().lower().rstrip(".!")
    if a in YES or a.startswith(("yes", "i am willing", "willing")):
        return "Yes"
    if a in NO or a.startswith(("no", "not ")):
        return "No"
    return None


def _numbers(text: str) -> list[float]:
    return [float(n.replace(",", "")) for n in re.findall(r"\d[\d,]*(?:\.\d+)?", text)]


def _days(answer: str) -> int | None:
    a = answer.lower()
    if any(w in a for w in ("immediate", "right away", "asap", "now")):
        return 0
    m = re.search(r"(\d+(?:\.\d+)?)\s*(day|week|month)", a)
    if m:
        return round(float(m.group(1)) * {"day": 1, "week": 7, "month": 30}[m.group(2)])
    nums = _numbers(a)
    return int(nums[0]) if len(nums) == 1 and nums[0] <= 180 else None


def _lpa_range(answer: str) -> tuple[float, float] | None:
    """Expected pay as lakhs per year: '15-20 LPA', '18 lakh', '1500000', '1,25,000 per month'."""
    a = answer.lower()
    nums = _numbers(a)
    if not nums:
        return None
    if any(w in a for w in ("lpa", "lakh", "lac", " l ", "l/a")) or all(n < 200 for n in nums):
        vals = nums[:2]
    elif "month" in a or "/m" in a or "pm" in a.split():
        vals = [n * 12 / 100000 for n in nums[:2]]
    else:
        vals = [n / 100000 for n in nums[:2]]
    vals = [round(v, 2) for v in vals]
    return (vals[0], vals[-1]) if vals[0] > 0 else None


def _per_month(answer: str) -> float | None:
    """A monthly amount: '40000', '40,000 per month', '4.8 LPA' (converted), '480000 per year'."""
    a = answer.lower()
    nums = _numbers(a)
    if not nums:
        return None
    n = nums[0]
    if "lpa" in a or "lakh" in a or "lac" in a:
        return round(n * 100000 / 12)
    if "year" in a or "annum" in a or "annual" in a or n >= 300000:
        return round(n / 12)
    return round(n)


def _date(answer: str) -> str | None:
    a = answer.strip().lower()
    if any(w in a for w in ("immediate", "right away", "asap", "now")):
        return date.today().isoformat()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%d.%m.%Y", "%d %B %Y", "%d %b %Y", "%B %d %Y", "%b %d %Y"):
        try:
            return datetime.strptime(a.replace(",", "").title() if "%B" in fmt or "%b" in fmt else a, fmt).date().isoformat()
        except ValueError:
            continue
    m = re.search(r"([a-z]{3})[a-z]*\s+(\d{4})", a)  # "December 2026" -> 1 December 2026
    if m and m.group(1) in MONTHS:
        return date(int(m.group(2)), MONTHS[m.group(1)], 1).isoformat()
    return None


def _empty(value) -> bool:
    return value in (None, "", 0, 0.0) or (isinstance(value, str) and "TODO" in value)


# (question words, label, how to apply the answer to the profile)
def _rules():
    def wp_set(**fields):
        def apply(profile):
            wp = profile.setdefault("work_preferences", {})
            if all(_empty(wp.get(k)) for k in fields):
                wp.update(fields)
                return True
            return False
        return apply

    def set_in(section, key, value):
        def apply(profile):
            part = profile.setdefault(section, {})
            if _empty(part.get(key)):
                part[key] = value
                return True
            return False
        return apply

    return [
        # (test on the question, label, converter: answer -> apply function or None)
        (lambda q: "notice" in q, "Notice period",
         lambda a: (d := _days(a)) is not None and d > 0 and wp_set(notice_period_days=d)),
        (lambda q: "stipend" in q and "current" not in q, "Expected stipend",
         lambda a: (m := _per_month(a)) and wp_set(expected_stipend_per_month=m)),
        (lambda q: any(w in q for w in ("expected ctc", "expected salary", "salary expectation", "expected compensation",
                                        "expected annual", "expected package", "desired salary", "expected pay")),
         "Expected CTC", lambda a: (r := _lpa_range(a)) and wp_set(expected_salary_min_lpa=r[0], expected_salary_max_lpa=r[1])),
        (lambda q: "current" in q and any(w in q for w in ("ctc", "salary", "stipend", "compensation", "pay")), "Current salary / stipend",
         lambda a: (m := _per_month(a)) and wp_set(current_pay_per_month=m)),
        (lambda q: any(w in q for w in ("start date", "joining date", "date of joining", "earliest date", "available from",
                                        "when can you start", "when can you join")), "Earliest start date",
         lambda a: (d := _date(a)) and wp_set(earliest_start_date=d)),
        (lambda q: "relocat" in q, "Willing to relocate",
         lambda a: (v := _yes_no(a)) and wp_set(willing_to_relocate=v)),
        (lambda q: "authori" in q and "india" in q, "Authorized to work in India",
         lambda a: (v := _yes_no(a)) and set_in("authorization", "authorized_to_work_in_india", v)),
        (lambda q: "assessment" in q or "test" in q.split(), "Willing to take assessments",
         lambda a: (v := _yes_no(a)) and set_in("misc", "willing_to_take_assessment", v)),
        (lambda q: "how did you hear" in q or "how did you find" in q, "How did you hear about us",
         lambda a: len(a) <= 60 and set_in("misc", "how_did_you_hear", a.strip())),
        (lambda q: "github" in q, "GitHub URL",
         lambda a: "github.com/" in a.lower() and set_in("personal", "github", a.strip())),
        (lambda q: "portfolio" in q or "personal website" in q, "Portfolio URL",
         lambda a: re.match(r"https?://\S+\.\S+", a.strip()) and set_in("personal", "portfolio", a.strip())),
        (lambda q: "linkedin" in q and ("profile" in q or "url" in q), "LinkedIn URL",
         lambda a: "linkedin.com/" in a.lower() and set_in("personal", "linkedin", a.strip())),
        (lambda q: "current city" in q or "current location" in q or "where are you located" in q, "City",
         lambda a: 1 < len(a.strip()) <= 40 and not any(ch.isdigit() for ch in a) and set_in("address", "city", a.strip().split(",")[0])),
    ]


def fill_from_answer(question: str, answer: str) -> list[str]:
    """Fills the profile field this question is about, if it is still empty. Returns the labels filled."""
    q = re.sub(r"\s+", " ", question.lower())
    a = (answer or "").strip()
    if not a or a.lower() in ("skip", "ok"):
        return []
    try:
        profile = config.load_profile()
    except config.ConfigError:
        return []
    filled = []
    for matches, label, convert in _rules():
        if matches(q):
            try:
                apply = convert(a)  # None/False when the answer cannot be read for this field
                if callable(apply) and apply(profile):  # False when the field already has a value
                    filled.append(label)
            except Exception:
                pass
            break  # one question fills at most one field
    if filled:
        config.save_json("profile.json", profile)
    return filled
