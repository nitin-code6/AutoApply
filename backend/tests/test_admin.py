"""Admin page: owner only, shows activity without secrets, disable signs a user out, delete removes their data."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.core import accounts, config
from jobbot.integrations import mailer
from jobbot.api import security

HEADERS = {"X-JobBot": "1"}


class AdminTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls._patches = [
            mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"}),
            mock.patch.object(config, "USERS_DIR", tmp / "users"),
            mock.patch.object(config, "OWNER_WORKSPACE", tmp / "users" / "owner"),
            mock.patch.object(accounts, "owner_email", lambda: "owner@example.com"),
            mock.patch.object(mailer, "send_code", lambda to, code, purpose: cls.sent.__setitem__((to, purpose), code)),
        ]
        for p in cls._patches:
            p.start()
        config.create_workspace(tmp / "users" / "owner")
        accounts._engine = None
        cls.sent = {}
        security._failures.clear()
        from jobbot.api.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls._patches):
            p.stop()
        accounts._engine = None

    def signup(self, email, password="secret123"):
        c = TestClient(self.app)
        c.post("/api/auth/signup/start", json={"email": email, "name": "Test"})
        code = self.sent[(email, "signup")]
        r = c.post("/api/auth/signup/verify", json={"email": email, "code": code, "name": "Test", "password": password})
        self.assertEqual(r.status_code, 200, r.text)
        return c

    def test_admin(self):
        owner = self.signup("owner@example.com")
        user = self.signup("carol@example.com")
        self.assertEqual(user.put("/api/env", json={"values": {"GEMINI_API_KEY": "carol-secret-key"}},
                                  headers=HEADERS).status_code, 200)

        # only the owner can open it
        self.assertEqual(user.get("/api/admin/users").status_code, 403)
        r = owner.get("/api/admin/users")
        self.assertEqual(r.status_code, 200, r.text)
        rows = {u["email"]: u for u in r.json()["users"]}
        self.assertEqual(r.json()["totals"]["users"], 2)
        self.assertTrue(rows["owner@example.com"]["is_owner"])
        self.assertTrue(rows["carol@example.com"]["setup"]["ai_key"])
        self.assertNotIn("carol-secret-key", r.text)          # flags only, never the key
        self.assertNotIn("password_hash", r.text)
        carol = rows["carol@example.com"]["id"]

        # true numbers: both signed in just now (active this week); Easy Apply in Carol's Chrome counts as running;
        # her extension counts as connected only once it has checked in; no Gmail login, so Gmail is not set up
        self.assertEqual(r.json()["totals"]["active"], 2)
        self.assertEqual((r.json()["totals"]["running"], rows["carol@example.com"]["setup"]["extension"]), (0, False))
        from jobbot.api.routes import extension
        with extension._live_lock:
            extension._entry(carol).update(seen=time.time(), running=True, version="1.0.0")
        r = owner.get("/api/admin/users")
        rows = {u["email"]: u for u in r.json()["users"]}
        self.assertEqual(r.json()["totals"]["running"], 1)
        self.assertTrue(rows["carol@example.com"]["extension"]["running"])
        self.assertTrue(rows["carol@example.com"]["extension"]["outdated"])
        self.assertFalse(rows["carol@example.com"]["setup"]["gmail"])
        # "Stop their bot" also stops Easy Apply in their Chrome
        self.assertEqual(owner.post(f"/api/admin/users/{carol}/stop", headers=HEADERS).status_code, 200)
        with extension._live_lock:
            self.assertTrue(extension._entry(carol)["stop"])
            extension._entry(carol).update(running=False, stop=False)
        owner_id = rows["owner@example.com"]["id"]

        # the owner's own account cannot be disabled or deleted
        self.assertEqual(owner.post(f"/api/admin/users/{owner_id}/disable", json={"disabled": True},
                                    headers=HEADERS).status_code, 400)
        self.assertEqual(owner.delete(f"/api/admin/users/{owner_id}", headers=HEADERS).status_code, 400)

        # disable: signed out at once and cannot sign in again; enable restores access
        self.assertEqual(owner.post(f"/api/admin/users/{carol}/disable", json={"disabled": True},
                                    headers=HEADERS).status_code, 200)
        self.assertEqual(user.get("/api/state").status_code, 401)
        again = TestClient(self.app).post("/api/auth/login", json={"email": "carol@example.com", "password": "secret123"})
        self.assertEqual(again.status_code, 403)
        owner.post(f"/api/admin/users/{carol}/disable", json={"disabled": False}, headers=HEADERS)
        self.assertEqual(user.get("/api/state").status_code, 200)

        # delete: account and workspace are gone
        ws = config.USERS_DIR / str(carol)
        self.assertTrue(ws.exists())
        self.assertEqual(owner.delete(f"/api/admin/users/{carol}", headers=HEADERS).status_code, 200)
        self.assertFalse(ws.exists())
        self.assertIsNone(accounts.find_by_email("carol@example.com"))
        self.assertEqual(user.get("/api/state").status_code, 401)


if __name__ == "__main__":
    unittest.main()
