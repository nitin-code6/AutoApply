"""Uploaded resume names: any language works, odd characters can't break saving or the page, no hidden files."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.api import security
from jobbot.api.routes.resumes import safe_name
from jobbot.core import accounts, config
from jobbot.integrations import mailer


class SafeNameTest(unittest.TestCase):
    def test_names(self):
        self.assertEqual(safe_name("My Resume (2026).DOCX"), "My_Resume_(2026).docx")
        self.assertEqual(safe_name("résumé नितिन.docx"), "résumé_नितिन.docx")          # any language is kept
        self.assertEqual(safe_name('CV <img src=x onerror="a">.docx'), "CV_img_src_x_onerror_a.docx")
        self.assertEqual(safe_name("CV: Nitin?.pdf"), "CV_Nitin.pdf")
        self.assertEqual(safe_name("../../etc/evil.docx"), "evil.docx")
        self.assertEqual(safe_name(".docx"), "Resume.docx")                                 # never a hidden file
        self.assertEqual(safe_name("CON.docx"), "CON_resume.docx")                          # not a reserved Windows name
        self.assertEqual(len(safe_name("a" * 300 + ".docx")), 85)


class UploadNamesApiTest(unittest.TestCase):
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
        from jobbot.api.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.patches):
            p.stop()
        accounts._engine = None

    def test_odd_names_upload_and_list(self):
        security._failures.clear()
        c = TestClient(self.app)
        c.post("/api/auth/login", json={"email": "owner@example.com", "password": "secret123"})
        with mock.patch("jobbot.api.routes.resumes.background", lambda name, fn: None):  # no AI reading here
            for raw in ('CV <b>x</b> "1".docx', "CV: Nitin?.docx", "résumé नितिन.docx"):
                r = c.post("/api/resumes", files={"files": (raw, b"PK\x03\x04 data")}, headers={"X-JobBot": "1"})
                self.assertEqual(r.status_code, 200, raw)
                saved = r.json()["files"][0]
                listed = [x["file"] for x in c.get("/api/resumes", headers={"X-JobBot": "1"}).json()["resumes"]]
                self.assertIn(saved, listed, raw)


if __name__ == "__main__":
    unittest.main()
