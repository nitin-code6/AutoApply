"""Hunter.io: emails published on the web for a company, and verification before sending.

Free plan: about 50 searches + 100 verifications a month (see account()). Used only for good matches,
after the free sources found nothing. Set HUNTER_API_KEY on the Setup page.
"""

import requests

from jobbot.core import config

API = "https://api.hunter.io/v2"


class HunterError(Exception):
    pass


def enabled() -> bool:
    return bool(config.secret("HUNTER_API_KEY"))


def _get(path: str, **params) -> dict:
    key = config.secret("HUNTER_API_KEY")
    if not key:
        raise HunterError("Hunter API key is not set (Setup page)")
    r = requests.get(f"{API}/{path}", params={**params, "api_key": key}, timeout=40)
    if r.status_code == 429:
        raise HunterError("Hunter monthly limit reached")
    if r.status_code >= 400:
        errs = r.json().get("errors", [{}]) if r.headers.get("content-type", "").startswith("application/json") else [{}]
        raise HunterError(f"Hunter {r.status_code}: {errs[0].get('details') or r.text[:150]}")
    return r.json().get("data", {})


def account() -> dict:
    """{'searches': {'used': n, 'available': n}, 'verifications': {...}, 'reset_date': ...} (free to call)."""
    d = _get("account")
    req = d.get("requests", {})
    return {"plan": d.get("plan_name"), "reset_date": d.get("reset_date"),
            "searches": req.get("searches", {}), "verifications": req.get("verifications", {})}


def searches_left() -> int:
    s = account()["searches"]
    return int(s.get("available", 0)) - int(s.get("used", 0))


def find_person(domain: str, full_name: str) -> dict | None:
    """The most likely email of one person at a company. {'email', 'score', 'position'} or None."""
    parts = [p for p in (full_name or "").replace(".", " ").split() if p]
    if len(parts) < 2 or len(parts[-1]) < 2:  # Hunter needs a real last name, not an initial
        return None
    d = _get("email-finder", domain=domain, first_name=parts[0], last_name=parts[-1])
    if not d.get("email"):
        return None
    return {"email": d["email"].lower(), "score": d.get("score") or 0, "position": d.get("position") or "",
            "name": " ".join(filter(None, [d.get("first_name"), d.get("last_name")])) or full_name}


def hr_emails(domain: str, limit: int = 10) -> list[dict]:
    """Recruiting / HR emails Hunter has seen published for a domain, best first."""
    d = _get("domain-search", domain=domain, department="hr", limit=limit)
    found = []
    for e in d.get("emails", []):
        if not e.get("value"):
            continue
        found.append({"email": e["value"].lower(), "score": e.get("confidence") or 0,
                      "position": e.get("position") or "", "type": e.get("type"),
                      "name": " ".join(filter(None, [e.get("first_name"), e.get("last_name")]))})
    recruiting = ("recruit", "talent", "acquisition", "hiring", "hr", "human resources", "people")
    found.sort(key=lambda e: (not any(w in e["position"].lower() for w in recruiting), -e["score"]))
    return found


LEADER_WORDS = ("founder", "ceo", "cto", "chief", "head", "director", "vp", "engineering manager", "hiring")


def leaders(domain: str, limit: int = 10) -> list[dict]:
    """Founders / leads with a known email; at small companies they usually do the hiring."""
    d = _get("domain-search", domain=domain, type="personal", seniority="executive,senior", limit=limit)
    found = []
    for e in d.get("emails", []):
        position = (e.get("position") or "").lower()
        if e.get("value") and any(w in position for w in LEADER_WORDS):
            found.append({"email": e["value"].lower(), "score": e.get("confidence") or 0,
                          "position": e.get("position") or "",
                          "name": " ".join(filter(None, [e.get("first_name"), e.get("last_name")]))})
    found.sort(key=lambda e: (not any(w in e["position"].lower() for w in ("founder", "cto", "engineering")), -e["score"]))
    return found


def verify(email: str) -> str:
    """'valid' | 'accept_all' | 'invalid' | 'unknown' | ... (uses one verification)."""
    return _get("email-verifier", email=email).get("status") or "unknown"
