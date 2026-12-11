"""The job-hunting pipeline: discover (search + score) and apply. Used by the CLI and the web app."""
import traceback
from datetime import datetime, timedelta

from jobbot.core import places
from jobbot.core import config
from jobbot.core import db
from jobbot.automation import linkedin, linkedin_public
from jobbot.ai import llm
from jobbot.integrations import notify
from jobbot.ai import resume_parser
from jobbot.core import runtime
from jobbot.ai import scorer
from jobbot.ai.unpaid import unpaid_reason
from jobbot.automation.browser import pause

def blocklist_path():
    return config.workspace() / "blocklist.txt"


def status_after_scoring(apply_type: str, too_senior: bool, settings: dict, score: int = 100) -> str:
    """filtered (too senior or a poor match: hidden), manual (company-site job you apply to yourself) or
    scored (the bot applies)."""
    if too_senior or score < settings.get("min_match_score", 65):
        return "filtered"
    if settings.get("easy_apply_only", True) and apply_type != "easy":
        return "manual"
    return "scored"


def candidate_note(roles) -> str:
    """One line about the candidate's experience, so the scorer can judge seniority."""
    profile = config.load_profile()
    years = profile.get("total_years_experience", 0)
    edu = next((e for e in profile.get("education", []) if e.get("currently_studying")), None)
    student = (f"currently a student ({edu.get('degree', '')} in {edu.get('field', '')}, graduating "
               f"{edu.get('end', '')}), " if edu else "")
    max_years = max((r.max_years for r in roles), default=1)
    return (f"{student}{years} years of full-time experience; looking for internships and roles needing "
            f"at most {max_years} year(s) of experience.")


WIDER_HOURS = 7 * 24  # a search that finds nothing is retried once over the last week
# LinkedIn ignores "newest first" in its public search, so every run asks for the last hour, then the last day, and only
# then the period chosen on Resumes & roles. It stops widening once there are enough new jobs to open.
FRESH_WINDOWS = (1, 24)
REFUSED_WAIT = 60  # seconds before a search or job LinkedIn refused ("slow down") is tried once more
HOURLY_OPEN = 15  # an hourly check opens at most this many new jobs (each one also costs an AI check)
DEEP_PAGES = 6  # when no new Easy Apply job turns up, Easy Apply results are read this many pages deep


def _search(role, loc, pages: int, easy_ids: set, hours: float | None = None) -> list[dict]:
    """Easy Apply jobs first (LinkedIn's own filter, so the extension only gets jobs it can apply to), then every
    job (company-site matches for the Apply yourself list)."""
    easy = linkedin_public.search(role, loc, max_pages=pages, hours=hours, easy_only=True)
    easy_ids.update(c["job_id"] for c in easy)
    seen = {c["job_id"] for c in easy}
    rest = [c for c in linkedin_public.search(role, loc, max_pages=pages, hours=hours) if c["job_id"] not in seen]
    return easy + rest


def first_fit(roles, finder, check):
    """The resume that keeps a job: the one whose search found it when its own rules allow it, otherwise another
    active resume whose rules do (two resumes with similar titles find the same jobs; the first to search must not
    decide alone). Returns (role, reason); reason is set only when every resume's rules leave the job out."""
    first_reason = None
    for role in [finder] + [r for r in roles if r is not finder]:
        reason = check(role)
        if not reason:
            return role, None
        first_reason = first_reason or reason
    return finder, first_reason


def resume_for(roles, best_resume: str, finder_name: str, years: float):
    """The resume to apply with after scoring: the AI's best pick when its years limit allows the job, else the
    resume that found it, else any active resume that allows it. None: the job is too senior for every resume."""
    by_resume = {r.resume: r for r in roles}
    by_name = {r.name: r for r in roles}
    for role in [by_resume.get(best_resume), by_name.get(finder_name), *roles]:
        if role is not None and (years or 0) <= role.max_years:
            return role
    return None


