"""Profile: required fields, retired job-specific fields, filling from a resume; per-resume daily limits."""
import unittest

from jobbot import pipeline
from jobbot.ai import resume_parser
from jobbot.core import config, db
from tests.helpers import temp_db


class ProfileTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        self.profile = config.load_profile()

    def tearDown(self):
        self.conn.close()

    def test_required_fields(self):
        self.assertIn("Phone number", config.profile_missing(self.profile))
        self.profile["personal"]["phone"] = "9876543210"
        self.profile["education"][0]["school"] = "NIT Calicut"
        missing = config.profile_missing(self.profile)
        self.assertNotIn("Phone number", missing)
        self.assertNotIn("School / college", missing)
        self.assertIn("Degree", missing)

    def test_retired_fields_become_saved_answers(self):
        self.profile["personal"]["leetcode_solved"] = "800+"
        self.profile["eeo"]["ethnicity"] = "Prefer not to say"   # nothing worth keeping
        self.profile["skill_years"] = {"_help": "x", "Python": 2}
        self.profile["personal"].update(first_name="Asha", last_name="Rao")
        self.assertTrue(config.tidy_profile(self.profile))
        self.assertNotIn("leetcode_solved", self.profile["personal"])
        self.assertNotIn("ethnicity", self.profile["eeo"])
        self.assertNotIn("skill_years", self.profile)
        self.assertEqual(self.profile["personal"]["full_name"], "Asha Rao")
        self.assertEqual(db.find_answer(self.conn, "How many LeetCode problems have you solved?")["answer"], "800+")
        self.assertEqual(db.find_answer(self.conn, "How many years of experience do you have with Python?")["answer"], "2")
        self.assertIsNone(db.find_answer(self.conn, "What is your ethnicity?"))
        self.assertFalse(config.tidy_profile(self.profile))  # nothing left to move

    def test_resume_fills_only_empty_fields(self):
        self.profile["personal"]["phone"] = "1112223333"            # typed by the user: kept
        found = {"first_name": "Asha", "phone": "9999999999", "email": "asha@example.com",
                 "github": "full URL", "city": "Kochi",
                 "education": [{"school": "NIT Calicut", "degree": "B.Tech", "field": "Civil", "end": "2027"}],
                 "experience": [{"company": "", "title": ""}]}
        filled = resume_parser.merge_into_profile(self.profile, found)
        self.assertEqual(self.profile["personal"]["first_name"], "Asha")
        self.assertEqual(self.profile["personal"]["phone"], "1112223333")
        self.assertEqual(self.profile["personal"]["personal_email"], "asha@example.com")
        self.assertEqual(self.profile["personal"]["github"], "")          # placeholder text is ignored
        self.assertEqual(self.profile["education"][0]["school"], "NIT Calicut")
        self.assertIs(self.profile["education"][0]["currently_studying"], False)
        self.assertNotIn("experience", filled)                            # empty entries are not copied
        self.assertEqual(resume_parser.merge_into_profile(self.profile, found), [])  # second time: nothing new


class ResumeLimitTest(unittest.TestCase):
    def test_pick_jobs_respects_each_resume_limit(self):
        jobs = [{"job_id": str(i), "resume": r} for i, r in enumerate("AAABBBAB")]
        picked = pipeline.pick_jobs(jobs, cap=10, resume_limits={"A": 2}, used={"A": 1})
        self.assertEqual([j["resume"] for j in picked], ["A", "B", "B", "B", "B"])
        picked = pipeline.pick_jobs(jobs, cap=3, resume_limits={}, used={})
        self.assertEqual(len(picked), 3)


