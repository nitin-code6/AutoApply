"""Does a job post say the work is unpaid? Read from the post's own words, with no AI call.

The word alone proves nothing: "unpaid leave" is a benefit, "paid or unpaid internships count as experience" is a
requirement. So each pattern asks for the word next to the job, its pay or its duration, and a post that gives no pay
details is never called unpaid. Checked against 16,000 real posts; add a real sentence to tests/test_unpaid.py when one
is read wrongly."""
import re

_UNPAID = r"(?:un[- ]?paid|non[- ]?paid)"
_WORK = r"(?:intern(?:ship)?s?|roles?|positions?|opportunity|job|traineeship|trainee|apprenticeship|engagement|program(?:me)?|fellowship|work|project|basis|volunteer\w*|collaboration|commitment)"
_PAY = r"(?:stipend|salary|compensation|remuneration|pay(?:ment)?|ctc|package|paid status)"

_PATTERNS = [re.compile(p, re.I) for p in (
    # "unpaid internship", "unpaid, remote, 3-month role", "Internship (unpaid)"
    rf"{_UNPAID}\b(?:[\s,/&()-]+[\w-]+){{0,7}}?[\s,/&()-]+{_WORK}\b",
    rf"\b{_WORK}\s*(?:type\s*)?[:(|–—-]+\s*{_UNPAID}\b",
    # "Stipend: Unpaid", "Compensation - None", "Stipend: Rs 0" (not "0 - 20,000")
    rf"\b{_PAY}\b(?:\s*/\s*\w+)?\s*(?:details|type|range)?\s*[:|–—-]*\s*(?:this is an?\s+|currently\s+|initially\s+)?{_UNPAID}\b",
    rf"\btype\s*[:–—-]+\s*(?:\w+,?\s+){{0,2}}?{_UNPAID}\b",
    rf"\(\s*{_UNPAID}\s*\)|[^\w\s,.'\"/-]\s*{_UNPAID}\s*[|\n.,;]",      # "3 months (unpaid)", "💼 Unpaid |"
    rf"\b(?:remote|on-?site|hybrid|flexible|part[- ]time|full[- ]time|seats?)[\s,&]+(?:and\s+)?{_UNPAID}\b(?=\s*(?:[.,;|\n]|$|duration))",
    rf"\bfirst (?:\w+ )?(?:months?|weeks?) (?:(?:is|are|will be) )?{_UNPAID}\b",
    rf"\b(?:stipend|salary|compensation|remuneration)\s*[:–—-]+\s*(?:nil|none|zero|no (?:stipend|salary|pay)|(?:₹|rs\.?|inr)?\s*0(?:/-)?)(?=[ ]*(?:$|[\n;)|(•]|[.,](?!\d)|- (?!\s*[₹\d])))",
    # "this internship is unpaid", "the first three months are unpaid", "the role will initially be unpaid"
    rf"\b(?:{_WORK}|this|it|months?|weeks?|period|phase)\b(?:\s+[\w()-]+){{0,4}}?\s+(?:is|are|will be|would be|be|remains?)\s+(?:[\w-]+\s+){{0,3}}?{_UNPAID}\b",
    rf"(?:^|[\n•·*|;.]|- )\s*{_UNPAID}\s*(?:$|[\n.,;|(]|but\b|with\b|for\b)",
    # "no stipend", "does not offer a stipend", "no salary for the first 3 months", "no pay at all"
    r"\b(?:no|without(?: an?| any)?|zero) (?:fixed |monetary |financial )?stipend\b",
    r"\b(?:no|without(?: any)?|zero) (?:salary|pay|payment|remuneration)(?: or stipend| at all| initially| for (?:the )?first| will be| is (?:offered|provided)| during (?:the|this) internship)",
    r"\b(?:no|without(?: any)?) (?:monetary|financial) (?:compensation|remuneration|benefits?)\b",
    r"\b(?:does not|doesn't|do not|don't|will not|won't|cannot|can't|not) (?:currently |be )?(?:offer(?:ing)?|provid(?:e|ing)|includ(?:e|ing)|carry|pay(?:ing)?)(?: you)?(?: an?| any)?(?: monthly| fixed)? (?:stipend|salary|(?:monetary|financial) compensation|remuneration)\b",
    r"\bnot a paid (?:internship|role|position|job|opportunity)\b",
    # paid in shares only, or volunteering
    r"\b(?:compensation|pay|salary|equity)\s*[:–—-]+\s*equity[- ]only\b|\bequity[- ]only (?:role|position|compensation|engagement|at this stage)",
    r"\b(?:on an?|this is an?|purely|is an?) (?:\w+ )?volunt(?:eer|ary)(?:[- ]based)? (?:basis|role|position|internship|opportunity|job)\b|\bvolunteer (?:basis|role|position|internship)\b",
)]
_TITLE = re.compile(rf"\b{_UNPAID}\b|\bno stipend\b|\bwithout (?:pay|stipend)\b|\bequity[- ]only\b"
                    r"|\bvolunteer\b(?! (?:coordinator|manager|engagement|program|services|relations))", re.I)

