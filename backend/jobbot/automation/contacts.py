"""Finds HR / recruiter contact details for a job from public sources, best sources first.

  1. the job description            ("send your CV to hr@...", "call / WhatsApp 98xxxxxxxx")
  2. the job poster's profile       (About section and the "Contact info" panel)
  3. the job poster's recent posts  (recruiters often post "hiring ... mail me at ...")
  4. the company's website          (careers@ / hr@ / talent@ on its careers and contact pages)

Addresses are never guessed. The candidate's own email and phone are always excluded.
"""
import re
from urllib.parse import urljoin, urlparse

from jobbot.automation import linkedin
from jobbot.core import config

EMAIL_RX = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
BAD_EMAIL = ("noreply", "no-reply", "donotreply", "do-not-reply", "example.", "sentry", "linkedin.com", "privacy",
             "unsubscribe", "support@", "sales@", "press@", "media@", "investor", "legal@", "abuse@", "webmaster",
             "wixpress", "domain.com", "email.com", "yourname", "u003e")
BAD_TLD = ("png", "jpg", "jpeg", "gif", "svg", "webp", "css", "js")
# Job boards and platforms: their addresses reach the site, never the company hiring.
BOARD_DOMAINS = ("naukri", "indeed", "glassdoor", "foundit", "monsterindia", "shine", "internshala", "instahyre",
                 "cutshort", "wellfound", "angel", "timesjobs", "apna", "hirist", "iimjobs", "unstop", "workindia",
                 "freshersworld", "ziprecruiter", "simplyhired", "jooble", "talent", "hirect", "superset")
# Example addresses in templates and forms ("name@company.com", "you@domain.com").
PLACEHOLDER_LOCALS = ("name", "yourname", "your.name", "you", "user", "username", "someone", "email", "test",
                      "firstname", "first.last", "firstname.lastname", "abc", "xyz", "sample")
FREE_MAIL = ("gmail", "googlemail", "yahoo", "outlook", "hotmail", "live", "rediffmail", "icloud", "proton", "zoho")
PHONE_RX = re.compile(r"(?<![\w+])(\+?\d[\d\s().-]{8,16}\d)(?!\w)")
PHONE_HINTS = ("call", "contact", "whatsapp", "phone", "mobile", "mob", "reach", "ph:", "ph.", "tel", "dial", "text me")


def _own_details() -> tuple[set, set]:
    p = config.load_profile().get("personal", {})
    emails = {str(p.get("personal_email", "")).lower()}
    try:
        import os
        emails.add(config.secret("APPLY_EMAIL").lower())
    except Exception:
        pass
    phone = re.sub(r"\D", "", str(p.get("phone", "")))
    return {e for e in emails if e}, {phone[-10:]} if phone else set()


def emails_in(text: str) -> list[str]:
    own, _ = _own_details()
    found = []
    for e in EMAIL_RX.findall(text or ""):
        e = e.strip(".-").lower()
        local, domain = e.split("@", 1)
        if (e in own or e.rsplit(".", 1)[-1] in BAD_TLD or any(b in e for b in BAD_EMAIL)
                or e in found or len(e) > 60 or local in PLACEHOLDER_LOCALS or _base(domain) in BOARD_DOMAINS):
            continue
        found.append(e)
    return found


def phones_in(text: str) -> list[str]:
    """Phone numbers mentioned next to words like call / WhatsApp / contact, normalised to +<country><number>."""
    _, own = _own_details()
    found = []
    for m in PHONE_RX.finditer(text or ""):
        raw = m.group(1)
        digits = re.sub(r"\D", "", raw)
        window = text[max(0, m.start() - 60):m.start()].lower()
        if not (raw.startswith("+") or any(h in window for h in PHONE_HINTS)):
            continue
        if len(digits) == 10 and digits[0] in "6789":
            digits = "91" + digits  # Indian mobile without country code
        if not 11 <= len(digits) <= 13 or digits[-10:] in own or _not_a_person(digits):
            continue
        number = "+" + digits
        if number not in found:
            found.append(number)
    return found


