"""The server image: builds, starts, serves the site, and runs Chrome on its virtual screen.

Slow (builds the image), so it runs only when JOBBOT_DOCKER_TEST=1 (scripts/test_all.py --docker, and on GitHub).
"""
import os
import shutil
import socket
import subprocess
import time
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IMAGE, NAME = "jobbot-ci", "jobbot-ci-test"


def sh(*args, check=True, timeout=None):
    return subprocess.run(args, capture_output=True, text=True, check=check, timeout=timeout)


@unittest.skipUnless(os.getenv("JOBBOT_DOCKER_TEST") == "1" and shutil.which("docker"), "set JOBBOT_DOCKER_TEST=1 (needs Docker)")
class DockerImage(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        build = subprocess.run(["docker", "build", "-t", IMAGE, str(ROOT)], capture_output=True, text=True, timeout=3600)
        if build.returncode:
            raise AssertionError("docker build failed:\n" + build.stdout[-3000:] + build.stderr[-3000:])
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.port = s.getsockname()[1]
        sh("docker", "rm", "-f", NAME, check=False)
        sh("docker", "run", "-d", "--name", NAME, "-p", f"{cls.port}:8000", "--shm-size=1g",
           "-e", "OWNER_EMAIL=owner@e2e.test", "-e", f"PUBLIC_URL=http://127.0.0.1:{cls.port}", IMAGE)
        deadline = time.time() + 90
        while time.time() < deadline:
            try:
                urllib.request.urlopen(f"http://127.0.0.1:{cls.port}/", timeout=3)
                return
            except Exception:
                time.sleep(1)
        raise AssertionError("container did not serve the site:\n" + sh("docker", "logs", NAME, check=False).stdout[-3000:])

    @classmethod
    def tearDownClass(cls):
        sh("docker", "rm", "-f", NAME, check=False)

    def test_pages_are_served(self):
        for path in ("/", "/login", "/signup", "/docs"):
            with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{path}", timeout=5) as r:
                self.assertEqual(r.status, 200, path)

    def test_virtual_screen_runs(self):
        ps = sh("docker", "exec", NAME, "sh", "-c", "ps -eo comm").stdout
        self.assertIn("Xvfb", ps)

    def test_chrome_opens_on_the_virtual_screen(self):
        script = ("from jobbot.automation.browser import Browser\n"
                  "with Browser(mode='background') as ctx:\n"
                  "    p = ctx.pages[0] if ctx.pages else ctx.new_page()\n"
                  "    p.set_content('<h1>ok</h1>')\n"
                  "    print('chrome', p.inner_text('h1'))\n")
        out = sh("docker", "exec", "-w", "/app/backend", NAME, "python", "-c", script, check=False, timeout=180)
        self.assertIn("chrome ok", out.stdout, out.stderr[-2000:])


if __name__ == "__main__":
    unittest.main()
