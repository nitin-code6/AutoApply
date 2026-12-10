"""The server's own Chrome (Playwright), used only to read company websites for the recruiter look-up.

Window modes:
  background  window opens off-screen so it never covers your work on a PC (what AutoApply uses)
  visible     normal window you can watch
  hidden      no window at all (headless)
On a server it always runs on the virtual screen (Xvfb), since some sites behave differently without a window.
"""
import random
import sys
import tempfile
from pathlib import Path

from playwright.sync_api import sync_playwright

from jobbot.core import config, runtime


def profile_dir():
    """The current user's own Chrome profile (their LinkedIn login lives here)."""
    return config.workspace() / "browser_profile"


def _clear_stale_lock(folder: Path):
    """Chrome marks its profile as in use; a lock left by a Chrome that is gone (a restarted server, a crash) makes
    the next start hang. AutoApply runs one browser at a time, so a lock found here is always stale."""
    for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
        f = folder / name
        try:
            if f.is_symlink() or f.exists():
                f.unlink()
        except OSError:
            pass


OFFSCREEN = (-2400, -2400)
SIZE = (1366, 900)


class Browser:
    """Usage: with Browser(mode="background") as ctx: page = ctx.pages[0]"""

    def __init__(self, headless: bool = False, mode: str | None = None):
        self.mode = mode or ("hidden" if headless else "visible")
        if config.SERVER_MODE:
            self.mode = "visible"  # on the virtual screen (Xvfb)
        self._pw = None
        self.context = None

    def __enter__(self):
        self._pw = sync_playwright().start()
        # A small page cache: the bot reads each site once, so a large cache only fills the disk (it reached GBs)
        args = [f"--window-size={SIZE[0]},{SIZE[1]}", "--disk-cache-size=52428800", "--media-cache-size=10485760"]
        if self.mode == "background":
            args.append(f"--window-position={OFFSCREEN[0]},{OFFSCREEN[1]}")
        if config.SERVER_MODE:
            args += ["--window-position=0,0", "--no-sandbox", "--disable-dev-shm-usage"]
        # Use the Chrome or Edge already installed on this PC (no extra download);
        # the bot keeps its own profile folder, separate from your personal browser.
        channels = ("chrome", "msedge", None) if sys.platform == "win32" else ("chrome", None)
        errors = []
        profiles = [profile_dir(), Path(tempfile.mkdtemp(prefix="jobbot-browser-"))]  # a fresh one if the usual hangs
        for folder in profiles:
            _clear_stale_lock(folder)
            for channel in channels:
                try:
                    self.context = self._pw.chromium.launch_persistent_context(
                        str(folder),
                        channel=channel,
                        headless=self.mode == "hidden",
                        viewport={"width": SIZE[0], "height": SIZE[1]},
                        args=args,
                        timeout=60000,
                    )
                    break
                except Exception as e:
                    errors.append(f"{channel or 'chromium'}: {str(e).splitlines()[0][:200]}")
            if self.context is not None:
                break
        else:
            self._pw.stop()
            print("Browser did not start: " + " | ".join(errors))
            raise RuntimeError("The server's browser did not start (it is used to search company websites). "
                               "Try again in a minute; if it keeps happening, restart AutoApply.")
        self.context.set_default_timeout(15000)
        self.context.bot_mode = self.mode
        return self.context

    def __exit__(self, *exc):
        try:
            self.context.close()
        finally:
            self._pw.stop()


def main_page(context):
    return context.pages[0] if context.pages else context.new_page()


def pause(low: float = 1.5, high: float = 4.0):
    runtime.wait(random.uniform(low, high))