def apply_score(conn, row, res: dict, roles, settings: dict):
    """Saves the AI's verdict on one job: score, years, the resume to send (see resume_for) and its status."""
    years = res.get("required_years") or 0
    score = int(res.get("match_score", 0))
    use = resume_for(roles, res.get("best_resume") or row["resume"], row["role"], years)
    db.update(conn, row["job_id"], score=score, required_years=years, reason=res.get("reason", ""),
              resume=use.resume if use else res.get("best_resume", row["resume"]),
              role=use.name if use else row["role"],
              status=status_after_scoring(row["apply_type"], use is None, settings, score))


# Jobs still waiting (not applied to) that a changed place list can take out of the queue.
WAITING = ("scored", "manual", "reserve", "needs_answer", "needs_human", "failed")


def drop_outside_places(conn, roles) -> int:
    """After a resume's settings change, waiting jobs that no longer fit are taken out of the queue, so they are
    never applied to: outside every place it searches now (Worldwide removed, for example), or asking for more
    years than it allows now. A job stays when the place that found it is still there, or its location fits."""
    by_name = {r.name: [l.name for l in r.locations] for r in roles}
    max_years = {r.name: r.max_years for r in roles}
    # What each place looks like, learned from the jobs seen: those its own searches found, and older ones whose
    # location names it ("…, India").
    rows = conn.execute("SELECT found_in, location FROM jobs WHERE COALESCE(location, '') <> ''").fetchall()
    names_all = {n for names in by_name.values() for n in names}
    known = places.learn([(r["found_in"], r["location"]) for r in rows]
                         + [(n, r["location"]) for r in rows for n in names_all
                            if places.words(n) & places.words(r["location"])])
    marks = ",".join("?" for _ in WAITING)
    dropped = 0
    for row in conn.execute(f"SELECT job_id, role, location, found_in, required_years FROM jobs WHERE status IN ({marks}) "
                            "AND COALESCE(priority, 0) = 0",  # jobs you chose yourself (Apply anyway, Apply next) stay
                            WAITING).fetchall():
        names = by_name.get(row["role"])
        if not names:
            continue  # its resume is gone or switched off: not this check's business
        if (row["required_years"] or 0) > max_years[row["role"]]:
            db.update(conn, row["job_id"], status="filtered", reason=f"asks for {row['required_years']:g}+ years; "
                      f"this resume is set to at most {max_years[row['role']]}")
            dropped += 1
            continue
        # any switched-on resume's places count: a job found by one resume may go out with another (first_fit)
        if row["found_in"] and row["found_in"].lower() in {n.lower() for n in names_all}:
            continue
        if places.fits(row["location"] or "", sorted(names_all), known):
            continue
        db.update(conn, row["job_id"], status="filtered",
                  reason=f"outside the places you search now ({row['location'] or 'unknown place'})")
        dropped += 1
    if dropped:
        print(f"{dropped} waiting job(s) no longer fit your resume settings; they were taken out of the queue.")
    return dropped


def unpaid(row, settings: dict) -> str | None:
    """Why an unpaid job is left out, None for a paid one, when unpaid jobs are wanted, or when you chose it yourself."""
    if not config.skip_unpaid(settings) or (row["reason"] or "").startswith(db.CHOSEN_UNPAID):
        return None
    return unpaid_reason(row["title"], row["description"])


def drop_unpaid(conn, settings: dict) -> int:
    """Waiting jobs whose post says they are unpaid leave the queue (they show under "Not a match")."""
    if not config.skip_unpaid(settings):
        return 0
    dropped = 0
    for row in conn.execute(f"SELECT job_id, title, description, reason FROM jobs WHERE status IN ({','.join('?' * len(WAITING))}) "
                            "AND COALESCE(priority, 0) = 0", WAITING).fetchall():
        why = unpaid(row, settings)
        if why:
            db.update(conn, row["job_id"], status="filtered", reason=why)
            dropped += 1
    if dropped:
        print(f"{dropped} unpaid {'job was' if dropped == 1 else 'jobs were'} taken out of the queue "
              "(Jobs > Show: Not a match; Apply anyway puts one back).")
    return dropped


