"""Security protections: owner-only settings, code-email limits, no account probing, sign-out on password reset,
security headers, safe uploads, and one user never reaching another's files."""
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.api import security
from jobbot.core import accounts, config
from jobbot.integrations import mailer

H = {"X-JobBot": "1"}


class SecurityTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls.sent = {}
        cls.patches = [mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"}),
                       mock.patch.object(config, "USERS_DIR", tmp / "users"),
                       mock.patch.object(config, "OWNER_WORKSPACE", tmp / "users" / "owner"),
                       mock.patch.object(accounts, "owner_email", lambda: "owner@example.com"),
                       mock.patch.object(mailer, "send_code", lambda to, code, purpose: cls.sent.__setitem__((to, purpose), code))]
        for p in cls.patches:
            p.start()
        accounts._engine = None
        accounts.create_user("owner@example.com", "Owner", "secret123")
        accounts.create_user("mallory@example.com", "Mallory", "secret123")
        from jobbot.api.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.patches):
            p.stop()
        accounts._engine = None

    def setUp(self):
        security._failures.clear()

    def client(self, email):
        c = TestClient(self.app)
        self.assertEqual(c.post("/api/auth/login", json={"email": email, "password": "secret123"}).status_code, 200)
        return c

    def test_only_the_owner_can_replace_google_credentials(self):
        files = {"file": ("c.json", b'{"web": {}}', "application/json")}
        self.assertEqual(self.client("mallory@example.com").post("/api/gmail/credentials", files=files, headers=H).status_code, 403)

    def test_code_emails_are_limited_per_visitor(self):
        c = TestClient(self.app)
        codes = [c.post("/api/auth/signup/start", json={"email": f"x{i}@example.com"}).status_code for i in range(12)]
        self.assertEqual(codes[:10], [200] * 10)
        self.assertEqual(codes[10:], [429, 429])

    def test_reset_never_reveals_whether_an_account_exists(self):
        c = TestClient(self.app)
        for email in ("owner@example.com", "owner@example.com", "nobody@example.com"):
            self.assertEqual(c.post("/api/auth/reset/start", json={"email": email}).status_code, 200)

    def test_password_reset_signs_out_other_sessions(self):
        old = self.client("mallory@example.com")
        self.assertEqual(old.get("/api/state").status_code, 200)
        fresh = TestClient(self.app)
        import time as _t
        _t.sleep(1.1)  # the reset happens in a later second than the old session was issued
        fresh.post("/api/auth/reset/start", json={"email": "mallory@example.com"})
        code = self.sent[("mallory@example.com", "reset")]
        r = fresh.post("/api/auth/reset/verify", json={"email": "mallory@example.com", "code": code, "password": "newpass123"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(old.get("/api/state").status_code, 401)     # the old device is signed out
        self.assertEqual(fresh.get("/api/state").status_code, 200)   # the device that reset stays in
        accounts.update_user(accounts.find_by_email("mallory@example.com").id, password_hash=accounts.hash_password("secret123"))

    def test_security_headers(self):
        r = TestClient(self.app).get("/login")
        self.assertEqual(r.headers["x-frame-options"], "DENY")
        self.assertEqual(r.headers["x-content-type-options"], "nosniff")
        self.assertIn("frame-ancestors 'none'", r.headers["content-security-policy"])

    def test_uploads_must_be_real_and_small(self):
        c = self.client("mallory@example.com")
        fake = {"files": ("cv.pdf", io.BytesIO(b"<script>alert(1)</script>"), "application/pdf")}
        self.assertEqual(c.post("/api/resumes", files=fake, headers=H).status_code, 400)
        big = {"files": ("cv.pdf", io.BytesIO(b"%PDF" + b"0" * (6 * 1024 * 1024)), "application/pdf")}
        self.assertEqual(c.post("/api/resumes", files=big, headers=H).status_code, 400)

    def test_files_of_other_users_are_out_of_reach(self):
        c = self.client("mallory@example.com")
        owner_db = config.OWNER_WORKSPACE / "data" / "jobs.db"
        self.assertEqual(c.get(f"/api/resumes/{owner_db.name}/file").status_code, 404)
        self.assertIn(c.get("/api/resumes/..%2F..%2Fapp%2Faccounts.db/file").status_code, (404, 405))
        self.assertIn(c.delete("/api/resumes/..%2F..%2Fapp%2Faccounts.db", headers=H).status_code, (404, 405))

    def test_state_changes_need_the_app_header(self):
        c = self.client("mallory@example.com")
        self.assertEqual(c.put("/api/settings", json={}).status_code, 403)   # a form on another site cannot do this


if __name__ == "__main__":
    unittest.main()
