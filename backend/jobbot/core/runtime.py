"""Shared state between the bot's threads and the web UI: the Stop switch and the Activity log.

Logs belong to the user whose run (or task) produced them (current_owner), so each signed-in user only sees
their own.
"""
import collections
import contextvars
import threading
import time
from contextvars import ContextVar

_stops: dict[int, threading.Event] = collections.defaultdict(threading.Event)  # one Stop per user

current_owner: ContextVar[int] = ContextVar("current_owner", default=0)  # user id; 0 = console / system
in_run: ContextVar[bool] = ContextVar("in_run", default=False)  # True inside a run that Stop can end
_logs: dict[int, collections.deque] = collections.defaultdict(lambda: collections.deque(maxlen=800))


class StopRequested(BaseException):
    """BaseException (like Ctrl+C) so generic `except Exception` handlers don't swallow it."""


def stop_for(owner: int) -> threading.Event:
    """The Stop switch of one user's run: several users' runs go on at the same time, each stopped on its own."""
    return _stops[owner]


# Each run of a user gets a number. A newer run ends any older one still going (one stuck on a call that never
# answered), so pressing Start again never leaves two runs working side by side.
_runs: dict[int, int] = collections.defaultdict(int)
run_number: ContextVar[int] = ContextVar("run_number", default=0)


def begin_run():
    """Called as a run starts: clears its user's Stop and makes this the user's current run. Returns a token for
    run_number.reset()."""
    owner = current_owner.get()
    _runs[owner] += 1
    stop_for(owner).clear()
    return run_number.set(_runs[owner])


def _stopped() -> bool:
    owner = current_owner.get()
    return stop_for(owner).is_set() or run_number.get() != _runs[owner]


def check_stop():
    if in_run.get() and _stopped():
        raise StopRequested("stopped by user")


def wait(seconds: float):
    """time.sleep that ends a run at once when Stop is pressed (outside a run it is a plain sleep)."""
    if not in_run.get():
        time.sleep(seconds)
        return
    if stop_for(current_owner.get()).wait(seconds) or _stopped():
        raise StopRequested("stopped by user")


class CallTimeout(Exception):
    """A call that did not answer in time."""


def call(fn, *args, timeout: float = 90):
    """Runs fn(*args) and returns its result, but gives up after `timeout` seconds (CallTimeout), and inside a run
    ends at once when Stop is pressed (StopRequested), even while fn is still waiting on a slow server. The call
    itself then finishes in the background and its answer is dropped."""
    ctx = contextvars.copy_context()  # the same user, workspace and keys in the helper thread
    box: dict = {}
    done = threading.Event()

    def work():
        try:
            box["value"] = ctx.run(fn, *args)
        except BaseException as e:  # noqa: BLE001  (handed back to the caller below)
            box["error"] = e
        finally:
            done.set()

    threading.Thread(target=work, daemon=True).start()
    deadline = time.time() + timeout
    while not done.wait(0.5):
        check_stop()
        if time.time() > deadline:
            raise CallTimeout(f"no answer in {timeout:.0f}s")
    if "error" in box:
        raise box["error"]
    return box.get("value")


def log_for(owner: int) -> list[str]:
    return list(_logs[owner])


class Tee:
    """Copies everything printed into the current user's log so the UI can show it."""

    def __init__(self, stream):
        self.stream = stream
        self._bufs: dict[int, str] = collections.defaultdict(str)

    def write(self, s):
        try:
            self.stream.write(s)
        except Exception:
            pass
        owner = current_owner.get()
        buf = self._bufs[owner] + s
        while "\n" in buf:
            line, buf = buf.split("\n", 1)
            _logs[owner].append(f"{time.strftime('%H:%M:%S')} {line}")
        self._bufs[owner] = buf
        return len(s)

    def flush(self):
        try:
            self.stream.flush()
        except Exception:
            pass

    def __getattr__(self, name):
        return getattr(self.stream, name)
