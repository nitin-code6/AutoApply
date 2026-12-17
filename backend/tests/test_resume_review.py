"""Resume check: real counts from the user's own jobs, no made-up 'before' lines, honest format checks, saving, and the
routes the Resumes page uses."""
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.ai import llm, resume_review
from jobbot.api import security
from jobbot.core import accounts, config, db
from jobbot.integrations import mailer
from tests.helpers import temp_db

H = {"X-JobBot": "1"}
RESUME = """Riya Sharma
riya.demo@example.com | +91 98765 43210 | linkedin.com/in/riya-demo
Data Analyst
Built a sales dashboard in Excel for the regional team
Cleaned customer data with SQL every week
Improved report accuracy by 30% by automating checks
Presented monthly findings to the sales manager and planned next steps with the team
B.Tech Mechanical Engineering, Pune University, 2025
Skills: SQL, Excel, Python, communication, teamwork, data cleaning, reporting, presentation"""

AI_REPLY = {
    "verdict": "A solid start for analyst roles, but results need numbers.",
    "scores": {"content": 62, "keywords": 140, "format": 70},  # out of range on purpose
    "strengths": ["Clear SQL and Excel skills", "Shows automation"],
    "fixes": [{"title": "Add numbers to results", "why": "Recruiters scan for impact.", "example": "Dashboard used by [number] people"},
              {"title": "", "why": "no title: dropped", "example": ""}],
    "rewrites": [{"before": "Built a sales dashboard in Excel for the regional team",
                  "after": "Built an Excel sales dashboard used by [number] people in the regional team"},
                 {"before": "Led a team of 12 engineers at Google", "after": "made up: dropped"},
                 {"before": "riya.demo@example.com | +91 98765 43210", "after": "contact line: dropped"}],
    "missing_skills": ["Power BI", "SQL", "Tableau", "Kubernetes", "power bi"],
}


def write_resume(text=RESUME, name="Resume_Riya.docx"):
    import zipfile
    path = config.RESUME_DIR / name
    with zipfile.ZipFile(path, "w") as z:
        body = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in text.splitlines())
        z.writestr("word/document.xml", f'<w:document xmlns:w="w"><w:body>{body}</w:body></w:document>')
    return path


def add_jobs(conn, name="Resume_Riya.docx"):
    descs = ["Power BI and SQL reporting.", "Dashboards in Power BI; Excel.", "Tableau or Power-BI a plus.", "Excel and SQL only."]
    for i, d in enumerate(descs):
        db.insert(conn, job_id=f"r{i}", url="u", title="Data Analyst", company=f"Co{i}", location="Pune", role="da",
                  resume=name, apply_type="easy", status="scored", score=90 - i, description=d)
    db.insert(conn, job_id="other", url="u", title="X", company="Y", location="Pune", role="x", resume="Other.docx",
              apply_type="easy", status="scored", score=99, description="Kubernetes everywhere.")


class ReviewTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()

    def tearDown(self):
        self.conn.close()

    def test_skill_matching_is_whole_word(self):
        self.assertTrue(resume_review.mentions("We use Power-BI daily", "Power BI"))
        self.assertTrue(resume_review.mentions("C++ and C#", "C++"))
        self.assertFalse(resume_review.mentions("Javascript", "Java"))
        self.assertFalse(resume_review.mentions("Excellent", "Excel"))

    def test_review_counts_real_jobs_and_drops_made_up_lines(self):
        write_resume()
        add_jobs(self.conn)
        with mock.patch.object(llm, "ask_json", return_value=AI_REPLY) as ask:
            r = resume_review.review("Resume_Riya.docx")
        sent = ask.call_args[0][1]
        self.assertIn("Power BI and SQL reporting", sent)          # the user's own jobs go to the AI
        self.assertNotIn("Kubernetes", sent)                       # not another resume's jobs
        self.assertEqual(r["jobs_compared"], 4)
        self.assertEqual(r["missing_skills"], [{"skill": "Power BI", "jobs": 3}, {"skill": "Tableau", "jobs": 1}])
        self.assertEqual([w["before"] for w in r["rewrites"]], ["Built a sales dashboard in Excel for the regional team"])
        self.assertEqual([f["title"] for f in r["fixes"]], ["Add numbers to results"])
        self.assertEqual(r["scores"]["keywords"], 100)
        self.assertTrue(0 <= r["score"] <= 100)
        self.assertTrue(all(c["ok"] for c in r["checks"][:3]))     # email, phone, LinkedIn found
        self.assertEqual(resume_review.saved("Resume_Riya.docx")["score"], r["score"])

    def test_saved_review_is_dropped_when_the_resume_changes(self):
        path = write_resume()
        with mock.patch.object(llm, "ask_json", return_value=AI_REPLY):
            resume_review.review(path.name)
        os.utime(path, (path.stat().st_atime, path.stat().st_mtime + 10))
        self.assertIsNone(resume_review.saved(path.name))

    def test_without_jobs_nothing_is_counted_and_little_text_is_refused(self):
        write_resume()
        with mock.patch.object(llm, "ask_json", return_value=AI_REPLY):
            r = resume_review.review("Resume_Riya.docx")
        self.assertEqual(r["jobs_compared"], 0)
        self.assertIn("Power BI", [s["skill"] for s in r["missing_skills"]])
        write_resume("Riya\nAnalyst", name="Short.docx")
        with self.assertRaises(ValueError):
            resume_review.review("Short.docx")

    def test_format_checks(self):
        facts = {c["text"].split(":")[0]: c["ok"] for c in resume_review.checks("No contact here\n" * 30, Path("a.docx"))}
        self.assertFalse(facts["Email address"])
        self.assertFalse(facts["LinkedIn profile link"])
        self.assertFalse(facts["Length"])


class ReviewApiTest(unittest.TestCase):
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

    def test_check_runs_then_shows_on_the_card(self):
        security._failures.clear()
        c = TestClient(self.app)
        self.assertEqual(c.post("/api/auth/login", json={"email": "owner@example.com", "password": "secret123"}).status_code, 200)
        c.get("/api/resumes", headers=H)  # creates the workspace
        with config.using_workspace(config.OWNER_WORKSPACE):
            write_resume()
        url = "/api/resumes/Resume_Riya.docx/review"
        self.assertEqual(c.get(url, headers=H).json(), {"state": "none"})
        self.assertEqual(c.get("/api/resumes/Nope.docx/review", headers=H).status_code, 404)
        with mock.patch("jobbot.api.routes.resumes.spawn", lambda fn: fn()), \
                mock.patch.object(llm, "ask_json", return_value=AI_REPLY):
            self.assertEqual(c.post(url, headers=H).status_code, 200)
        r = c.get(url, headers=H).json()
        self.assertEqual(r["state"], "done")
        card = next(x for x in c.get("/api/resumes", headers=H).json()["resumes"] if x["file"] == "Resume_Riya.docx")
        self.assertEqual(card["review_score"], r["review"]["score"])
        with mock.patch("jobbot.api.routes.resumes.spawn", lambda fn: fn()), \
                mock.patch.object(llm, "ask_json", side_effect=llm.QuotaExhausted("used up")):
            with config.using_workspace(config.OWNER_WORKSPACE):
                write_resume(name="Two.docx")
            c.post("/api/resumes/Two.docx/review", headers=H)
        self.assertIn("free daily limit", c.get("/api/resumes/Two.docx/review", headers=H).json()["error"])
        c.delete("/api/resumes/Resume_Riya.docx", headers=H)
        with config.using_workspace(config.OWNER_WORKSPACE):
            self.assertNotIn("Resume_Riya.docx", json.loads(resume_review.reviews_path().read_text()))


if __name__ == "__main__":
    unittest.main()
