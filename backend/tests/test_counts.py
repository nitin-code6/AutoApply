"""Who applied: the bot's daily limit counts only its own Easy Apply applications; totals count everything."""
import unittest

from jobbot.core import db
from tests.helpers import temp_db


class AppliedByTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        for jid, kind in [("e1", "easy"), ("e2", "easy"), ("s1", "external"), ("s2", "external")]:
            db.insert(self.conn, job_id=jid, title=jid, company="Acme", resume="SDE.docx", apply_type=kind, status="scored")

    def tearDown(self):
        self.conn.close()

    def test_bot_and_you_are_counted_apart(self):
        db.update(self.conn, "e1", status="applied")                    # the bot applied
        db.update(self.conn, "e2", status="applied")
        db.update(self.conn, "s1", status="applied", applied_by="you")  # you applied on the company site
        self.assertEqual(db.applied_today(self.conn, by="bot"), 2)      # what the daily limit counts
        self.assertEqual(db.applied_today(self.conn, by="you"), 1)
        self.assertEqual(db.applied_today(self.conn), 3)                # dashboard total
        self.assertEqual(db.applied_total(self.conn), 3)
        self.assertEqual(db.applied_today_by_resume(self.conn, by="bot"), {"SDE.docx": 2})

    def test_old_rows_are_backfilled(self):
        self.conn.execute("UPDATE jobs SET status='applied', applied_at=?, applied_by=NULL WHERE job_id IN ('e1','s2')",
                          (db._now(),))
        self.conn.commit()
        self.conn.close()
        self.conn = db.connect()                                        # migration runs on connect
        self.assertEqual(db.get(self.conn, "e1")["applied_by"], "bot")
        self.assertEqual(db.get(self.conn, "s2")["applied_by"], "you")


if __name__ == "__main__":
    unittest.main()