class PayTest(unittest.TestCase):
    def setUp(self):
        temp_db().close()  # never touch the real workspace

    def test_required_pay_fields_and_zeros(self):
        profile = config.load_profile()
        wp = profile["work_preferences"]
        missing = config.profile_missing(profile)
        for label in ("Notice period", "Current salary", "Expected salary"):
            self.assertIn(label, missing)                      # a new profile starts with them empty
        wp.update(notice_period_days=0, current_pay_per_month=0, expected_salary_min_lpa=0)
        missing = config.profile_missing(profile)
        self.assertNotIn("Notice period", missing)             # 0 is a real answer: join right away
        self.assertNotIn("Current salary", missing)            # 0 is a real answer: a fresher
        self.assertNotIn("Expected salary", missing)           # 0 means: don't share a figure
        self.assertTrue(config.pay_facts(profile)["expected_ctc"]["undisclosed"])
        wp["expected_salary_min_lpa"] = 12
        self.assertNotIn("undisclosed", config.pay_facts(profile).get("expected_ctc", {}))
        facts = config.pay_facts({"work_preferences": {"notice_period_days": "", "current_pay_per_month": ""}})
        self.assertNotIn("notice_period", facts)               # nothing made up for the forms
        self.assertNotIn("current_pay", facts)

    def test_old_zeros_are_cleared_once_for_the_user_to_confirm(self):
        wp = {"notice_period_days": 0, "current_pay_per_month": 0, "expected_salary_min_lpa": 6}
        self.assertTrue(config._old_pay_to_numbers(wp))
        self.assertEqual((wp["notice_period_days"], wp["current_pay_per_month"], wp["expected_salary_min_lpa"]), ("", "", 6))
        wp["notice_period_days"] = 0                           # the user confirms: can join right away
        config._old_pay_to_numbers(wp)
        self.assertEqual(wp["notice_period_days"], 0)          # kept from now on

    def test_old_text_becomes_numbers_and_every_unit(self):
        wp = {"notice_period": "30 days", "expected_salary_full_time": "Negotiable, 15-20 LPA",
              "expected_stipend_internship": "As per company norms", "current_salary": "40,000 INR per month"}
        self.assertTrue(config._old_pay_to_numbers(wp))
        self.assertEqual((wp["notice_period_days"], wp["expected_salary_min_lpa"], wp["expected_salary_max_lpa"]), (30, 15, 20))
        self.assertTrue(wp["salary_negotiable"])
        self.assertEqual((wp["expected_stipend_per_month"], wp["current_pay_per_month"]), (0, 40000))
        facts = config.pay_facts({"work_preferences": wp})
        self.assertEqual(facts["expected_ctc"]["per_year"], {"min": 1500000, "max": 2000000, "single_number": 1500000})
        self.assertEqual(facts["expected_ctc"]["per_month"]["min"], 125000)
        self.assertEqual(facts["current_pay"]["lpa"], 4.8)
        self.assertEqual(facts["notice_period"]["weeks"], 4.3)
        self.assertNotIn("expected_stipend", facts)
        self.assertFalse(config._old_pay_to_numbers(wp))  # already numeric


class TrackerTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        for i, (resume, status) in enumerate([("A.docx", "applied"), ("A.docx", "applied"), ("B.docx", "applied"),
                                              ("B.docx", "scored")]):
            db.insert(self.conn, job_id=str(i), title=f"Job {i}", company="Acme", resume=resume, status=status)
        db.update(self.conn, "0", status="applied")
        db.update(self.conn, "1", status="applied")
        db.update(self.conn, "2", status="applied")

    def tearDown(self):
        self.conn.close()

    def test_stages_and_rates(self):
        db.set_stage(self.conn, "0", "interview", "Round 1 on Monday")
        db.set_stage(self.conn, "2", "rejected")
        with self.assertRaises(ValueError):
            db.set_stage(self.conn, "1", "hired")
        rows = db.tracked(self.conn)
        self.assertEqual(len(rows), 3)                          # the scored job is not tracked
        stage = {r["job_id"]: r["stage"] for r in rows}
        self.assertEqual(stage, {"0": "interview", "1": "applied", "2": "rejected"})
        stats = {s["resume"]: s for s in db.resume_stats(rows)}
        self.assertEqual((stats["A.docx"]["applied"], stats["A.docx"]["responses"], stats["A.docx"]["reply_rate"]), (2, 1, 50))
        self.assertEqual(stats["A.docx"]["interview_rate"], 50)
        self.assertEqual((stats["B.docx"]["responses"], stats["B.docx"]["interviews"]), (1, 0))
        db.set_stage(self.conn, "0", "applied")                 # moved back: no stage stored
        self.assertEqual(db.get(self.conn, "0")["stage"], None)
        self.assertEqual(db.get(self.conn, "0")["notes"], "Round 1 on Monday")


if __name__ == "__main__":
    unittest.main()
