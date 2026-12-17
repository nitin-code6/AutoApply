"""Resume fit and interview prep: written from the job, its resume and your profile, kept on the job, written again
only on request, and only for your own jobs."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.ai import llm, prepare
from jobbot.api import security
from jobbot.core import accounts, config, db
from jobbot.integrations import mailer

H = {"X-JobBot": "1"}
FIT = {"summary": "Strong fit.", "matched": ["SQL: 2 years at Acme"], "missing": ["Tableau"], "keywords": ["Tableau"],
       "resume_tips": ["Move the SQL project up."]}
PREP = {"company_brief": "Acme sells analytics.", "focus": ["SQL"], "questions": [{"question": "Tell me about a dashboard.",
        "answer_hint": "Use the sales dashboard project."}], "ask_them": ["What does a first month look like?"],
        "brush_up": ["Window functions"]}


class JobAiHelpTest(unittest.TestCase):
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

    def test_fit_and_interview(self):
        owner, other = self.signed_in("owner@example.com"), self.signed_in("other@example.com")
        with config.using_workspace(config.OWNER_WORKSPACE):
            conn = db.connect()
            db.insert(conn, job_id="j1", title="Data Analyst", company="Acme", location="Pune", resume="Resume.docx",
                      apply_type="easy", status="applied", score=82, description="Needs SQL and Tableau.")
            db.insert(conn, job_id="j2", title="Analyst", company="Globex", resume="Resume.docx", status="applied", description="")
            conn.close()

        prompts = []

        def ask(system, user, purpose="agent", **kw):
            prompts.append((system, user))
            return FIT if system == prepare.FIT_PROMPT else PREP

        with mock.patch.object(llm, "ask_json", side_effect=ask):
            self.assertEqual(owner.post("/api/jobs/j1/fit", headers=H).json(), FIT)
            self.assertIn("Needs SQL and Tableau.", prompts[0][1])            # the job description is what it reads
            self.assertIn("Data Analyst at Acme", prompts[0][1])
            self.assertEqual(owner.post("/api/jobs/j1/interview", headers=H).json(), PREP)
            self.assertEqual(prompts[1][0], prepare.INTERVIEW_PROMPT)

            # kept on the job: shown in the details panel, and asking again does not call the AI
            d = owner.get("/api/jobs/j1/details", headers=H).json()
            self.assertEqual((d["fit"], d["interview"]), (FIT, PREP))
            owner.post("/api/jobs/j1/fit", headers=H)
            self.assertEqual(len(prompts), 2)
            # Write again does
            owner.post("/api/jobs/j1/fit?refresh=1", headers=H)
            self.assertEqual(len(prompts), 3)

            # nothing to work from, someone else's job, no such job
            self.assertEqual(owner.post("/api/jobs/j2/fit", headers=H).status_code, 400)
            self.assertEqual(other.post("/api/jobs/j1/interview", headers=H).status_code, 404)
            self.assertEqual(owner.post("/api/jobs/nope/fit", headers=H).status_code, 404)
            self.assertEqual(len(prompts), 3)

        # the AI is down: a clear message, and nothing is saved over the old answer
        with mock.patch.object(llm, "ask_json", side_effect=llm.LLMError("quota")):
            r = owner.post("/api/jobs/j1/interview?refresh=1", headers=H)
            self.assertEqual(r.status_code, 503)
            self.assertIn("AI not available", r.json()["detail"])
        self.assertEqual(owner.get("/api/jobs/j1/details", headers=H).json()["interview"], PREP)

        # an odd reply is shaped before it is kept (a list given as text, junk in a list, a question without text)
        odd = {"summary": "Fits.", "matched": "SQL", "missing": [None, "Tableau", 3], "keywords": None}
        with mock.patch.object(llm, "ask_json", return_value=odd):
            f = owner.post("/api/jobs/j1/fit?refresh=1", headers=H).json()
        self.assertEqual((f["matched"], f["missing"], f["keywords"], f["resume_tips"]), (["SQL"], ["Tableau"], [], []))
        with mock.patch.object(llm, "ask_json", return_value={"questions": [{"answer_hint": "x"}, "Why us?"]}):
            self.assertEqual(owner.post("/api/jobs/j1/interview?refresh=1", headers=H).status_code, 503)  # nothing usable
        # a damaged saved answer is written again instead of failing every time
        with config.using_workspace(config.OWNER_WORKSPACE):
            conn = db.connect()
            db.update(conn, "j1", fit="{not json")
            conn.close()
        self.assertIsNone(owner.get("/api/jobs/j1/details", headers=H).json()["fit"])
        with mock.patch.object(llm, "ask_json", return_value=FIT):
            self.assertEqual(owner.post("/api/jobs/j1/fit", headers=H).json(), FIT)

        # the other routes on a job still work beside these
        self.assertEqual(owner.post("/api/jobs/j1/done-manually", headers=H).status_code, 200)

    def test_apply_anyway(self):
        """A job left out for a low score or a rule, put back by you, is applied to and stays put."""
        owner = self.signed_in("owner@example.com")
        with config.using_workspace(config.OWNER_WORKSPACE):
            conn = db.connect()
            db.insert(conn, job_id="low", title="Engineer", company="Hooli", apply_type="easy", status="filtered", score=30,
                      reason="Asks for 5 years.", description="Spark.")
            conn.close()
        self.assertEqual(owner.post("/api/jobs/low/status", json={"status": "scored"}, headers=H).status_code, 200)
        self.assertEqual(owner.post("/api/jobs/nope/status", json={"status": "scored"}, headers=H).status_code, 404)
        with config.using_workspace(config.OWNER_WORKSPACE):
            conn = db.connect()
            queued = [r["job_id"] for r in db.to_apply(conn, 65, 3, 10)]
            conn.close()
        self.assertIn("low", queued)  # despite a score of 30


if __name__ == "__main__":
    unittest.main()