def _not_a_person(digits: str) -> bool:
    """Toll-free lines (1800 / 1860, customer care) and made-up numbers (9999999999, 1234567890)."""
    last = digits[-10:]
    return (last.startswith(("1800", "1860")) or digits.startswith(("1800", "1860", "911800", "911860")) or len(set(last)) <= 2
            or last in "01234567890123" or last in "98765432109876")


def _base(host: str) -> str:
    """The name part of a domain: careers.acme.co.in -> acme, mail.acme-group.io -> acme-group."""
    labels = [x for x in (host or "").lower().removeprefix("www.").split(".") if x]
    if len(labels) >= 2:
        labels = labels[:-1]  # the top-level domain
        if len(labels) >= 2 and labels[-1] in ("co", "com", "org", "net", "ac", "gov", "edu", "in"):
            labels = labels[:-1]
    return labels[-1] if labels else ""


def same_site(email: str, website: str | None) -> bool:
    """True when the address is on the company website's own domain (any subdomain or country ending)."""
    if not website:
        return False
    return _base(email.split("@")[-1]) == _base(urlparse(website).netloc)


def _matches(email: str, name: str) -> bool:
    """True if the address looks like it belongs to this person (a name part of 3+ letters is in it)."""
    local = email.split("@")[0].lower()
    parts = [p for p in re.split(r"[^a-z]+", (name or "").lower()) if len(p) >= 3]
    return any(p in local for p in parts)


ROLE_WORDS = ("hr", "ta", "cv", "jobs", "job", "people", "resume", "resumes", "apply", "hire", "info", "contact",
              "hello", "office", "admin", "team")


def _is_role_address(email: str) -> bool:
    """careers@, hr.team@, talent-acquisition@ ... (whole words, so 'tejashree' is not 'hr')."""
    words = [w for w in re.split(r"[^a-z]+", email.split("@")[0].lower()) if w]
    return any(w in ROLE_WORDS or w.startswith(("recruit", "career", "talent", "hiring")) for w in words)


# Hiring inboxes (whole words or word starts in the part before @).
JOB_WORDS = ("hr", "ta", "cv", "cvs", "jobs", "job", "people", "resume", "resumes", "apply", "hire", "hiring")
JOB_STARTS = ("recruit", "career", "talent", "hiring", "staffing", "placement", "campus", "intern", "humanresource")
# General inboxes that are not about jobs: an application sent there is ignored or forwarded too late.
NOT_JOB_WORDS = ("info", "contact", "contactus", "hello", "hi", "office", "admin", "enquiry", "enquiries", "inquiry",
                 "inquiries", "help", "helpdesk", "support", "service", "services", "customer", "customers", "care",
                 "customercare", "feedback", "billing", "accounts", "accounting", "finance", "invoice", "invoices",
                 "marketing", "sales", "partners", "partner", "partnership", "partnerships", "business", "bd", "press",
                 "media", "pr", "events", "team", "mail", "general", "reception", "ops", "operations", "legal",
                 "compliance", "security", "it", "newsletter", "orders", "order", "shop", "store", "booking",
                 "bookings", "connect", "query", "queries", "grievance", "investors", "ir", "brand", "brands",
                 "creator", "creators", "influencer", "influencers", "collab", "collabs", "collaboration",
                 "collaborations", "sponsor", "sponsors", "sponsorship", "affiliate", "affiliates", "vendor", "vendors",
                 "procurement", "purchase", "tenders", "admissions", "admission", "donate", "community", "social",
                 "content", "editor", "editorial", "news", "blog", "advertise", "ads", "promotions", "growth")


def is_job_contact(email: str) -> bool:
    """True for a hiring inbox (hr@, careers@, talent.acquisition@ ...) or a person's own address; False for general
    inboxes such as info@, support@ or sales@, which are not read by anyone hiring."""
    words = [w for w in re.split(r"[^a-z]+", email.split("@")[0].lower()) if w]
    if any(w in JOB_WORDS or w.startswith(JOB_STARTS) for w in words):
        return True
    return not any(w in NOT_JOB_WORDS for w in words)


def _name_from_email(email: str) -> str:
    """'tejashree.patil@x.com' -> 'Tejashree Patil'; '' for role addresses like careers@ or hr.team@."""
    parts = [p for p in re.split(r"[._-]+", email.split("@")[0].lower()) if p.isalpha() and len(p) >= 3]
    if len(parts) < 2 or _is_role_address(email):
        return ""
    return " ".join(p.capitalize() for p in parts[:3])


