"""Job details and Undo: your own jobs only, limited to the safe cases, never touching the bot's applications."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.api import security
from jobbot.core import accounts, config, db
from jobbot.integrations import mailer

H = {"X-JobBot": "1"}


def job(job_id, **kw):
    return dict(job_id=job_id, url=f"https://www.linkedin.com/jobs/view/{job_id}/", title="Data Analyst", company="Acme",
                location="Pune", role="da", resume="Resume.docx", apply_type="easy", status="scored", score=88,
                reason="Skills match.", description="SQL and Excel.", **kw)


class JobDetailsApiTest(unittest.TestCase):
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
        accounts.create_user("other@example.com", "Other", "secret123")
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

    def test_details_and_undo(self):
        owner, other = self.signed_in("owner@example.com"), self.signed_in("other@example.com")
        with config.using_workspace(config.OWNER_WORKSPACE):
            conn = db.connect()
            db.insert(conn, **job("j1"))
            db.insert(conn, **job("j2"))
            db.insert(conn, **job("j3", applied_by="bot"))
            db.update(conn, "j3", status="applied", applied_by="bot")
            db.save_contact(conn, job_id="j1", company="Acme", name="Priya", title="Recruiter", kind="email",
                            value="careers@acme.example", source="company website")
            db.log_outreach(conn, job_id="j1", company="Acme", channel="email", recipient="careers@acme.example",
                            subject="Data Analyst application", body="Hello", status="sent")
            conn.close()

        d = owner.get("/api/jobs/j1/details", headers=H).json()
        self.assertEqual((d["title"], d["score"], d["reason"]), ("Data Analyst", 88, "Skills match."))
        self.assertEqual(d["contacts"][0]["value"], "careers@acme.example")
        self.assertEqual(d["messages"][0]["subject"], "Data Analyst application")
        self.assertEqual(owner.get("/api/jobs/nope/details", headers=H).status_code, 404)
        self.assertEqual(other.get("/api/jobs/j1/details", headers=H).status_code, 404)    # another account sees nothing
        self.assertEqual(TestClient(self.app).get("/api/jobs/j1/details", headers=H).status_code, 401)

        # Skip, then Undo puts it back.
        owner.post("/api/jobs/j1/status", json={"status": "skipped"}, headers=H)
        self.assertEqual(owner.post("/api/jobs/j1/undo", json={"status": "applied"}, headers=H).status_code, 400)
        self.assertEqual(owner.post("/api/jobs/j1/undo", json={"status": "scored"}, headers=H).status_code, 200)
        self.assertEqual(owner.get("/api/jobs/j1/details", headers=H).json()["status"], "scored")
        # Mark as applied, then Undo clears who applied and when.
        owner.post("/api/jobs/j2/done-manually", headers=H)
        self.assertEqual(owner.post("/api/jobs/j2/undo", json={"status": "scored"}, headers=H).status_code, 200)
        d2 = owner.get("/api/jobs/j2/details", headers=H).json()
        self.assertEqual((d2["status"], d2["applied_by"], d2["applied_at"]), ("scored", None, None))
        # The bot's real application can't be undone, and a job that isn't skipped can't be "undone" either.
        self.assertEqual(owner.post("/api/jobs/j3/undo", json={"status": "scored"}, headers=H).status_code, 409)
        self.assertEqual(owner.post("/api/jobs/j1/undo", json={"status": "manual"}, headers=H).status_code, 409)
        self.assertEqual(other.post("/api/jobs/j1/undo", json={"status": "scored"}, headers=H).status_code, 404)


if __name__ == "__main__":
    unittest.main()
