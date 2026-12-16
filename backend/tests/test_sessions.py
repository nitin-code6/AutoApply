"""'Keep me signed in': 30-day remembered sessions renewed on use, or browser-only sessions."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import jwt
from fastapi.testclient import TestClient

from jobbot.api import security
from jobbot.core import accounts, config


class SessionTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls.patches = [mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"}),
                       mock.patch.object(config, "USERS_DIR", tmp / "users"),
                       mock.patch.object(config, "OWNER_WORKSPACE", tmp / "users" / "owner"),
                       mock.patch.object(accounts, "owner_email", lambda: "owner@example.com")]
        for p in cls.patches:
            p.start()
        accounts._engine = None
        security._failures.clear()
        accounts.create_user("sam@example.com", "Sam", "secret123")
        from jobbot.api.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.patches):
            p.stop()
        accounts._engine = None

    def login(self, remember):
        c = TestClient(self.app)
        r = c.post("/api/auth/login", json={"email": "sam@example.com", "password": "secret123", "remember": remember})
        self.assertEqual(r.status_code, 200, r.text)
        return c, r.headers["set-cookie"]

    def test_remembered_session_lasts_30_days(self):
        _, cookie = self.login(True)
        self.assertIn(f"Max-Age={30 * 86400}", cookie)
        self.assertIn("HttpOnly", cookie)

    def test_browser_session_ends_with_the_browser(self):
        c, cookie = self.login(False)
        self.assertNotIn("Max-Age", cookie)                      # gone when the browser closes
        token = c.cookies.get(security.COOKIE)
        data = jwt.decode(token, options={"verify_signature": False})
        self.assertLessEqual(data["exp"] - data["iat"], 24 * 3600)

    def test_active_remembered_session_is_extended(self):
        c, _ = self.login(True)
        user = accounts.find_by_email("sam@example.com")
        old = time.time() - 5 * 86400                           # signed in five days ago
        with mock.patch.object(security.time, "time", return_value=old):
            c.cookies.set(security.COOKIE, security.session_token(user.id, True))
        r = c.get("/api/auth/me")                                # public route: no renewal there
        r = c.get("/api/state")
        self.assertEqual(r.status_code, 200)
        self.assertIn(f"Max-Age={30 * 86400}", r.headers.get("set-cookie", ""))   # fresh 30 days

    def test_fresh_session_is_not_rewritten_on_every_request(self):
        c, _ = self.login(True)
        self.assertNotIn("set-cookie", c.get("/api/state").headers)


if __name__ == "__main__":
    unittest.main()