def _text(page, url: str, selector: str = "main", wait: int = 3500) -> str:
    try:
        page.goto(url, wait_until="domcontentloaded")
        page.wait_for_timeout(wait)
        loc = page.locator(selector)
        return (loc.first.inner_text() if loc.count() else page.inner_text("body"))[:20000]
    except Exception as e:
        print(f"    could not read {url[:70]}: {e}")
        return ""


def _company_website(page, job_url: str) -> str | None:
    """The company's own website, from its LinkedIn page (About tab)."""
    try:
        page.goto(job_url, wait_until="domcontentloaded")
        page.wait_for_timeout(3000)
        href = page.evaluate("() => { const a = [...document.querySelectorAll('a[href*=\"/company/\"]')]"
                             ".find(a => a.innerText.trim()); return a ? a.href : null; }")
        if not href:
            return None
        slug = re.search(r"/company/([^/?#]+)", href)
        if not slug:
            return None
        page.goto(f"https://www.linkedin.com/company/{slug.group(1)}/about/", wait_until="domcontentloaded")
        page.wait_for_timeout(3500)
        # The Website link is wrapped in LinkedIn's "/safety/go/?url=..." redirect; its text is the real URL.
        href = page.evaluate("""() => {
          const links = [...document.querySelectorAll('main a[href]')];
          const byText = links.find(a => /^https?:\\/\\//.test(a.innerText.trim()));
          if (byText) return byText.href;
          const wrapped = links.find(a => a.href.includes('/safety/go/') || a.href.includes('/redir/redirect'));
          if (wrapped) return wrapped.href;
          const ext = links.map(a => a.href).find(h => /^https?:/.test(h) && !/linkedin\\.com|lnkd\\.in/.test(h));
          return ext || null; }""")
        if not href:
            return None
        url = linkedin.unwrap_redirect(href).strip()
        return url if url.startswith("http") else "https://" + url.lstrip("/")  # LinkedIn may list "www.x.com"
    except Exception as e:
        print(f"    company website lookup failed: {e}")
        return None


def _site_emails(page, website: str) -> list[str]:
    """Emails on the company's home, careers and contact pages (at most 4 pages)."""
    home = _text(page, website, "body", 3000)
    found = emails_in(home) + emails_in(" ".join(_mailtos(page)))
    try:
        links = page.evaluate("""() => [...document.querySelectorAll('a[href]')].map(a => [a.href, a.innerText.trim()])""")
    except Exception:
        links = []
    host = urlparse(website).netloc.replace("www.", "")
    pages = []
    for href, label in links:
        # web pages only: a "Contact" mailto: link's address is already in _mailtos, and it is not a page to open
        if not href.startswith(("http://", "https://")) or host not in href or href in pages:
            continue
        if re.search(r"career|jobs|join|work-with|contact|hiring|talent", href + " " + label, re.I):
            pages.append(href)
    for url in pages[:3]:
        found += emails_in(_text(page, urljoin(website, url), "body", 2500)) + emails_in(" ".join(_mailtos(page)))
    return list(dict.fromkeys(found))


def _mailtos(page) -> list[str]:
    try:
        return page.evaluate("() => [...document.querySelectorAll('a[href^=\"mailto:\"]')].map(a => a.href.slice(7).split('?')[0])")
    except Exception:
        return []


def _domain_words(website: str | None, company: str) -> set[str]:
    words = {w for w in re.split(r"[^a-z0-9]+", (company or "").lower()) if len(w) >= 4}
    if website:
        host = urlparse(website).netloc.lower().removeprefix("www.")
        words.add(host.split(".")[0])
    return words - {"technologies", "technology", "solutions", "private", "limited", "india", "group", "global"}


def _website(url) -> str | None:
    """The company website link the extension read (LinkedIn may wrap it in a redirect or drop the scheme)."""
    url = linkedin.unwrap_redirect(str(url or "")).strip()
    if not url or "linkedin.com" in url:
        return None
    return url if url.startswith("http") else "https://" + url.lstrip("/")


