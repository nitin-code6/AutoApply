"""Per-user state for the web routes (bot running, background tasks), plus the machine-wide browser lock: the
server runs one automated Chrome at a time (for reading company websites), whichever account it belongs to.

Every background thread is started with spawn(), which carries the signed-in user's context into the
thread, so it reads and writes that user's workspace (threads do not inherit it on their own).
"""
import contextvars
import threading
import time

from fastapi import HTTPException

from jobbot import pipeline
from jobbot.core import accounts, config, runtime

_DEFAULT = {"running": False, "mode": None, "started_at": None, "last_result": None, "task": None,
            "task_error": None, "browser_task": False}
_states: dict[int, dict] = {}
STOP_GRACE = 30  # seconds after Stop: a run still marked running by then no longer blocks Start
_lock = threading.Lock()
_browser_owner: int | None = None  # user id holding the browser, or None


def _uid() -> int:
    user = accounts.current_user.get()
    return user.id if user else 0


def state_for(user_id: int) -> dict:
    return _states.setdefault(user_id, dict(_DEFAULT))


def any_running(mode: str) -> bool:
    """Is any account's run of this kind going?"""
    return any(st.get("running") and st.get("mode") == mode for st in list(_states.values()))


class _CurrentUserState:
    """app_state["running"] etc. read and write the signed-in user's own state."""

    def __getitem__(self, key):
        return state_for(_uid())[key]

    def __setitem__(self, key, value):
        state_for(_uid())[key] = value

    def get(self, key, default=None):
        return state_for(_uid()).get(key, default)

    def update(self, **kw):
        state_for(_uid()).update(kw)


app_state = _CurrentUserState()


def spawn(fn):
    """Runs fn in a background thread with the current user's workspace and identity."""
    ctx = contextvars.copy_context()
    uid = _uid()

    def run():
        token = runtime.current_owner.set(uid)
        try:
            fn()
        finally:
            runtime.current_owner.reset(token)
    threading.Thread(target=ctx.run, args=(run,), daemon=True).start()


# ---------- the one browser on this PC ----------

def acquire_browser() -> bool:
    global _browser_owner
    with _lock:
        if _browser_owner is not None:
            return False
        _browser_owner = _uid()
        return True


def release_browser():
    global _browser_owner
    with _lock:
        _browser_owner = None


def ensure_idle(what: str):
    """Refuses only while your own run or browser task is going; other accounts never block you."""
    st = state_for(_uid())
    if st.get("running") or _browser_owner == _uid():
        raise HTTPException(409, f"Cannot {what} while your search or another task is running. Wait for it to finish or press Stop.")


# Searches use LinkedIn's public pages and the AI, not the server's browser, so accounts run them side by side.
# A few at a time keeps the server and LinkedIn's rate limits comfortable; the rest wait their turn.
MAX_SEARCHES = 3
_search_slots = threading.BoundedSemaphore(MAX_SEARCHES)


def browser_task_when_free(name: str, fn, wait_minutes: int = 20, on_fail=None):
    """Runs fn(page) in this server's Chrome, in the background. Waits for the browser when another account's
    task is using it, instead of giving up (after each Easy Apply the recruiter look-up must not be skipped)."""
    if config.WEB_ONLY:
        if on_fail:
            on_fail("This AutoApply has no browser of its own for this; the Chrome extension looks after applying.")
        return

    def wrapped():
        from jobbot.automation.browser import Browser, main_page
        deadline = time.time() + wait_minutes * 60
        while not acquire_browser():
            if time.time() > deadline:
                print(f"[{name}] the browser stayed busy; use Find recruiter on the job")
                if on_fail:
                    on_fail("AutoApply was busy for a long time. Try Find recruiter again in a few minutes.")
                return
            time.sleep(5)
        state_for(_uid())["browser_task"] = True
        try:
            with Browser(mode="background") as ctx:
                fn(main_page(ctx))
        except Exception as e:
            if on_fail:
                on_fail(str(e))  # e.g. the page waiting on Find recruiter gets the reason at once
            raise
        finally:
            state_for(_uid())["browser_task"] = False
            release_browser()
    background(name, wrapped)


def background(name: str, fn):
    """Runs a slow task (Gmail login, resume parsing, ...) without blocking the page."""
    st = state_for(_uid())

    def run():
        st["task"], st["task_error"] = name, None
        try:
            fn()
        except Exception as e:
            st["task_error"] = f"{name}: {e}"
            print(f"[{name}] failed: {e}")
        finally:
            st["task"] = None
    spawn(run)


def start_run(mode: str, limit: int | None = None,
              user: accounts.User | None = None, fresh_hours: float | None = None) -> bool:
    """Starts the bot for the signed-in user (or `user`, for scheduled runs). False if this account's run is already
    going (other accounts never block it: up to MAX_SEARCHES run at once, the rest wait their turn).
    mode "hourly" with fresh_hours: the small check for jobs posted in that many hours."""
    if user is not None:  # scheduled run: switch into that user's context first
        ws_token, user_token = config.set_workspace(user.workspace()), accounts.current_user.set(user)
        try:
            return start_run(mode, limit, fresh_hours=fresh_hours)
        finally:
            accounts.current_user.reset(user_token)
            config._workspace.reset(ws_token)
    if config.WEB_ONLY:
        raise HTTPException(400, "This is the online copy of AutoApply. The bot runs on the computer where AutoApply is installed.")
    st = state_for(_uid())
    with _lock:
        stuck = st.get("stop_at") and time.time() - st["stop_at"] > STOP_GRACE
        if st.get("running") and not stuck:
            return False  # this account's search is already going
        if stuck:  # Stop was pressed and that run never ended: this one takes over (the old one ends on its own)
            print("The previous run did not end after Stop; starting a new one.")
        run_id = st.get("run_id", 0) + 1
        st.update(running=True, mode=mode, started_at=time.time(), stop_at=None, run_id=run_id)
    owner = _uid()

    def run():
        got = _search_slots.acquire(blocking=False)
        try:
            if not got:
                print("Waiting for a free slot: other searches are running on the server. Yours starts in a moment.")
                runtime.stop_for(owner).clear()
                while not _search_slots.acquire(timeout=5):
                    if runtime.stop_for(owner).is_set():
                        print("Stopped before it started.")
                        return
                got = True
            if mode == "hourly":
                st["last_result"] = pipeline.run(True, True, fresh_hours=fresh_hours or 1)
                return
            st["last_result"] = pipeline.run(mode in ("run", "discover"), mode in ("run", "apply"), limit)
        finally:
            if st.get("run_id") == run_id:  # a newer run that took over keeps its own state
                st.update(running=False, mode=None, stop_at=None)
            if got:
                _search_slots.release()
    spawn(run)
    return True
