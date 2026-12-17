"""Unpaid jobs and internships are left out: read from the post's own words (real sentences from saved posts), taken out
of the queue, never handed to the extension, and stopped when only the application form says so."""
import unittest
from unittest import mock

from jobbot import pipeline
from jobbot.ai.unpaid import asks_about_unpaid, unpaid_reason
from jobbot.api.routes import jobs, preferences
from jobbot.automation import remote_agent
from jobbot.core import config, db
from tests.helpers import temp_db

UNPAID = [
    "Note: This is a unpaid internship.Skills: dashboards",
    "Compensation: Unpaid, with Certificate of Completion.",
    "Duration: 3 Months Stipend: Unpaid Program: Learning & Live Project Experience",
    "- Unpaid, 3 months, remote. A strong performer can move into a longer role.",
    "Hybrid in Bengaluru. The first three months are unpaid. Interns offered an extension may receive a stipend.",
    "Note: First 2 months of the internship period is unpaid to check skills",
    "- Compensation: First month unpaid, then ₹4,000-6,000 per month based on performance",
    "depending on performance (after 3 months internship - no salary for first 3 months during training period)",
    "Full-Time Internship 💼 Unpaid | High Ownership",
    "Location : Remote Duration : 3 months(Unpaid) Company Description",
    "Options of 15 days, 1 month, or 6 months. Type: Unpaid. Application Process",
    "Type of Internship: Remote and Unpaid Duration: 01 -03 Months",
    "Stipend: Currently unpaid; potential for client-sponsored stipend",
    "This is a FULL TIME , REMOTE and UNPAID Dark Web Intelligence & Cybersecurity Research Intern role.",
    "This is a remote, completely unpaid Artificial Intelligence (AI/ML) Research & Development Internship",
    "6 Month Non Paid Internship",
    "Details: 3 months, 2 seats, Remote, Unpaid. Perks: certificate on completion",
    "No stipend is provided. The introductory demo class is free.",
    "This program does not provide monetary compensation (i.e. no pay) standard.",
    "Compensation: Equity-only at this stage. No fixed salary.",
    "Stipend: Nil\nDuration: 3 months",
    "Stipend: ₹0",
    "Freshers with attitude to learn are welcome as unpaid interns",
    "The role is on a voluntary basis.",
]
PAID = [
    "Sabbatical – Extended unpaid and paid leave options after completing milestone years",
    "Option to take 5 days unpaid leave - Sabbatical scheme",
    "Unpaid time off is negotiable.",
    "Receive superannuation contributions on paid and unpaid parental leave.",
    "firms that take over unpaid loans and work to recover them",
    "Calculate salary deductions based on attendance and unpaid leaves.",
    "We are offering both paid and unpaid internship positions . Paid positions are awarded to",
    "Equity and cash compensation - Zero red tape, no outsourcing mentality",
    "Stipend: ₹0 - 20,000/month",
    "Performance-Based Stipend: Opportunity to earn up to ₹10,000",
    "stipend of Rs 10,000/month. - No stipend will be paid during the Pre-internship Training period.",
    "- Payment within 15 calendar days of successful completion. - No monthly stipend for these five roles.",
    "One paid volunteer day each year to give back to the community.",
    "Volunteer time off - LinkedIn Learning",
    "No payment is required to apply or participate in the internship selection process.",
    "1+ years of experience, including paid or unpaid internships",
    "This is not an unpaid internship: you get ₹15,000 a month.",
    "13 weeks unpaid. Paternity leave is two weeks at full pay.",
    "Intern Stipend: ₹15,000 per month",
    "",
]


class PostWordsTest(unittest.TestCase):
    def test_unpaid_posts(self):
        for text in UNPAID:
            self.assertTrue((unpaid_reason("Data Intern", text) or "").startswith("unpaid: "), text)

    def test_paid_posts(self):
        for text in PAID:
            self.assertIsNone(unpaid_reason("Data Intern", text), text)

    def test_titles(self):
        for title in ("Full Stack Developer Intern (Non Paid)", "Back End Developer (Unpaid)", "Research Volunteer"):
            self.assertIsNotNone(unpaid_reason(title, ""), title)
        for title in ("Data Analyst Intern (Paid)", "Volunteer Coordinator", "Paid Media Analyst"):
            self.assertIsNone(unpaid_reason(title, ""), title)

    def test_questions_on_a_form(self):
        for q in ("Are you comfortable with an unpaid internship?", "This role is unpaid for 3 months. Do you agree?",
                  "Can you work without a stipend?"):
            self.assertTrue(asks_about_unpaid(q), q)
        for q in ("Have you done an unpaid internship before?", "Expected stipend per month", "How many days of unpaid leave do you need?",
                  "Is a stipend of ₹10,000 fine?", ""):
            self.assertFalse(asks_about_unpaid(q), q)


class QueueTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        self.addCleanup(self.conn.close)
        self.settings = config.load_settings()

    def add(self, jid, text="", status="scored", **extra):
        db.insert(self.conn, job_id=jid, url="u", title="Data Intern", company=f"Co {jid}", role="da", status=status, score=90,
                  apply_type="easy", resume="Resume.docx", description=text, **extra)

    def status(self, jid):
        return db.get(self.conn, jid)["status"]

    def test_waiting_jobs_leave_the_queue_and_applied_ones_never_change(self):
        self.add("free", UNPAID[0])
        self.add("site", UNPAID[1], status="manual")
        self.add("paid", "Stipend: ₹15,000 per month")
        self.add("sent", UNPAID[0], status="applied")
        self.add("mine", UNPAID[0], priority=1)
        with mock.patch("builtins.print") as out:
            self.assertEqual(pipeline.drop_unpaid(self.conn, self.settings), 2)
        self.assertIn("2 unpaid jobs were taken out", str(out.call_args_list))
        self.assertEqual([self.status(j) for j in ("free", "site", "paid", "sent", "mine")],
                         ["filtered", "filtered", "scored", "applied", "scored"])
        self.assertIn("unpaid internship", db.get(self.conn, "free")["reason"])

    def test_switched_off(self):
        self.add("free", UNPAID[0])
        self.assertEqual(pipeline.drop_unpaid(self.conn, {**self.settings, "skip_unpaid": False}), 0)
        self.assertTrue(config.skip_unpaid({}))                 # on for every account, also older ones
        self.assertTrue(config.skip_unpaid(self.settings))
        preferences.patch_settings({"skip_unpaid": False})
        self.assertEqual(self.status("free"), "scored")
        with mock.patch("builtins.print"):
            preferences.patch_settings({"skip_unpaid": True})   # on again: the waiting one leaves at once
        self.assertEqual(self.status("free"), "filtered")

    def test_apply_anyway_sticks(self):
        for jid, choose in (("a", lambda: jobs.set_job_status("a", jobs.JobStatus(status="scored"))),
                            ("b", lambda: jobs.apply_next("b"))):
            self.add(jid, UNPAID[0], status="filtered", reason='unpaid: "unpaid internship"')
            with mock.patch("jobbot.api.routes.extension.connected", return_value=False):
                choose()
            db.update(self.conn, jid, status="needs_answer", priority=None)  # the form asked something new
            self.assertEqual(pipeline.drop_unpaid(self.conn, self.settings), 0)
            self.assertEqual(self.status(jid), "needs_answer")

    def step(self, jid, label, settings=None):
        snap = {"url": "https://www.linkedin.com/jobs/view/1/", "title": "Apply", "in_dialog": True, "errors": [], "text": "Questions",
                "elements": [{"i": 1, "tag": "input", "type": "text", "label": label},
                             {"i": 2, "tag": "button", "text": "Next", "label": "Unpaid intern at Other Co"}]}
        agent = remote_agent.get(remote_agent.start(7, dict(db.get(self.conn, jid)), settings or self.settings, {}, {}), 7)
        with mock.patch("jobbot.ai.llm.ask_json", return_value={"actions": [{"type": "fill", "i": 1, "value": "Yes"}]}), \
                mock.patch("builtins.print"):
            out = agent.step(snap, [])
        if "status" not in out:
            agent.finish("scored")
        return out

    def test_the_form_says_unpaid(self):
        question = "Are you comfortable with an unpaid internship?"
        self.add("f1")
        self.assertEqual(self.step("f1", question)["status"], "filtered")
        self.assertEqual(self.status("f1"), "filtered")
        self.assertIn("the form asks", db.get(self.conn, "f1")["reason"])
        self.add("f2")
        self.assertIn("actions", self.step("f2", "Your city"))
        self.add("f3")
        self.assertIn("actions", self.step("f3", question, {**self.settings, "skip_unpaid": False}))
        self.add("f4", priority=1)
        self.assertIn("actions", self.step("f4", question))     # you chose this job yourself


if __name__ == "__main__":
    unittest.main()