def _post_contacts(text: str, company: str, website: str | None) -> list[dict]:
    """Emails / phones in recent LinkedIn posts about the company hiring (posts by any of its recruiters).

    A post can mention several companies, so an address is kept only if its domain belongs to the company,
    or (for gmail-style addresses and phones) the company is named right before it.
    """
    if not company:
        return []
    words = _domain_words(website, company)
    low = text.lower()
    found = []
    for e in emails_in(text):
        domain = e.split("@")[1]
        near = low.rfind(company.lower(), 0, low.find(e)) if company else -1
        named_nearby = near != -1 and low.find(e) - near < 400
        if any(w in domain for w in words) or (named_nearby and domain.split(".")[0] in ("gmail", "outlook", "yahoo")):
            found.append({"kind": "email", "value": e, "name": _name_from_email(e)})
    for p in phones_in(text):
        digits = re.sub(r"\D", "", p)[-10:]
        at = next((m.start() for m in re.finditer(r"\d", low) if re.sub(r"\D", "", low[m.start():m.start() + 20])[:10] == digits), -1)
        if at != -1 and any(abs(m.start() - at) < 400 for m in re.finditer(re.escape(company.lower()), low)):
            found.append({"kind": "phone", "value": p})  # the company is named near the number, in the same post
    return found[:4]


def _hunter(website: str, poster_names: list[str]) -> list[dict]:
    """Hunter.io: the job poster's email by name, else the company's HR / recruiting emails; then verify."""
    from jobbot.integrations import hunter
    if not hunter.enabled():
        return []
    domain = urlparse(website).netloc.lower().removeprefix("www.")
    try:
        if hunter.searches_left() <= 0:
            print("    Hunter: no searches left this month")
            return []
        candidates = []
        for name in poster_names[:1]:
            person = hunter.find_person(domain, name)
            if person and person["score"] >= 70:
                candidates.append(person)
        if not candidates:
            candidates = [e for e in hunter.hr_emails(domain) if e["score"] >= 60][:2]
        if not candidates:  # small companies: the founders / engineering leads hire
            candidates = [e for e in hunter.leaders(domain) if e["score"] >= 70][:1]
        out = []
        for c in candidates[:2]:
            status = hunter.verify(c["email"])
            out.append({**c, "source": f"Hunter ({status}, {c['score']}% confidence)", "auto_send": status == "valid"})
            print(f"    Hunter: {c['email']} -> {status}")
        return out
    except hunter.HunterError as e:
        print(f"    Hunter: {e}")
        return []


def _company_domain(email: str, job: dict, seen: dict) -> bool:
    """The address is on a domain that belongs to the company (its name or its website)."""
    domain = email.split("@")[-1]
    return same_site(email, _website(seen.get("website"))) or any(w in domain for w in _domain_words(None, job.get("company", "")))


