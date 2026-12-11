"""LinkedIn job search filters and job links.

Searching and reading job details need no sign-in (see linkedin_public); Easy Apply runs in the user's own
Chrome through the AutoApply extension (see remote_agent)."""
from urllib.parse import parse_qs, urlparse

from jobbot.core.config import WORK_TYPES

GEO_IDS = {"india": "102713980", "worldwide": "92000000"}
# Names people use for "anywhere": LinkedIn only understands "Worldwide".
WORLDWIDE = {"worldwide", "global", "globally", "anywhere", "international", "world", "any", "everywhere", "earth"}


def search_location(name: str) -> str:
    return "Worldwide" if name.strip().lower() in WORLDWIDE else name.strip()


def search_params(role, location, start: int = 0, hours: float | None = None, easy_only: bool = False) -> dict:
    """LinkedIn's job search filters for one role and location (sent to the public search as query parameters).
    easy_only: LinkedIn's own "Easy Apply" filter."""
    place = search_location(location.name)
    params = {
        "keywords": " OR ".join(f'"{t}"' for t in role.titles),
        "location": place,
        "f_TPR": f"r{round((hours or role.posted_within_hours) * 3600)}",
        "f_JT": ",".join(role.linkedin_job_type_codes()),
        "f_E": ",".join(role.linkedin_experience_codes()),
        "f_WT": ",".join(WORK_TYPES[w] for w in location.work_types),
        "sortBy": "DD",
    }
    geo = GEO_IDS.get(place.lower())
    if geo:
        params["geoId"] = geo
    if getattr(location, "distance_miles", 0):  # a city search, widened to the radius chosen
        params["distance"] = str(location.distance_miles)
    if start:
        params["start"] = start
    if easy_only:
        params["f_AL"] = "true"
    return params


def unwrap_redirect(url: str) -> str:
    """https://www.linkedin.com/safety/go/?url=<real url> (or /redir/redirect?url=)  ->  <real url>"""
    if url and ("linkedin.com/safety/go" in url or "linkedin.com/redir/redirect" in url):
        real = parse_qs(urlparse(url).query).get("url", [""])[0]
        return real or url
    return url


def job_url(job_id: str) -> str:
    return f"https://www.linkedin.com/jobs/view/{job_id}/"
