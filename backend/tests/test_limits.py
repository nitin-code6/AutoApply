"""Daily limits set by the site owner: a default and per-account values, AI requests stop at the limit, the bot's
daily cap never goes above it, the owner is never limited, and only the owner can see or change them."""
import os
import tempfile
import unittest
from datetime import date, datetime
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.ai import llm
from jobbot.api import security
from jobbot.core import accounts, config, db, limits
from jobbot.integrations import mailer

H = {"X-JobBot": "1"}


class LimitsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls.patches = [mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"}),
                       mock.patch.object(config, "APP_DATA", tmp / "app"),
                       mock.patch.object(config, "USERS_DIR", tmp / "users"),
                       mock.patch.object(config, "OWNER_WORKSPACE", tmp / "users" / "owner"),
                       mock.patch.object(accounts, "owner_email", lambda: "owner@example.com"),
                       mock.patch.object(mailer, "send_code", lambda *a: None)]
        for p in cls.patches:
            p.start()
        accounts._engine = None
        cls.owner = accounts.create_user("owner@example.com", "Owner", "secret123")
        cls.member = accounts.create_user("member@example.com", "Member", "secret123")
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
        c.get("/api/jobs", headers=H)  # creates the workspace
        return c

    def test_limits(self):
        owner, member = self.signed_in("owner@example.com"), self.signed_in("member@example.com")
        mid = self.member.id
        mws = config.USERS_DIR / str(mid)

        # only the owner can see or set limits; the owner's own account cannot be given any
        self.assertEqual(member.put("/api/admin/limits", json={"ai_calls": 1}, headers=H).status_code, 403)
        self.assertEqual(owner.put("/api/admin/limits", json={"ai_calls": 50, "applications": 20}, headers=H).status_code, 200)
        self.assertEqual(owner.put(f"/api/admin/users/{mid}/limits", json={"ai_calls": -1}, headers=H).status_code, 422)
        owner_id = self.owner.id
        self.assertEqual(owner.put(f"/api/admin/users/{owner_id}/limits", json={"ai_calls": 1}, headers=H).status_code, 400)

        # an account's own value wins over the default; null goes back to the default
        r = owner.put(f"/api/admin/users/{mid}/limits", json={"ai_calls": 2, "applications": None}, headers=H)
        self.assertEqual(r.json(), {"ai_calls": 2, "applications": 20})
        rows = {u["email"]: u for u in owner.get("/api/admin/users", headers=H).json()["users"]}
        self.assertEqual(rows["member@example.com"]["limits"]["own"], {"ai_calls": 2})
        self.assertIsNone(rows["owner@example.com"]["limits"])
        self.assertEqual(len(rows["member@example.com"]["activity"]["days"]), 7)

        # the bot's daily cap: the account's own setting, or the owner's limit when that is lower
        with config.using_workspace(mws):
            self.assertEqual(config.daily_cap({"daily_application_cap": 30}), 20)
            self.assertEqual(config.daily_cap({"daily_application_cap": 5}), 5)
        with config.using_workspace(config.OWNER_WORKSPACE):
            self.assertEqual(config.daily_cap({"daily_application_cap": 30}), 30)  # the owner: never limited

        # AI requests stop at the limit with a clear reason, and are counted per account
        with config.using_workspace(mws), mock.patch.object(llm, "provider", lambda: "gemini"), \
                mock.patch.dict(llm._PROVIDERS, {"gemini": lambda *a: '{"ok": true}'}):
            self.assertEqual(llm.ask_json("s", "u"), {"ok": True})
            self.assertEqual(llm.ask_json("s", "u"), {"ok": True})
            with self.assertRaises(llm.LimitReached) as e:
                llm.ask_json("s", "u")
            self.assertIn("limit of 2", str(e.exception))
        with config.using_workspace(config.OWNER_WORKSPACE), mock.patch.object(llm, "provider", lambda: "gemini"), \
                mock.patch.dict(llm._PROVIDERS, {"gemini": lambda *a: '{"ok": true}'}):
            for _ in range(3):
                llm.ask_json("s", "u")  # the owner goes past the member's limit

        # the usage view shows today's numbers per account
        with config.using_workspace(mws):
            conn = db.connect()
            db.insert(conn, job_id="a1", title="T", company="C", status="applied", applied_by="bot",
                      applied_at=datetime.now().isoformat(timespec="seconds"))
            conn.close()
        rows = {u["email"]: u for u in owner.get("/api/admin/users", headers=H).json()["users"]}
        today = rows["member@example.com"]["activity"]["days"][-1]
        self.assertEqual((today["day"], today["ai_calls"], today["applied"]), (date.today().isoformat(), 2, 1))
        self.assertEqual(rows["owner@example.com"]["activity"]["days"][-1]["ai_calls"], 3)

        # with the AI limit used up, daily runs do not keep starting the extension
        from jobbot.api.routes import extension
        with config.using_workspace(mws):
            conn = db.connect()
            db.insert(conn, job_id="w1", title="T", company="C", apply_type="easy", status="scored", score=90)
            conn.close()
        with config.using_workspace(mws), mock.patch.object(config, "load_settings", return_value={
                "schedule": {"enabled": True}, "daily_application_cap": 10, "min_match_score": 0, "max_retries_per_job": 3}):
            self.assertFalse(extension._auto_start_due({"auto_at": 0}))   # 2 of 2 AI requests used
            owner.put(f"/api/admin/users/{mid}/limits", json={"ai_calls": None}, headers=H)  # back to the default of 50
            self.assertTrue(extension._auto_start_due({"auto_at": 0}))

        # deleting the account removes its limits too
        self.assertEqual(owner.delete(f"/api/admin/users/{mid}", headers=H).status_code, 200)
        self.assertNotIn(str(mid), limits.load()["users"])

        # a hand-edited file in another shape means no limits, never a crash
        for broken in ('[1, 2]', '{"default": {"ai_calls": "lots"}}', '{"users": {"5": [1]}}', '{"default": 7}'):
            (config.APP_DATA / "limits.json").write_text(broken, encoding="utf-8")
            self.assertEqual(limits.for_user(5), {"ai_calls": 0, "applications": 0}, broken)
        self.assertEqual(owner.get("/api/admin/users", headers=H).status_code, 200)


if __name__ == "__main__":
    unittest.main()