def find(page, job: dict, use_company_site: bool = True, use_post_search: bool = True,
         hunter_min_score: int | None = 80, linkedin_pages: dict | None = None) -> list[dict]:
    """Returns [{name, title, kind, value, source, auto_send}], best first.

    linkedin_pages is what the user's own Chrome (the AutoApply extension, signed in to LinkedIn) read after applying:
    {"team": [{name, title, profile, contact, about, posts}], "website": url, "posts": hiring-posts text}. This
    server never signs in to LinkedIn, so without it only the job post, the company site and Hunter.io are used.

    auto_send is True only for addresses that were published (job post, profiles, posts, company site) or that
    Hunter verified as valid; anything less certain is shown in the app but not emailed automatically.
    """
    out: list[dict] = []

    def add(kind, value, source, name="", title="", auto_send=True, url=""):
        if not any(c["kind"] == kind and c["value"] == value for c in out):
            out.append({"kind": kind, "value": value, "source": source, "name": name, "title": title,
                        "auto_send": auto_send, "url": url})

    def have_email() -> bool:
        return any(c["kind"] == "email" and c["auto_send"] for c in out)

    seen = linkedin_pages or {}
    job_url = linkedin.job_url(job["job_id"])
    desc = job.get("description") or ""
    for e in emails_in(desc):
        if is_job_contact(e):
            add("email", e, "job description", url=job.get("url") or job_url)
        else:
            print(f"    skipped {e}: a general inbox, not a hiring contact")
    for p in phones_in(desc):
        add("phone", p, "job description", url=job.get("url") or job_url)
    team = [p for p in (seen.get("team") or []) if isinstance(p, dict) and p.get("profile")]
    for person in team[:2]:
        name, title, profile = str(person.get("name", "")), str(person.get("title", "")), str(person["profile"]).rstrip("/")
        add("linkedin", profile, "job poster", name, title, url=profile)
        for source, key, page_url in (("poster's contact info", "contact", f"{profile}/overlay/contact-info/"),
                                      ("poster's profile", "about", profile),
                                      ("poster's posts", "posts", f"{profile}/recent-activity/all/")):
            text = str(person.get(key) or "")[:20000]
            for e in emails_in(text):
                # A profile page also shows other people's posts: only tie the email to the poster when the
                # address matches their name; otherwise use the name the address itself gives, if any.
                mine = _matches(e, name)
                if not is_job_contact(e) or (key == "posts" and not mine and not _company_domain(e, job, seen)):
                    continue  # a general inbox, or someone else's address in a post the poster shared
                owner, owner_title = (name, title) if mine else (_name_from_email(e), "")
                add("email", e, source, owner, owner_title, url=page_url)
            for p in phones_in(text):
                add("phone", p, source, name if source == "poster's contact info" else "", title, url=page_url)

    website = None
    if not have_email() and (use_company_site or hunter_min_score is not None):
        from jobbot.automation import linkedin_public
        website = (_website(seen.get("website")) or linkedin_public.company_website(job["job_id"])
                   or (_company_website(page, job_url) if page is not None else None))

    if use_post_search and not have_email():
        # Each post on its own (extension 1.0.2+), so a number is tied to the person who posted it and its link.
        posts = [p for p in (seen.get("post_list") or []) if isinstance(p, dict)]
        if not posts and seen.get("posts"):
            posts = [{"text": seen["posts"], "url": seen.get("posts_url", ""), "author": ""}]  # the search they were on
        for post in posts[:20]:
            for c in _post_contacts(str(post.get("text") or "")[:30000], job.get("company", ""), website):
                add(c["kind"], c["value"], "LinkedIn post", c.get("name") or str(post.get("author") or ""),
                    str(post.get("author_title") or ""), url=str(post.get("url") or ""))

    if use_company_site and website and not have_email():
        for e in _site_emails(page, website):
            # the site's own domain, or one named after the company (a site on wixsite.com, a careers platform)
            if not (same_site(e, website) or any(w in e.split("@")[-1] for w in _domain_words(None, job.get("company", "")))):
                print(f"    skipped {e}: not on the company's own domain ({urlparse(website).netloc})")
            elif is_job_contact(e):
                add("email", e, f"company website ({urlparse(website).netloc})", url=website)
            else:
                print(f"    skipped {e}: a general inbox, not a hiring contact")

    if (hunter_min_score is not None and website and not have_email()
            and (job.get("score") or 0) >= hunter_min_score):
        for c in _hunter(website, [p["name"] for p in team]):
            if is_job_contact(c["email"]):
                add("email", c["email"], c["source"], c["name"], c["position"], c["auto_send"])
            else:
                print(f"    skipped {c['email']}: a general inbox, not a hiring contact")

    # Best email first: from the recruiter > HR-sounding address > anything else.
    def rank(c):
        if c["kind"] != "email":
            return 9
        local = c["value"].split("@")[0]
        score = 0 if c["source"].startswith("poster") else 2
        if c["source"] == "job description":
            score = 1
        if not c.get("auto_send", True):
            score += 5  # unverified: never ahead of a verified / published address
        if _is_role_address(c["value"]) and local not in ("info", "contact", "hello", "office", "admin"):
            score -= 1
        if local in ("info", "contact", "hello", "office", "admin"):
            score += 2
        if _base(c["value"].split("@")[-1]) in FREE_MAIL and not c["source"].startswith("poster"):
            score += 1  # a free-mail address from a post or page: after the company's own addresses
        return score
    out.sort(key=rank)
    return out
