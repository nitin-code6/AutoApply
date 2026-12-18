"""The menu counts: Jobs counts every job not applied to yet; Questions counts each unanswered question once."""
import unittest

from jobbot.core import db
from tests.helpers import temp_db


def add(conn, job_id, status, apply_type="easy"):
    db.insert(conn, job_id=job_id, url="u", title="T", company="C", location="Pune", role="r", resume="R.docx",
              apply_type=apply_type, status=status, score=80, description="d")


class BadgeTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()

    def tearDown(self):
        self.conn.close()

    def test_jobs_badge_counts_every_job_not_applied(self):
        for i, st in enumerate(["scored", "scored", "manual", "needs_answer", "needs_human", "failed"]):
            add(self.conn, f"w{i}", st)
        for i, st in enumerate(["applied", "skipped", "reserve", "filtered", "duplicate", "closed", "new"]):
            add(self.conn, f"x{i}", st)
        self.assertEqual(db.to_apply_count(self.conn), 6)

    def test_questions_badge_counts_each_unanswered_question_once(self):
        add(self.conn, "j1", "needs_answer")
        add(self.conn, "j2", "needs_answer")
        db.update(self.conn, "j1", error="question: What is your notice period in days?")      # as the bot records it
        db.update(self.conn, "j2", error="question: What is your notice period in days ?")
        db.open_question(self.conn, "What is your notice period in days?", [], "j1", "Acme")
        db.open_question(self.conn, "What is your notice period in days ?", [], "j2", "Globex")   # same question again
        db.open_question(self.conn, "Are you willing to relocate to Bengaluru?", [], "j1", "Acme")
        self.assertEqual(len(db.open_questions(self.conn)), 2)
        self.assertGreaterEqual(len(db.open_questions(self.conn, distinct=False)), 2)            # Telegram sees every stored wording

        db.save_answer(self.conn, "What is your notice period in days?", "30")
        self.assertEqual([q["question"] for q in db.open_questions(self.conn)], ["Are you willing to relocate to Bengaluru?"])
        self.assertEqual([db.get(self.conn, j)["status"] for j in ("j1", "j2")], ["scored", "scored"])  # both jobs released

    def test_a_question_answered_earlier_is_not_counted(self):
        db.save_answer(self.conn, "Do you have a valid driving licence?", "Yes")
        db.open_question(self.conn, "Do you have a valid driving licence?", ["Yes", "No"], "j9", "Initech")
        self.assertEqual(db.open_questions(self.conn), [])


if __name__ == "__main__":
    unittest.main()
