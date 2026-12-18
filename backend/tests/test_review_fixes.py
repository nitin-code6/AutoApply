"""Fixes from a review of the less-checked code: a role's resume is always one of your files (never another file on
the server), one account's broken settings never stop the others' daily runs, LinkedIn posts keep their author and
link, Find recruiter always ends, one WhatsApp message per number, a failed follow-up is tried again, short company
names are matched, and wrong passwords from one place cannot lock the real person out."""
import json
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.ai import replies
from jobbot.api import scheduler, security, state
from jobbot.automation import outreach
from jobbot.core import accounts, config, db
from jobbot.integrations import mailer
from tests.helpers import temp_db

H = {"X-JobBot": "1"}


class ApiFixesTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls.patches = [mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"}),
                       mock.patch.object(config, "USERS_DIR", tmp / "users"),
                       mock.patch.object(config, "OWNER_WORKSPACE", tmp / "users" / "owner"),
                       mock.patch.object(accounts, "owner_email", lambda: "owner@example.com"),
                       mock.patch.object(mailer, "send_code", lambda *a: None)]
        for p in cls.patches:
            p.start()
        accounts._engine = None
        accounts.create_user("owner@example.com", "Owner", "secret123")
        cls.member = accounts.create_user("member@example.com", "Member", "secret123")
        from jobbot.api.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.patches):
            p.stop()
        accounts._engine = None

    def setUp(self):
        security._failures.clear()

    def signed_in(self, email, client=("testclient", 50000)):
        c = TestClient(self.app, client=client)
        self.assertEqual(c.post("/api/auth/login", json={"email": email, "password": "secret123"}).status_code, 200)
        return c

    def test_a_role_resume_is_never_a_path(self):
        member = self.signed_in("member@example.com")
        ws = self.member.workspace()
        config.create_workspace(ws)
        with config.using_workspace(ws):
            (config.RESUME_DIR / "Resume.docx").parent.mkdir(parents=True, exist_ok=True)
            (config.RESUME_DIR / "Resume.docx").write_bytes(b"resume")
            roles = json.loads((config.CONFIG_DIR / "roles.json").read_text(encoding="utf-8"))
            before = (config.CONFIG_DIR / "roles.json").read_text(encoding="utf-8")
        secret = config.APP_DATA / "secret.key"
        for bad in (str(secret), "../../../app/secret.key", "..\\..\\owner\\secrets.enc"):
            roles["roles"] = [{"name": "x", "enabled": True, "resume": bad, "titles": ["Analyst"]}]
            r = member.put("/api/roles", json=roles, headers=H)
            self.assertEqual(r.status_code, 400, bad)
        with config.using_workspace(ws):
            self.assertEqual((config.CONFIG_DIR / "roles.json").read_text(encoding="utf-8"), before)  # the good one stays
        roles["roles"] = [{"name": "x", "enabled": True, "resume": "Resume.docx", "titles": ["Analyst"]}]
        self.assertEqual(member.put("/api/roles", json=roles, headers=H).status_code, 200)
        # a value that is not even text is refused the same way, and the last good roles stay
        roles["roles"] = [{"name": "x", "enabled": True, "resume": "Resume.docx", "titles": ["Analyst"], "posted_within_hours": None}]
        self.assertEqual(member.put("/api/roles", json=roles, headers=H).status_code, 400)
        # files are only ever taken from your resumes folder, whatever a job says
        with config.using_workspace(ws):
            self.assertEqual(outreach.job_resume({"resume": "../../../app/secret.key"}).name, "Resume.docx")  # your only resume, never that file

    def test_posts_keep_author_and_link(self):
        owner = self.signed_in("owner@example.com")
        key = owner.post("/api/ext/connect", headers=H).json()["key"]
        with config.using_workspace(config.OWNER_WORKSPACE):
            conn = db.connect()
            db.insert(conn, job_id="p1", title="Analyst", company="Acme", status="applied", apply_type="easy")
            conn.close()
        seen = {}
        from jobbot.api.routes import extension
        with mock.patch.object(extension, "_contact_recruiter", side_effect=lambda job, pages: seen.update(pages)):
            r = TestClient(self.app).post("/api/ext/contacts", headers={"Authorization": f"Bearer {key}"}, json={
                "job_id": "p1", "linkedin": {"posts_url": "https://www.linkedin.com/search/results/content/?keywords=x",
                                             "post_list": [{"author": "Priya", "url": "https://www.linkedin.com/feed/update/1",
                                                            "text": "Hiring! Call 98765 43210"},
                                                           {"author": "X", "url": "https://evil.example/", "text": "t"}]}})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(seen["post_list"][0]["author"], "Priya")
        self.assertEqual(seen["post_list"][0]["url"], "https://www.linkedin.com/feed/update/1")
        self.assertEqual(seen["post_list"][1]["url"], "")              # only LinkedIn links are kept
        self.assertTrue(seen["posts_url"].startswith("https://www.linkedin.com/search/"))

    def test_wrong_passwords_elsewhere_do_not_lock_you_out(self):
        attacker = TestClient(self.app, client=("203.0.113.9", 4000))
        for _ in range(10):
            attacker.post("/api/auth/login", json={"email": "member@example.com", "password": "wrong"})
        self.assertEqual(attacker.post("/api/auth/login", json={"email": "member@example.com", "password": "secret123"}).status_code, 429)
        self.signed_in("member@example.com", client=("198.51.100.7", 5000))   # the real person, from their own place


