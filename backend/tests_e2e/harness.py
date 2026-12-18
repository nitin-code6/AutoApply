"""End-to-end test harness: a real AutoApply server on a free port with throwaway data, and a real browser.

Nothing touches your own data: the server gets its own storage folder, its own accounts database and an empty
settings file, and sign-up codes are read from its log (DEV_PRINT_CODES).
"""
import os
import re
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
ARTIFACTS = BACKEND / "tests_e2e" / "artifacts"  # screenshots of every page (and of failures)
OWNER = "owner@e2e.test"
PASSWORD = "testpass123"

# Console messages that are expected, not bugs (signed-out pages ask "who am I" and get 401).
BENIGN = ("status of 401", "favicon")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    """Starts backend/app.py in a temporary storage folder; .stop() ends it."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="jobbot-e2e-"))
        self.port = _free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.storage = self.tmp / "storage"
        self.log_path = self.tmp / "server.log"
        env = {k: v for k, v in os.environ.items()
               if not k.endswith("_API_KEY") and not k.startswith(("TELEGRAM_", "GOOGLE_", "RESEND_"))}
        env.update({
            "JOBBOT_NO_SCHEDULER": "1",  # a run starts only when a test starts it
            "JOBBOT_STORAGE": str(self.storage), "JOBBOT_ENV_FILE": str(self.tmp / "none.env"),
            "DATABASE_URL": "", "OWNER_EMAIL": OWNER, "DEV_PRINT_CODES": "1", "APPLY_EMAIL": "",
            "HOST": "127.0.0.1", "PORT": str(self.port), "PUBLIC_URL": self.base, "PYTHONUNBUFFERED": "1",
            "JOBBOT_SERVER": "", "JOBBOT_WEB_ONLY": "",
        })
        self.env = env
        self._log = open(self.log_path, "w", encoding="utf-8")
        self.proc = subprocess.Popen([sys.executable, "app.py", "--no-browser"], cwd=BACKEND, env=env,
                                     stdout=self._log, stderr=subprocess.STDOUT)
        self._wait_ready()

    def _wait_ready(self, timeout: float = 60):
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.proc.poll() is not None:
                raise RuntimeError(f"Server exited early:\n{self.log()}")
            try:
                urllib.request.urlopen(self.base + "/", timeout=2)
                return
            except Exception:
                time.sleep(0.5)
        raise RuntimeError(f"Server did not start in {timeout}s:\n{self.log()}")

    def log(self) -> str:
        return self.log_path.read_text(encoding="utf-8", errors="replace")

    def code_for(self, email: str, purpose: str = "signup", timeout: float = 15) -> str:
        """The newest code the server 'emailed' to this address."""
        deadline = time.time() + timeout
        pattern = re.compile(rf"{purpose} code for {re.escape(email.lower())}: (\d{{6}})")
        while time.time() < deadline:
            found = pattern.findall(self.log())
            if found:
                return found[-1]
            time.sleep(0.3)
        raise AssertionError(f"No {purpose} code for {email} in the server log")

    def workspace(self, user_id: int | None) -> Path:
        """The data folder of an account (None = the owner)."""
        return self.storage / "users" / ("owner" if user_id is None else str(user_id))

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self._log.close()


def launch_browser(playwright):
    """Installed Chrome if present (like the app itself), else Playwright's Chromium."""
    for channel in ("chrome", None):
        try:
            return playwright.chromium.launch(channel=channel, headless=True)
        except Exception:
            continue
    raise RuntimeError("No Chrome or Chromium available for the end-to-end tests")


class PageWatch:
    """Collects console errors and uncaught exceptions from a page. Failures loading outside resources (web fonts,
    CDNs) are ignored: they depend on the test machine's network, not on AutoApply."""

    def __init__(self, page, base: str = ""):
        self.errors: list[str] = []
        self.base = base
        page.on("console", lambda m: m.type == "error" and self._console(m))
        page.on("pageerror", lambda e: self._add(f"exception: {e}"))

    def _console(self, m):
        url = (m.location or {}).get("url", "")
        if "Failed to load resource" in m.text and url and self.base and not url.startswith(self.base):
            return
        self._add(f"console: {m.text} ({url})" if url else f"console: {m.text}")

    def _add(self, text: str):
        if not any(b in text for b in BENIGN):
            self.errors.append(text)

    def take(self) -> list[str]:
        errors, self.errors = self.errors, []
        return errors
