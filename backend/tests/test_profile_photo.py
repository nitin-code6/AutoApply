"""Profile photo: only a real JPG or PNG up to 5 MB, required on the Profile page without stopping the bot, sent to
forms that ask for a photo (never asked as a typed question), and it releases jobs that were waiting for one."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.api import readiness, security
from jobbot.automation import remote_agent
from jobbot.core import accounts, config, db
from jobbot.integrations import mailer
from tests.helpers import temp_db

H = {"X-JobBot": "1"}
JPG = b"\xff\xd8\xff\xe0" + b"0" * 2000
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 2000


class ProfilePhotoTest(unittest.TestCase):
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

    def signed_in(self, email):
        security._failures.clear()
        c = TestClient(self.app)
        self.assertEqual(c.post("/api/auth/login", json={"email": email, "password": "secret123"}).status_code, 200)
        c.get("/api/jobs", headers=H)  # creates the workspace
        return c

    def upload(self, c, data, name="me.jpg"):
        return c.post("/api/profile/photo", files={"file": (name, data, "image/jpeg")}, headers=H)

    def test_upload_rules_and_required(self):
        c = self.signed_in("member@example.com")
        c.delete("/api/profile/photo", headers=H)  # whatever another test left
        self.assertIn(config.PHOTO_LABEL, c.get("/api/profile/meta", headers=H).json()["missing"])
        self.assertTrue(c.get("/api/state", headers=H).json()["photo_missing"])
        self.assertEqual(c.get("/api/profile/photo", headers=H).status_code, 404)
        # only real images (by content, whatever the name says), at most 5 MB
        self.assertEqual(self.upload(c, b"%PDF-1.4 not a photo").status_code, 400)
        self.assertEqual(self.upload(c, b"\xff\xd8\xff" + b"0" * (5 * 1024 * 1024)).status_code, 400)
        r = self.upload(c, JPG)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertNotIn(config.PHOTO_LABEL, r.json()["missing"])
        got = c.get("/api/profile/photo", headers=H)
        self.assertEqual((got.status_code, got.headers["content-type"], got.content), (200, "image/jpeg", JPG))
        self.assertFalse(c.get("/api/state", headers=H).json()["photo_missing"])
        # a PNG replaces the JPG; removing it makes it required again
        self.assertEqual(self.upload(c, PNG, "me.png").status_code, 200)
        ws = self.member.workspace()
        self.assertEqual(sorted(p.name for p in ws.glob("photo.*")), ["photo.png"])
        self.assertIn(config.PHOTO_LABEL, c.delete("/api/profile/photo", headers=H).json()["missing"])
        # another account never sees it
        self.upload(c, JPG)
        self.assertEqual(self.signed_in("owner@example.com").get("/api/profile/photo", headers=H).status_code, 404)

    def test_the_extension_gets_it_during_your_own_application(self):
        import base64
        c = self.signed_in("member@example.com")
        self.upload(c, JPG)
        key = {"Authorization": f"Bearer {c.post('/api/ext/connect', headers=H).json()['key']}"}
        with config.using_workspace(self.member.workspace()):
            conn = db.connect()
            db.insert(conn, job_id="x1", title="Analyst", company="Docyt", apply_type="easy", status="scored",
                      resume="Resume.docx")
            job = dict(db.get(conn, "x1"))
            conn.close()
            sid = remote_agent.start(self.member.id, job, config.load_settings(), {}, {})
        r = TestClient(self.app).get(f"/api/ext/photo/{sid}", headers=key)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["name"], r.json()["type"], base64.b64decode(r.json()["data"])), ("Photo.jpg", "image/jpeg", JPG))
        owner = self.signed_in("owner@example.com")
        other = {"Authorization": f"Bearer {owner.post('/api/ext/connect', headers=H).json()['key']}"}
        self.assertNotEqual(TestClient(self.app).get(f"/api/ext/photo/{sid}", headers=other).status_code, 200)

    def test_a_missing_photo_never_stops_the_bot(self):
        with config.using_workspace(self.member.workspace()), \
                mock.patch.object(config, "profile_missing", return_value=[config.PHOTO_LABEL]), \
                mock.patch.object(config, "resume_files", return_value=[Path("r.docx")]), \
                mock.patch.object(config, "load_roles", return_value=[object()]), \
                mock.patch.object(config, "secret", return_value="key"):
            self.assertIsNone(readiness.first_problem("discover"))
            self.assertIsNone(readiness.first_problem("run"))

    def test_photo_releases_jobs_waiting_for_one(self):
        c = self.signed_in("member@example.com")
        c.delete("/api/profile/photo", headers=H)
        with config.using_workspace(self.member.workspace()):
            conn = db.connect()
            db.insert(conn, job_id="d1", title="Analyst", company="Docyt", apply_type="easy", status="needs_answer",
                      error="question: Photo*")
            db.insert(conn, job_id="d2", title="Analyst", company="Acme", apply_type="easy", status="needs_human",
                      error=remote_agent.NO_PHOTO)
            db.insert(conn, job_id="d3", title="Analyst", company="Other", apply_type="easy", status="needs_answer",
                      error="question: Notice period?")
            db.open_question(conn, "Photo*", [], "d1", "Docyt")
            db.open_question(conn, "Notice period?", [], "d3", "Other")
            conn.close()
        r = self.upload(c, JPG)
        self.assertEqual(r.json()["retried"], 2)
        with config.using_workspace(self.member.workspace()):
            conn = db.connect()
            status = {j: db.get(conn, j)["status"] for j in ("d1", "d2", "d3")}
            open_q = [q["question"] for q in db.open_questions(conn)]
            conn.close()
        self.assertEqual(status, {"d1": "scored", "d2": "scored", "d3": "needs_answer"})
        self.assertEqual(open_q, ["Notice period?"])


class FormPhotoTest(unittest.TestCase):
    """In a form: a photo field gets the profile photo; with none, the job waits with a clear reason."""
    SNAP = {"url": "https://www.linkedin.com/jobs/view/d1/", "title": "Apply", "in_dialog": True, "errors": [],
            "elements": [{"i": 1, "tag": "input", "type": "file", "label": "Photo", "accept": "image/*", "required": True},
                         {"i": 2, "tag": "button", "text": "Next"}],
            "text": "Additional questions Photo"}

    def step(self, reply, photo, calls=None):
        conn = temp_db()
        db.insert(conn, job_id="d1", url="u", title="Analyst", company="Docyt", role="da", status="scored",
                  apply_type="easy", resume="Resume.docx")
        agent = remote_agent.get(remote_agent.start(7, dict(db.get(conn, "d1")), config.load_settings(), {}, {}), 7)
        with mock.patch.object(config, "profile_photo", return_value=photo),                 mock.patch("jobbot.ai.llm.ask_json", side_effect=reply if isinstance(reply, list) else None,
                           return_value=None if isinstance(reply, list) else reply) as ask:
            out = agent.step(self.SNAP, [])
        if calls is not None:
            calls.extend(c.args[1] for c in ask.call_args_list)
        open_q = [q["question"] for q in db.open_questions(conn)]
        conn.close()
        return out, open_q, agent.notes

    def test_upload_and_ask(self):
        upload = {"thought": "", "actions": [{"type": "upload", "i": 1, "file": "photo"}]}
        out, _, _ = self.step(upload, Path("photo.jpg"))
        self.assertEqual(out["actions"][0], {"type": "upload", "i": 1, "file": "photo"})  # sent as the photo
        out, _, _ = self.step(upload, None)
        self.assertEqual(out["status"], "needs_human")
        self.assertIn("profile photo", out["reason"])
        # the AI asks about the photo instead: told to upload it, it does, and nothing is asked of you
        ask = {"thought": "", "actions": [{"type": "ask_user", "i": 1, "question": "Photo*"}]}
        calls = []
        out, open_q, _ = self.step([ask, upload], Path("photo.jpg"), calls)
        self.assertEqual(open_q, [])
        self.assertIn('"file": "photo"', calls[1])
        self.assertEqual(out["actions"][0]["file"], "photo")


if __name__ == "__main__":
    unittest.main()
