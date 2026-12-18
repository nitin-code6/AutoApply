"""Several accounts run their searches at the same time: nobody is blocked by another account, and Stop stops only your own."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.api import readiness, security
from jobbot.api import state as run_state
from jobbot.core import accounts, config, runtime
from jobbot.integrations import mailer

H = {"X-JobBot": "1"}


class ParallelRunsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls.patches = [mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"}),
                       mock.patch.object(config, "USERS_DIR", tmp / "users"),
                       mock.patch.object(config, "OWNER_WORKSPACE", tmp / "users" / "owner"),
                       mock.patch.object(accounts, "owner_email", lambda: "owner@example.com"),
                       mock.patch.object(mailer, "send_code", lambda *a: None),
                       mock.patch.object(readiness, "first_problem", lambda mode: None)]
        for p in cls.patches:
            p.start()
        accounts._engine = None
        for email in ("owner@example.com", "a@example.com", "b@example.com", "c@example.com"):
            accounts.create_user(email, "User", "secret123")
        from jobbot.api.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.patches):
            p.stop()
        accounts._engine = None

    def signed_in(self, email):
        security._failures.clear()
        c = TestClient(self.app)
        self.assertEqual(c.post("/api/auth/login", json={"email": email, "password": "secret123"}).status_code, 200)
        return c

    def test_accounts_run_side_by_side_and_stop_separately(self):
        started, stopped = [], []

        def fake_run(*args):  # a search that goes on until its own Stop
            me = runtime.current_owner.get()
            runtime.stop_for(me).clear()          # as pipeline.run does
            runtime.in_run.set(True)
            started.append(me)
            try:
                while True:
                    runtime.wait(0.05)
            except runtime.StopRequested:
                stopped.append(me)
                raise

        owner, a, b, c = (self.signed_in(e) for e in ("owner@example.com", "a@example.com", "b@example.com", "c@example.com"))
        ids = {e: accounts.find_by_email(e).id for e in ("owner@example.com", "a@example.com", "b@example.com", "c@example.com")}
        self.assertEqual(run_state.MAX_SEARCHES, 3)
        with mock.patch.object(run_state.pipeline, "run", side_effect=fake_run):
            for client in (owner, a, b):
                self.assertEqual(client.post("/api/run/start", json={"mode": "discover"}, headers=H).status_code, 200)
            r = owner.post("/api/run/start", json={"mode": "discover"}, headers=H)            # twice: politely refused
            self.assertEqual(r.status_code, 409)
            self.assertIn("already running", r.json()["detail"])
            self.assertEqual(c.post("/api/run/start", json={"mode": "discover"}, headers=H).status_code, 200)  # a 4th waits
            deadline = time.time() + 5
            while len(started) < 3 and time.time() < deadline:
                time.sleep(0.05)
            self.assertEqual(sorted(started), sorted([ids["owner@example.com"], ids["a@example.com"], ids["b@example.com"]]))

            a.post("/api/run/stop", headers=H)                                                     # only a's run stops
            deadline = time.time() + 5
            while ids["c@example.com"] not in started and time.time() < deadline:
                time.sleep(0.05)
            self.assertEqual(stopped, [ids["a@example.com"]])
            self.assertIn(ids["c@example.com"], started)                                           # c got the free slot
            self.assertTrue(run_state.state_for(ids["owner@example.com"])["running"])

            # Uploading a resume is blocked only by your own run, never by another account's.
            files = {"files": ("R.docx", b"PK\x03\x04 resume", "application/octet-stream")}
            self.assertEqual(a.post("/api/resumes", files=files, headers=H).status_code, 200)
            self.assertEqual(owner.post("/api/resumes", files=files, headers=H).status_code, 409)

            for client in (owner, b, c):
                client.post("/api/run/stop", headers=H)
            deadline = time.time() + 5
            while any(run_state.state_for(i)["running"] for i in ids.values()) and time.time() < deadline:
                time.sleep(0.05)
        self.assertFalse(any(run_state.state_for(i)["running"] for i in ids.values()))


if __name__ == "__main__":
    unittest.main()
