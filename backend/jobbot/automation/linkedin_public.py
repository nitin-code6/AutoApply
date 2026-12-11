"""LinkedIn's public job search and job pages: they work without signing in, so searching never depends on a
LinkedIn session (Easy Apply runs in the user's own Chrome, through the AutoApply extension)."""
import html
import os
import re
from datetime import datetime, timedelta

import requests

from jobbot.automation import linkedin
from jobbot.core import runtime

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) "
      "Chrome/130.0.0.0 Safari/537.36")
# JOBBOT_LINKEDIN_BASE points the search at a stand-in LinkedIn in the end-to-end tests.
BASE = os.getenv("JOBBOT_LINKEDIN_BASE", "https://www.linkedin.com").rstrip("/")
SEARCH = BASE + "/jobs-guest/jobs/api/seeMoreJobPostings/search"
POSTING = BASE + "/jobs-guest/jobs/api/jobPosting/{}"
PER_PAGE = 10  # the public search returns 10 jobs per request


class Refused(RuntimeError):
    """LinkedIn asked to slow down (429) and did not answer after the short waits either: worth another try later."""


def _get(url: str, params: dict | None = None) -> str:
    """GET with a short back-off when LinkedIn asks to slow down (429) or hiccups (5xx)."""
    for attempt in range(4):
        r = requests.get(url, params=params, headers={"user-agent": UA, "accept-language": "en-US,en;q=0.9"},
                         timeout=20)
        if r.status_code == 200:
            return r.text
        if r.status_code == 404:
            return ""
        if r.status_code in (429, 500, 502, 503, 999) and attempt < 3:
            runtime.wait(4 * (attempt + 1))
            continue
        raise (Refused if r.status_code in (429, 999) else RuntimeError)(f"LinkedIn answered {r.status_code}")
    return ""


def _text(fragment: str) -> str:
    """Visible text of an HTML fragment."""
    fragment = re.sub(r"(?is)<(script|style)\b.*?</\1>", " ", fragment)
    fragment = re.sub(r"(?i)<br\s*/?>|</(p|li|div|h\d|ul|ol)>", "\n", fragment)
    fragment = re.sub(r"(?i)<li\b[^>]*>", "\n- ", fragment)
    text = html.unescape(re.sub(r"<[^>]+>", " ", fragment))
    text = re.sub(r"[ \t\r\f\v]+", " ", text)
    return re.sub(r"\s*\n\s*", "\n", text).strip()


def _first(markup: str, cls: str) -> str:
    """Text of the first element whose class list contains cls."""
    m = re.search(r'<(\w+)[^>]*class="[^"]*\b' + re.escape(cls) + r'\b[^"]*"[^>]*>(.*?)</\1>', markup, re.S)
    return _text(m.group(2)) if m else ""


AGE_MINUTES = {"second": 0, "minute": 1, "hour": 60, "day": 1440, "week": 10080, "month": 43200, "year": 525600}


def posted_at(text: str, now: datetime | None = None) -> str | None:
    """LinkedIn's "23 minutes ago" or "Just now" as a time (ISO), None when it says neither."""
    now = now or datetime.now()
    m = re.search(r"(\d+)\s+(second|minute|hour|day|week|month|year)s?\s+ago", text, re.I)
    if m:
        minutes = int(m.group(1)) * AGE_MINUTES[m.group(2).lower()]
    elif re.search(r"just now", text, re.I):
        minutes = 0
    else:
        return None
    return (now - timedelta(minutes=minutes)).isoformat(timespec="seconds")


def parse_cards(markup: str) -> list[dict]:
    """Job cards [{job_id, title, company, location, posted_at}] from one page of public search results."""
    cards = []
    for block in re.split(r"(?=<li\b)", markup):
        m = re.search(r"urn:li:jobPosting:(\d+)", block)
        if not m:
            continue
        cards.append({"job_id": m.group(1), "title": _first(block, "base-search-card__title"),
                      "company": _first(block, "base-search-card__subtitle"),
                      "location": _first(block, "job-search-card__location"),
                      "posted_at": posted_at(_text(" ".join(re.findall(r"<time\b[^>]*>(.*?)</time>", block, re.S))))})
    return cards


def search(role, location, max_pages: int = 1, hours: float | None = None, easy_only: bool = False,
           first_page: int = 0) -> list[dict]:
    """Job cards for one role and location: as many as max_pages signed-in result pages (25 jobs each) would show.
    easy_only: only Easy Apply jobs (LinkedIn's own filter). first_page: skip the result pages before it (a deeper
    look that does not fetch the first pages again)."""
    jobs = {}
    for start in range(first_page * 25, max_pages * 25, PER_PAGE):
        runtime.check_stop()
        params = linkedin.search_params(role, location, start=start, hours=hours, easy_only=easy_only)
        cards = parse_cards(_get(SEARCH, params))
        new = [c for c in cards if c["job_id"] not in jobs]
        for c in new:
            jobs[c["job_id"]] = c
        if len(cards) < PER_PAGE or not new:
            break  # last page
        runtime.wait(1)
    return list(jobs.values())


def parse_job(markup: str) -> dict:
    """Title, company, location, description and how to apply, from a public job page.
    apply_type: 'easy' (Easy Apply on LinkedIn), 'external' (company site) or 'closed'."""
    if "No longer accepting applications" in markup:
        apply_type = "closed"
    elif "public_jobs_apply-link-onsite" in markup:
        apply_type = "easy"
    elif "public_jobs_apply-link-offsite" in markup:
        apply_type = "external"
    else:
        apply_type = "closed"  # no apply button at all
    m = re.search(r'class="show-more-less-html__markup[^"]*"[^>]*>(.*?)</div>', markup, re.S)
    description = _text(m.group(1)) if m else _first(markup, "description__text")
    return {"title": _first(markup, "top-card-layout__title"), "company": _first(markup, "topcard__org-name-link"),
            "location": _first(markup, "topcard__flavor--bullet"), "description": description[:8000],
            "apply_type": apply_type, "external_url": ""}


def company_website(job_id: str) -> str | None:
    """The company's own website, from its public LinkedIn page (linked from the public job page)."""
    try:
        job = _get(POSTING.format(job_id))
        m = re.search(r'href="(https?://[^"]+/company/[^"?]+)', job)  # e.g. https://in.linkedin.com/company/acme
        if not m:
            return None
        page = _get(m.group(1))
        w = re.search(r'<a[^>]*data-tracking-control-name="about_website"[^>]*>', page)
        href = re.search(r'href="([^"]+)"', w.group(0)) if w else None
        if not href:
            return None
        url = linkedin.unwrap_redirect(html.unescape(href.group(1))).strip()
        return url if url.startswith("http") and "linkedin.com" not in url else None
    except Exception:
        return None


def get_job(job_id: str) -> dict:
    markup = _get(POSTING.format(job_id))
    info = parse_job(markup) if markup else {"title": "", "company": "", "location": "", "description": "",
                                             "apply_type": "closed", "external_url": ""}
    info["job_id"] = job_id
    info["url"] = linkedin.job_url(job_id)
    return info
