"""Starts runs automatically at the times each user set in Settings. Runs inside the server, so nobody has to
keep the site open; with "Start with Windows" on, the server itself starts when the PC signs in.

A time that was missed (PC asleep, server not running yet, or the browser busy with another account's run) is
caught up later the same day, within CATCH_UP. Each user's finished slots are kept in data/schedule_state.json,
so a restart never runs the same slot twice.
"""
import contextvars
import json
import os
import threading
import time
from datetime import datetime, timedelta

from jobbot.ai import replies
from jobbot.core import accounts, config, runtime, safekeep
from jobbot.integrations import gmail
from jobbot.api import readiness, state

CATCH_UP = timedelta(hours=6)
REPLY_EVERY = timedelta(hours=2)  # reply detection: how often Gmail is checked
_reply_running: set[int] = set()
CHECK_EVERY = 30  # seconds


def _state_file():
    return config.DATA_DIR / "schedule_state.json"


def _done_slots() -> set[str]:
    try:
        return set(json.loads(_state_file().read_text(encoding="utf-8")))
    except (FileNotFoundError, ValueError):
        return set()


def _mark_done(slot: str):
    keep = sorted(s for s in _done_slots() | {slot} if s >= (datetime.now() - timedelta(days=3)).strftime("%Y-%m-%d"))
    _state_file().parent.mkdir(parents=True, exist_ok=True)
    _state_file().write_text(json.dumps(keep), encoding="utf-8")


def due_slots(times: list[str], now: datetime, done: set[str]) -> list[str]:
    """Scheduled times that have passed (within CATCH_UP) and have not run yet, oldest first. Yesterday's count too,
    so a 23:50 run missed until just after midnight is still caught up."""
    due = []
    for t in times:
        try:
            clock = datetime.strptime(t.strip(), "%H:%M").time()
        except ValueError:
            continue
        for day in (now.date() - timedelta(days=1), now.date()):
            at = datetime.combine(day, clock)
            slot = f"{at:%Y-%m-%d %H:%M}"
            if at <= now <= at + CATCH_UP and slot not in done:
                due.append(slot)
    return sorted(due)


def cover_due_slots(user_id: int, slots: list[str] | None = None, why: str = "") -> list[str]:
    """Marks scheduled times that are due now as done without starting a run (the current user's workspace), and
    says so in that user's Activity log. slots=None: whatever is due right now."""
    if slots is None:
        try:
            sched = config.load_settings().get("schedule", {})
        except Exception:
            return []
        if not sched.get("enabled"):
            return []
        slots = due_slots(sched.get("times", []), datetime.now(), _done_slots())
    for slot in slots:
        _mark_done(slot)
    if slots and why:
        token = runtime.current_owner.set(user_id)
        try:
            print(f"[schedule] the {', '.join(s[-5:] for s in slots)} daily run is skipped: {why}.")
        finally:
            runtime.current_owner.reset(token)
    return slots


def _maybe_check_replies(user, settings: dict):
    """Reply detection, every REPLY_EVERY, in the background (it needs Gmail, not the browser)."""
    if not settings.get("reply_detection") or user.id in _reply_running or not gmail.can_read():
        return
    last = replies.last_state().get("last_checked")
    if last and datetime.now() - datetime.fromisoformat(last) < REPLY_EVERY:
        return
    _reply_running.add(user.id)
    ctx = contextvars.copy_context()  # carries this user's workspace into the thread

    def run():
        accounts.current_user.set(user)
        runtime.current_owner.set(user.id)
        try:
            r = replies.scan()
            if r["moved"]:
                print(f"[replies] {len(r['moved'])} tracker card(s) moved from email for {user.email}")
            from jobbot.automation import outreach
            try:
                outreach.check_bounces()  # an address that bounced gets no reminder
            except Exception as e:
                print(f"[replies] {user.email}: checking for bounced emails: {e}")
            outreach.send_follow_ups()  # after the scan: a reply it just found means no reminder
        except Exception as e:
            replies.mark_checked(error=str(e))  # wait for the next slot instead of retrying at once
            print(f"[replies] {user.email}: {e}")
        finally:
            _reply_running.discard(user.id)
    threading.Thread(target=ctx.run, args=(run,), daemon=True, name=f"replies-{user.id}").start()


