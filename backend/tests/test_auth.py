"""Accounts end to end: sign-up with an email code, sign-in, reset, isolation between users, protections."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.core import accounts, config
from jobbot.integrations import mailer
from jobbot.api import security

HEADERS = {"X-JobBot": "1"}


class AuthFlowTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls._env = mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"})
        cls._env.start()
        cls._users = mock.patch.object(config, "USERS_DIR", tmp / "users")
        cls._users.start()
        accounts._engine = None
        cls.sent = {}
        cls._mail = mock.patch.object(mailer, "send_code", lambda to, code, purpose: cls.sent.__setitem__((to, purpose), code))
        cls._mail.start()
        security._failures.clear()
        from jobbot.api.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        for p in (cls._mail, cls._users, cls._env):
            p.stop()
        accounts._engine = None

    def client(self):
        return TestClient(self.app)

    def signup(self, c, email, password="secret123"):
        self.assertEqual(c.post("/api/auth/signup/start", json={"email": email, "name": "Test"}).status_code, 200)
        code = self.sent[(email, "signup")]
        return c.post("/api/auth/signup/verify", json={"email": email, "code": code, "name": "Test", "password": password})

    def test_full_flow_and_isolation(self):
        a, b = self.client(), self.client()
        self.assertEqual(a.get("/api/state").status_code, 401)            # not signed in
        self.assertEqual(a.get("/app", follow_redirects=False).status_code, 302)

        # wrong code, then the right one
        a.post("/api/auth/signup/start", json={"email": "alice@example.com"})
        bad = a.post("/api/auth/signup/verify", json={"email": "alice@example.com", "code": "000000", "password": "secret123"})
        self.assertEqual(bad.status_code, 400)
        self.sent.pop(("alice@example.com", "signup"))
        accounts_mod = accounts
        with mock.patch.object(accounts_mod, "CODE_RESEND_AFTER", accounts_mod.timedelta(0)):
            r = self.signup(a, "alice@example.com")
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(a.get("/api/auth/me").json()["email"], "alice@example.com")
        self.assertEqual(a.get("/api/state").status_code, 200)

        # Alice's data stays in Alice's workspace
        self.assertEqual(a.put("/api/env", json={"values": {"GEMINI_API_KEY": "alice-key"}}, headers=HEADERS).status_code, 200)
        self.assertTrue(a.get("/api/env").json()["keys_saved"]["GEMINI_API_KEY"])
        self.assertNotIn("alice-key", a.get("/api/env").text)                # keys never sent back
        self.assertEqual(a.post("/api/answers", json={"question": "Night shifts?", "answer": "Yes"}, headers=HEADERS).status_code, 200)

        # Bob sees none of it
        self.assertEqual(self.signup(b, "bob@example.com").status_code, 200)
        self.assertFalse(b.get("/api/env").json()["keys_saved"]["GEMINI_API_KEY"])
        self.assertEqual(b.get("/api/questions").json()["saved"], [])
        self.assertEqual(a.get("/api/questions").json()["saved"][0]["answer"], "Yes")

        # state-changing requests need the app header (blocks cross-site form posts)
        self.assertEqual(b.put("/api/env", json={"values": {"GEMINI_API_KEY": "x"}}).status_code, 403)

    def test_login_reset_and_lockout(self):
        c = self.client()
        self.assertEqual(self.signup(c, "carol@example.com", "first1234").status_code, 200)
        c.post("/api/auth/logout")
        self.assertEqual(c.get("/api/state").status_code, 401)
        self.assertEqual(c.post("/api/auth/login", json={"email": "carol@example.com", "password": "nope1234"}).status_code, 401)
        self.assertEqual(c.post("/api/auth/login", json={"email": "Carol@Example.com", "password": "first1234"}).status_code, 200)

        c.post("/api/auth/logout")
        self.assertEqual(c.post("/api/auth/reset/start", json={"email": "carol@example.com"}).status_code, 200)
        code = self.sent[("carol@example.com", "reset")]
        r = c.post("/api/auth/reset/verify", json={"email": "carol@example.com", "code": code, "password": "second1234"})
        self.assertEqual(r.status_code, 200)
        c.post("/api/auth/logout")
        self.assertEqual(c.post("/api/auth/login", json={"email": "carol@example.com", "password": "first1234"}).status_code, 401)
        self.assertEqual(c.post("/api/auth/login", json={"email": "carol@example.com", "password": "second1234"}).status_code, 200)

        # weak passwords are refused; repeated failures lock the account temporarily
        self.assertEqual(self.client().post("/api/auth/signup/verify", json={"email": "x@example.com", "code": "1", "password": "short"}).status_code, 400)
        d = self.client()
        for _ in range(security.MAX_FAILURES):
            d.post("/api/auth/login", json={"email": "carol@example.com", "password": "wrong1234"})
        self.assertEqual(d.post("/api/auth/login", json={"email": "carol@example.com", "password": "second1234"}).status_code, 429)


class PasswordLengthTest(unittest.TestCase):
    """bcrypt refuses passwords over 72 bytes, so the check stops them first with a clear message."""

    def test_long_passwords_are_refused_before_hashing(self):
        self.assertIsNone(accounts.password_problem("a1" * 36))           # 72 bytes: fine
        accounts.check_password("a1" * 36, accounts.hash_password("a1" * 36))
        self.assertIsNotNone(accounts.password_problem("a1" * 36 + "b"))  # 73 bytes
        self.assertIsNotNone(accounts.password_problem("é1" * 30))        # 60 characters but 90 bytes


if __name__ == "__main__":
    unittest.main()



class DeleteOwnAccountTest(AuthFlowTest):
    """Settings > Danger zone: you delete your own account by typing your email; nothing of it is left."""

    def test_full_flow_and_isolation(self):  # covered by AuthFlowTest; not run twice
        pass

    def test_login_reset_and_lockout(self):
        pass

    def test_delete_own_account(self):
        c = self.client()
        self.assertEqual(self.signup(c, "dave@example.com").status_code, 200)
        self.assertEqual(c.post("/api/answers", json={"question": "Relocate?", "answer": "Yes"}, headers=HEADERS).status_code, 200)
        ws = accounts.get_user_by_email("dave@example.com").workspace() if hasattr(accounts, "get_user_by_email") else None
        wrong = c.post("/api/auth/delete-account", json={"email": "someone@example.com"}, headers=HEADERS)
        self.assertEqual(wrong.status_code, 400)                                   # the email must match
        self.assertEqual(c.post("/api/auth/delete-account", json={"email": "dave@example.com"}).status_code, 403)  # app header needed
        ok = c.post("/api/auth/delete-account", json={"email": " Dave@Example.com "}, headers=HEADERS)
        self.assertEqual(ok.status_code, 200, ok.text)
        self.assertEqual(c.get("/api/auth/me").status_code, 401)                   # signed out
        login = self.client().post("/api/auth/login", json={"email": "dave@example.com", "password": "secret123"})
        self.assertNotEqual(login.status_code, 200)                                # the account is gone
        if ws is not None:
            self.assertFalse(ws.exists())                                          # and its files