# Right before the words: turned round ("not unpaid"), or both kinds named ("paid or unpaid").
_NOT_BEFORE = re.compile(r"(?:\bnot(?: an?)?|\bnever|\bno|n't(?: an?)?|\bpaid\s*(?:or|and|/|,)|\bincluding|\bwhether|\bany)\s*\(?\s*$", re.I)
# Right after "unpaid": time off, bills, or both kinds named.
_NOT_AFTER = re.compile(r"^[\s,-]*(?:(?:and|or|/|&)\s*paid\b|(?:\w+\s+){0,2}?(?:leaves?|time|days?|holidays?|vacation|sabbaticals?|overtime|breaks?|"
                        r"invoices?|bills?|claims?|dues|debts?|balances?|accounts?|taxes|lunch|loans?|amounts?|receivables?|wages?|salar\w+|fees?|rent|absences?|parental|maternity|care\w*)\b)", re.I)
# Only the training before the (paid) internship.
_TRAINING_ONLY = re.compile(r"^[^.\n]{0,40}\b(?:pre-?internship|pre-?joining|training (?:period|phase)|application|selection|assessment|interview)\b", re.I)
_WORD = re.compile(_UNPAID, re.I)


def asks_about_unpaid(label: str) -> bool:
    """Does a question on an application form show the job is unpaid ("Are you fine with an unpaid internship?")?"""
    text = " ".join((label or "").replace("’", "'").split())
    if re.search(r"\b(?:have you|did you|previous|past)\b", text, re.I):
        return False  # about your experience, not this job
    word = _WORD.search(text)
    if word:
        return not _NOT_BEFORE.search(text[:word.start()]) and not _NOT_AFTER.match(text[word.end():])
    return bool(re.search(r"\b(?:no|without(?: an?| any)?|zero) (?:stipend|salary|pay)\b", text, re.I))


def unpaid_reason(title: str, description: str) -> str | None:
    """"unpaid: <the post's own words>" when the post says so, else None."""
    if _TITLE.search(title or ""):
        return "unpaid: the title says so"
    text = re.sub(r"[ \t\xa0​]+", " ", (description or "").replace("’", "'").replace("\r", ""))
    for pattern in _PATTERNS:
        for m in pattern.finditer(text):
            word = _WORD.search(m.group(0))
            at, end = (m.start() + word.start(), m.start() + word.end()) if word else (m.start(), m.end())
            if _NOT_BEFORE.search(text[max(0, at - 25):at]) or (word and _NOT_AFTER.match(text[end:end + 60])):
                continue
            if not word and "first" not in m.group(0).lower() and _TRAINING_ONLY.match(text[end:end + 100]):
                continue
            return f"unpaid: \"{' '.join(m.group(0).split()).strip(' .,;|-•·*')[:80]}\""
    return None