def _collect_telegram_answers(user):
    """Answers to application questions replied on Telegram (checked every 30 seconds)."""
    from jobbot.integrations import telegram_questions
    token = runtime.current_owner.set(user.id)  # printed lines go to this user's Activity log
    try:
        telegram_questions.collect()
    except Exception as e:
        print(f"[telegram] {user.email}: {e}")
    finally:
        runtime.current_owner.reset(token)


def _check_users():
    now = datetime.now()
    # Hourly checks run one at a time: the account that has waited longest goes first, so each gets its turn even when
    # one round of everybody takes more than an hour.
    for user in sorted(accounts.all_users(), key=_last_hourly_check):
        if user.disabled:
            continue
        try:
            _check_user(user, now)
        except Exception as e:  # this account only: the others still get their runs
            print(f"[schedule] {user.email}: {e}")


_tidied: dict[int, str] = {}  # user id -> the day their old jobs were last moved to Removed


def _remove_stale_jobs(user, settings, now):
    """Once a day: jobs left waiting longer than the chosen days move to Removed, and their Activity log says so."""
    today = now.strftime("%Y-%m-%d")
    if _tidied.get(user.id) == today:
        return
    _tidied[user.id] = today
    days = config.stale_days(settings)
    if not days:
        return
    from jobbot.core import db
    conn = db.connect()
    try:
        moved = db.remove_stale(conn, days)
    finally:
        conn.close()
    if moved:
        token = runtime.current_owner.set(user.id)
        try:
            print(f"{moved} {'job' if moved == 1 else 'jobs'} found more than {days} days ago and not applied to moved to Removed "
                  "(Jobs > Show: Removed brings one back).")
        finally:
            runtime.current_owner.reset(token)


# ---------- hourly check for jobs just posted ----------

HOURLY_EVERY = timedelta(hours=1)
HOURLY_FROM, HOURLY_UNTIL = 8, 22   # o'clock: posts are rare at night, and the first check of the day looks back over it
HOURLY_OVERLAP = 10 / 60            # hours: LinkedIn lists a post a few minutes after its time


def _hourly_file():
    return config.DATA_DIR / "hourly_check.txt"


def _last_hourly_check(user) -> str:
    """When this account last had an hourly check, as sortable text; "" when never."""
    try:
        with config.using_workspace(user.workspace()):
            return _hourly_file().read_text(encoding="utf-8").strip()
    except Exception:  # never checked, or this account has a problem: it must not stop the others
        return ""


def hourly_window(now: datetime, last: datetime | None) -> float | None:
    """How many hours back the hourly check due now should look, None when none is due."""
    if not HOURLY_FROM <= now.hour < HOURLY_UNTIL:
        return None
    if last is None or last > now:
        return 1
    if now - last < HOURLY_EVERY:
        return None
    return min(24, (now - last).total_seconds() / 3600 + HOURLY_OVERLAP)