def _missed_file():
    """The time from which an hourly check could not search: the next one starts there."""
    return config.DATA_DIR / "hourly_missed.txt"


def _look_back_later(fresh_hours: float):
    """Notes that part of this hourly check was refused: the next one covers its time too."""
    since = datetime.now() - timedelta(hours=fresh_hours)
    _missed_file().write_text(since.isoformat(timespec="seconds"), encoding="utf-8")


def age_text(posted_at: str | None) -> str:
    """", posted 12 minutes ago" for the Activity log; empty when LinkedIn did not say."""
    if not posted_at:
        return ""
    minutes = max(0, round((datetime.now() - datetime.fromisoformat(posted_at)).total_seconds() / 60))
    n, unit = (minutes, "minute") if minutes < 60 else (minutes // 60, "hour") if minutes < 1440 else (minutes // 1440, "day")
    return f", posted {n} {unit}{'' if n == 1 else 's'} ago" if n else ", posted just now"


def discover(conn, settings, fresh_hours: float | None = None) -> int:
    """Searches, filters and scores, with LinkedIn's public job search (no sign-in needed). Easy Apply matches wait on
    the Easy Apply tab for the bot; company-site matches go on your Apply yourself list.
    fresh_hours: an hourly check, which looks only at jobs posted in that many hours and opens a few of them."""
    roles = config.load_roles()
    index = resume_parser.build_index()
    blocklist = scorer.load_blocklist(blocklist_path())
    roles_by_name = {r.name: r for r in roles}
    drop_outside_places(conn, roles)
    drop_unpaid(conn, settings)

    # Enough jobs for today's goal: the bot's Easy Apply limit plus N company-site jobs for each of them.
    cap = config.daily_cap(settings)
    ratio = int(settings.get("site_jobs_per_easy", 3))
    goal = cap * (1 + ratio)
    pages = int(settings.get("search_pages_per_query") or 1)
    if goal >= 30:
        pages = max(pages, 2)  # more result pages per search when many matches are wanted
    # Open about 1.5x the goal (some turn out closed, too senior or weak matches), within sensible bounds.
    limit = max(int(settings.get("max_new_jobs_per_run", 40)), min(150, round(goal * 1.5)))
    if fresh_hours:
        limit = min(limit, HOURLY_OPEN)
    candidates = {}
    refused = []  # searches LinkedIn refused or that did not get through: tried once more at the end
    easy_ids: set[str] = set()  # found with LinkedIn's Easy Apply filter
    listed = 0

    def add(cards, role, loc):
        """Jobs not seen before become candidates to open; titles filtered out are saved as filtered."""
        for card in cards:
            jid = card["job_id"]
            if jid in candidates or db.exists(conn, jid):
                continue
            keep, reason = (first_fit(roles, role, lambda r: scorer.prefilter(card["title"], card["company"], r, blocklist))
                            if card["title"] else (role, None))
            if reason:
                db.insert(conn, job_id=jid, url=linkedin.job_url(jid), title=card["title"],
                          company=card["company"], location=card["location"], role=role.name,
                          status="filtered", reason=reason)
                continue
            candidates[jid] = (keep, card, loc.name)

    def look(role, loc, hours, again=False):
        """One search. hours=None: the period chosen on Resumes & roles. again: the second try of a failed one."""
        nonlocal listed
        runtime.check_stop()
        within = "" if hours is None else ", last hour" if hours == 1 else f", last {round(hours * 60)} minutes" if hours < 2 \
            else f", last {round(hours)} hours"
        print(f"Searching [{role.name}] in {loc.name} ({'/'.join(loc.work_types)}{within}) ...")
        try:
            if hours is not None:
                cards = _search(role, loc, 1, easy_ids, hours=hours)
            else:
                cards = _search(role, loc, pages, easy_ids)
                if not cards and role.posted_within_hours < WIDER_HOURS:
                    print(f"  nothing in the last {role.posted_within_hours} hours; looking at the last 7 days ...")
                    cards = _search(role, loc, pages, easy_ids, hours=WIDER_HOURS)
        except Exception as e:
            refused.append((role, loc, hours))
            print(f"  search failed: {str(e)[:120]}" + ("" if again else "; it is tried again in a moment"))
            return
        listed += len(cards)
        print(f"  {len(cards)} jobs listed ({sum(c['job_id'] in easy_ids for c in cards)} with Easy Apply)")
        add(cards, role, loc)
        pause(1, 2)

    def enough() -> bool:
        return len(candidates) >= limit and sum(jid in easy_ids for jid in candidates) >= min(limit, cap * 2)

    for hours in ((fresh_hours,) if fresh_hours else (*FRESH_WINDOWS, None)):
        if enough():
            print("Enough new jobs already; older posts are left for a later run.")
            break
        for role in roles:
            if not fresh_hours and hours is not None and hours >= role.posted_within_hours:
                continue  # the period chosen is this short already
            for loc in role.locations:
                look(role, loc, hours)

    if refused:
        runtime.wait(REFUSED_WAIT)
        retry, refused[:] = list(refused), []
        for n, (role, loc, hours) in enumerate(retry):
            look(role, loc, hours, again=True)
            if refused:  # still refusing: asking for the rest now would only make it worse
                refused.extend(retry[n + 1:])
                break
        if refused and fresh_hours:  # the next hourly check looks back over this time too
            _look_back_later(fresh_hours)

    # Every Easy Apply job on the first pages was seen before (the bot's queue would run dry): read further into
    # the Easy Apply results, from the page the first look stopped at.
    if not fresh_hours and pages < DEEP_PAGES and not any(jid in easy_ids for jid in candidates):
        print(f"\nNo new Easy Apply jobs on the first {pages} page(s); looking up to {DEEP_PAGES} pages deep ...")
        for role in roles:
            for loc in role.locations:
                runtime.check_stop()
                try:
                    cards = linkedin_public.search(role, loc, max_pages=DEEP_PAGES, easy_only=True, first_page=pages)
                except Exception as e:
                    print(f"  [{role.name}] {loc.name}: search failed: {e}")
                    continue
                easy_ids.update(c["job_id"] for c in cards)
                listed += len(cards)
                before = len(candidates)
                add(cards, role, loc)
                print(f"  [{role.name}] {loc.name}: {len(cards)} more Easy Apply jobs, {len(candidates) - before} new")
                pause(1, 2)

    if not listed and not fresh_hours:
        print("\nNo jobs were listed for any search. Check on Resumes & roles: job titles (common titles find more), "
              "locations (for example India, Bengaluru or Worldwide) and job types. Fresh postings appear daily, so a "
              "later run can find more.")
    print(f"\n{len(candidates)} new jobs to open (max {limit}) ...")
    opened = 0
    items = sorted(candidates.items(), key=lambda x: x[1][1].get("posted_at") or "", reverse=True)  # newest posts first
    easy = [x for x in items if x[0] in easy_ids]
    site = [x for x in items if x[0] not in easy_ids]
    first_easy = easy[:max(cap * 2, limit - len(site))]  # enough Easy Apply jobs for today, then company sites
    waited = False  # one long wait per run: when LinkedIn refuses every job, waiting for each would take an hour
    for jid, (role, card, found_in) in (first_easy + site + easy[len(first_easy):])[:limit]:
        runtime.check_stop()
        try:
            try:
                info = linkedin_public.get_job(jid)
            except linkedin_public.Refused:
                if waited:
                    raise
                waited = True
                runtime.wait(REFUSED_WAIT)
                info = linkedin_public.get_job(jid)
        except Exception as e:
            print(f"  {jid}: could not open ({e})")
            if fresh_hours and isinstance(e, linkedin_public.Refused):
                _look_back_later(fresh_hours)
            continue
        opened += 1
        if jid in easy_ids and info["apply_type"] == "external":
            info["apply_type"] = "easy"  # LinkedIn's own Easy Apply filter listed it
        status, reason = "new", None
        if info["apply_type"] in ("closed", "already_applied"):
            status, reason = "closed", info["apply_type"]
        else:
            role, reason = first_fit(roles, role, lambda r: scorer.prefilter(info["title"], info["company"], r, blocklist)
                                     or scorer.years_filter(info["description"], r, info["title"]))
            if not reason and config.skip_unpaid(settings):
                reason = unpaid_reason(info["title"] or card["title"], info["description"])
            if reason:
                status = "filtered"
            elif db.is_duplicate(conn, jid, info["company"], info["title"]):
                status, reason = "duplicate", "same company and title already seen"
        info["title"] = info["title"] or card["title"]        # the search card has them when the job page
        info["company"] = info["company"] or card["company"]  # shows the company without a link
        db.insert(conn, job_id=jid, url=info["url"], title=info["title"], company=info["company"],
                  location=info["location"], role=role.name, resume=role.resume,
                  description=info["description"], apply_type=info["apply_type"],
                  external_url=info["external_url"], status=status, reason=reason, found_in=found_in,
                  posted_at=card.get("posted_at"))
        print(f"  {status:9} {info['title'][:50]} @ {info['company'][:30]} ({info['apply_type']}{age_text(card.get('posted_at'))}) {reason or ''}")
        pause(0.5, 1.5)

    new_rows = conn.execute("SELECT * FROM jobs WHERE status='new'").fetchall()
    if new_rows:
        print(f"\nScoring {len(new_rows)} jobs with the LLM ...")
        allowed = [r.resume for r in roles]
        results = scorer.score_jobs([dict(r) for r in new_rows], index, allowed, candidate_note(roles))
        for row in new_rows:
            res = results.get(row["job_id"])
            if res:
                apply_score(conn, row, res, roles, settings)
    drop_outside_places(conn, roles)  # again, with what this search taught about each place
    quota = db.list_site_jobs(conn, int(settings.get("site_jobs_per_easy", 3)), config.daily_cap(settings))
    if quota["added"] or quota["reserve"]:
        print(f"Company-site jobs: {quota['added']} added to 'Apply yourself' "
              f"({quota['listed_today']}/{quota['target'] or 'no limit'} today), {quota['reserve']} kept as more matches")
    return opened


def rescore(conn) -> dict:
    """Re-applies the filters and AI scoring to jobs not applied to yet (after changing roles or filters)."""
    roles = config.load_roles()
    roles_by_name = {r.name: r for r in roles}
    blocklist = scorer.load_blocklist(blocklist_path())
    settings = config.load_settings()
    rows = conn.execute("SELECT * FROM jobs WHERE status IN ('scored','new')").fetchall()
    filtered = 0
    for row in rows:
        role = roles_by_name.get(row["role"])
        if role is None:
            continue
        _, reason = first_fit(roles, role, lambda r: scorer.prefilter(row["title"], row["company"], r, blocklist)
                              or scorer.years_filter(row["description"], r))
        reason = reason or unpaid(row, settings)
        if reason:
            db.update(conn, row["job_id"], status="filtered", reason=reason)
            filtered += 1
        else:
            db.update(conn, row["job_id"], status="new")
    remaining = conn.execute("SELECT * FROM jobs WHERE status='new'").fetchall()
    index = resume_parser.load_index()
    results = scorer.score_jobs([dict(r) for r in remaining], index, [r.resume for r in roles], candidate_note(roles))
    for row in remaining:
        res = results.get(row["job_id"])
        if not res:
            db.update(conn, row["job_id"], status="scored")  # keep the old score if the AI call failed
            continue
        apply_score(conn, row, res, roles, config.load_settings())
    return {"checked": len(rows), "filtered_by_rules": filtered, "rescored": len(remaining)}


def pick_jobs(jobs, cap: int, resume_limits: dict, used: dict) -> list:
    """Best jobs first, at most `cap` in all and at most resume_limits[resume] per resume today
    (`used` = applications already sent with each resume today)."""
    picked, planned = [], dict(used)
    for job in jobs:
        limit = resume_limits.get(job["resume"])
        if limit is not None and planned.get(job["resume"], 0) >= limit:
            continue
        planned[job["resume"]] = planned.get(job["resume"], 0) + 1
        picked.append(job)
        if len(picked) >= cap:
            break
    return picked


def run(do_discover: bool, do_apply: bool, limit: int | None = None, fresh_hours: float | None = None):
    number = runtime.begin_run()  # this is now the user's run: any older one still going ends
    run_token = runtime.in_run.set(True)  # Stop ends this run, even in the middle of a wait
    try:
        return _run_hourly(fresh_hours) if fresh_hours else _run(do_discover, do_apply, limit)
    finally:
        runtime.in_run.reset(run_token)
        runtime.run_number.reset(number)


def _run_hourly(hours: float):
    """The hourly check: new posts only. It writes to the Activity log but sends no alert (it would be one an hour)."""
    settings = config.load_settings()
    conn = db.connect()
    opened = 0
    try:
        before = db.counts(conn)
        opened = discover(conn, settings, fresh_hours=hours)
        after = db.counts(conn)
        easy, site = (max(0, after.get(k, 0) - before.get(k, 0)) for k in ("scored", "manual"))
        print(f"Hourly check finished: {opened} new jobs opened, {easy} good Easy Apply matches, {site} on company sites.")
        if config.auto_apply(settings):
            from jobbot.api.routes import extension
            from jobbot.core import accounts
            user = accounts.current_user.get()
            if user is not None:
                extension.look_now(user.id)  # it starts on its next check-in, if jobs wait and today's limit allows
    except runtime.StopRequested:
        print("Stopped.")
    except llm.QuotaExhausted as e:
        print(f"Hourly check paused: {e}. The jobs it found are scored by a later check.")
    except Exception as e:
        traceback.print_exc()
        print(f"Hourly check failed: {type(e).__name__}: {e}")
    finally:
        conn.close()
    return {"opened": opened}


def _run(do_discover: bool, do_apply: bool, limit: int | None = None):
    settings = config.load_settings()
    config.load_roles()  # fail fast on config errors
    conn = db.connect()
    opened = 0
    try:
        if do_discover:
            opened = discover(conn, settings)
        if do_apply and not config.auto_apply(settings):
            print("Apply automatically is off: the Easy Apply jobs found wait on the Jobs page for you to apply or remove.")
        elif do_apply:  # Easy Apply runs in the user's own Chrome, through the AutoApply extension
            from jobbot.api.routes import extension
            from jobbot.core import accounts
            user = accounts.current_user.get()
            if extension.connected() and user is not None:
                extension.request_start(user.id)  # the extension starts applying on its next check-in
                print("Easy Apply now continues in your Chrome: the AutoApply extension starts within a minute.")
            else:
                print("Connect the AutoApply Chrome extension on Setup to Easy Apply; the waiting jobs are kept for it.")
    except runtime.StopRequested:
        print("Stopped.")
    except llm.QuotaExhausted as e:
        when = "on the next run, in a few minutes or at the next scheduled time" if isinstance(e, llm.Busy) \
            else "tomorrow when the free quota resets"
        notify.alert(f"Run paused: {e}. It continues {when}.")
    except Exception as e:
        traceback.print_exc()
        notify.alert(f"Run crashed: {type(e).__name__}: {e}")
    # Applying happens in the extension, after this run: the numbers below are the jobs' states right now.
    counts = db.counts(conn)
    msg = (f"AutoApply run finished.\nNew jobs opened: {opened}\n"
           f"Needs you: {counts.get('needs_human', 0)} | "
           f"Waiting for your answer: {counts.get('needs_answer', 0)} | Failed: {counts.get('failed', 0)}\n"
           f"Applied today by the bot: {db.applied_today(conn, by='bot')}/{config.daily_cap(settings)} "
           f"(plus {db.applied_today(conn, by='you')} by you)\n"
           f"Waiting to apply: {counts.get('scored', 0)}")
    top = db.top(conn, 3, status="scored")
    if top:
        msg += "\nNext up: " + "; ".join(f"{r['title'][:35]} @ {r['company'][:20]} ({r['score']})" for r in top)
    notify.alert(msg)
    return {"opened": opened}