class SchedulerTest(unittest.TestCase):
    def test_one_broken_account_does_not_stop_the_others(self):
        users = [mock.Mock(disabled=False, email="a@x"), mock.Mock(disabled=False, email="b@x")]
        checked = []

        def check(user, now):
            checked.append(user.email)
            if user.email == "a@x":
                raise TypeError("bad roles")
        with mock.patch.object(accounts, "all_users", return_value=users), mock.patch.object(scheduler, "_check_user", side_effect=check):
            scheduler._check_users()
        self.assertEqual(checked, ["a@x", "b@x"])


class FindRecruiterEndsTest(unittest.TestCase):
    def test_no_browser_says_why(self):
        reasons = []
        with mock.patch.object(config, "WEB_ONLY", True):
            state.browser_task_when_free("Finding", lambda page: None, on_fail=reasons.append)
        self.assertEqual(len(reasons), 1)


class OutreachTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()

    def tearDown(self):
        self.conn.close()

    def test_one_whatsapp_message_per_number(self):
        db.log_outreach(self.conn, job_id="j", company="Acme", channel="whatsapp", recipient="+91 98765 43210", status="ready")
        self.assertTrue(db.already_contacted(self.conn, "j", "+91 98765 43210"))

    def test_failed_follow_up_is_tried_again(self):
        old = (datetime.now() - timedelta(days=7)).isoformat(timespec="seconds")
        db.insert(self.conn, job_id="j1", title="Analyst", company="Acme", status="applied")
        first = db.log_outreach(self.conn, job_id="j1", company="Acme", channel="email", recipient="hr@acme.in",
                                subject="Application", body="Hi", status="sent")
        self.conn.execute("UPDATE outreach SET created_at=?", (old,))
        self.conn.commit()
        db.log_outreach(self.conn, job_id="j1", company="Acme", channel="email", recipient="hr@acme.in",
                        status="failed", error="network", follow_up_of=first)
        self.assertEqual([d["id"] for d in outreach.follow_ups_due(self.conn, 6)], [first])
        db.log_outreach(self.conn, job_id="j1", company="Acme", channel="email", recipient="hr@acme.in",
                        status="sent", follow_up_of=first)
        self.assertEqual(outreach.follow_ups_due(self.conn, 6), [])   # sent once: never a second


class ShortCompanyNamesTest(unittest.TestCase):
    def test_tcs_is_matched_as_a_word(self):
        jobs = [{"company": "TCS", "key": "tcs", "domains": set()}]
        hit = {"from": "LinkedIn <jobs-noreply@linkedin.com>", "subject": "Your application to TCS", "text": "Update"}
        miss = {"from": "x@y.com", "subject": "Statistics course", "text": "tcsv files"}
        self.assertEqual(len(replies.candidates(hit, jobs)), 1)
        self.assertEqual(replies.candidates(miss, jobs), [])
        self.assertTrue(any('"TCS"' in q for q in replies.queries(jobs, 7)))


if __name__ == "__main__":
    unittest.main()