def _with_missed(hours: float, now: datetime) -> float:
    """Longer when LinkedIn refused a search of the last check: that time is searched again."""
    try:
        since = datetime.fromisoformat((config.DATA_DIR / "hourly_missed.txt").read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return hours
    return min(24, max(hours, (now - since).total_seconds() / 3600 + HOURLY_OVERLAP))


def _maybe_hourly_check(user, settings, now):
    """Starts the hourly check when it is due. One account at a time, so LinkedIn and the search slots stay free."""
    if not config.hourly_check(settings) or state.state_for(user.id)["running"]:
        return
    try:
        last = datetime.fromisoformat(_hourly_file().read_text(encoding="utf-8").strip())
    except (FileNotFoundError, ValueError):
        last = None
    hours = hourly_window(now, last)
    if not hours or state.any_running("hourly"):
        return
    hours = _with_missed(hours, now)
    if readiness.first_problem("run"):
        return  # Setup and Home already say what is missing; the check starts by itself once it is fixed
    missed = config.DATA_DIR / "hourly_missed.txt"
    note = missed.read_text(encoding="utf-8") if missed.exists() else None
    missed.unlink(missing_ok=True)  # before the run, which may write a new one
    if not state.start_run("hourly", user=user, fresh_hours=hours):
        if note is not None:  # it did not start: that time still has to be searched
            missed.write_text(note, encoding="utf-8")
    else:
        _hourly_file().parent.mkdir(parents=True, exist_ok=True)
        _hourly_file().write_text(now.isoformat(timespec="seconds"), encoding="utf-8")
        token = runtime.current_owner.set(user.id)
        try:
            print("Hourly check: looking for jobs posted since the last one.")
        finally:
            runtime.current_owner.reset(token)


def _check_user(user, now):
    with config.using_workspace(user.workspace()):
        try:
            settings = config.load_settings()
        except Exception:
            return
        try:
            _remove_stale_jobs(user, settings, now)
        except Exception as e:
            print(f"[schedule] {user.email}: tidying old jobs: {e}")
        _maybe_check_replies(user, settings)
        _collect_telegram_answers(user)
        _maybe_daily_run(user, settings, now)     # first: a daily run due now goes before an hourly check
        _maybe_hourly_check(user, settings, now)


def _maybe_daily_run(user, settings, now):
    sched = settings.get("schedule", {})
    if not sched.get("enabled"):
        return
    slots = due_slots(sched.get("times", []), now, _done_slots())
    if not slots:
        return
    if state.state_for(user.id)["running"] and state.state_for(user.id)["mode"] == "hourly":
        return  # an hourly check is small and does not replace the daily run: it starts right after
    if state.state_for(user.id)["running"]:
        # Their own run is going now: it does this time's work. Starting another one the moment it ends (or the
        # moment they press Stop) would look like the bot restarting by itself.
        cover_due_slots(user.id, slots, "the run already going covers it")
        return
    problem = readiness.first_problem(sched.get("mode", "run"))
    if problem:  # not set up yet: skip this time (no retry every 30 seconds) and say why
        for slot in slots:
            _mark_done(slot)
        print(f"[schedule] {user.email}: daily run skipped. {problem}")
        token = runtime.current_owner.set(user.id)  # in their own Activity log too, so they know why nothing ran
        try:
            print(f"Daily run: the {slots[-1][-5:]} run was skipped. {problem}")
        finally:
            runtime.current_owner.reset(token)
        return
    if state.start_run(sched.get("mode", "run"), user=user):
        for slot in slots:  # one run covers every missed slot (the daily limits still apply)
            _mark_done(slot)
        late = (now - datetime.strptime(slots[-1], "%Y-%m-%d %H:%M")).total_seconds() > 120
        print(f"[schedule] started the {slots[-1][-5:]} run for {user.email}" + (" (caught up)" if late else ""))
        token = runtime.current_owner.set(user.id)  # and in their own Activity log, so a run never starts unexplained
        try:
            print(f"Daily run: the {slots[-1][-5:]} run started" + (" (it was missed earlier today)" if late else "") + ".")
        finally:
            runtime.current_owner.reset(token)
    # else: this account's run is already going; the slot stays due and is retried


def _loop():
    day = time.strftime("%Y%m%d")
    while True:
        try:
            _check_users()
        except Exception as e:
            print(f"[schedule] error: {e}")
        if time.strftime("%Y%m%d") != day:  # a new day: fresh copies of the databases
            day = time.strftime("%Y%m%d")
            safekeep.check_all()
        time.sleep(CHECK_EVERY)


def start():
    if config.WEB_ONLY:
        return  # a hosted copy never runs the bot
    if os.getenv("JOBBOT_NO_SCHEDULER"):
        return  # unit tests create the app many times: never let them start real runs
    threading.Thread(target=_loop, daemon=True, name="scheduler").start()
