"""Remove on the Jobs page: one job or many leave every list and every count, later searches never add them back,
the bot never applies to them, applications already sent can't be removed, and Undo puts each one back where it was."""
import unittest

from fastapi import HTTPException

from jobbot.api.routes import jobs
from jobbot.core import db
from tests.helpers import temp_db


class RemoveJobsTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        rows = [("e1", "easy", "scored", 90), ("e2", "easy", "failed", 80), ("e3", "easy", "scored", 70),
                ("s1", "external", "manual", 88), ("s2", "external", "manual", 75), ("s3", "external", "reserve", 60),
                ("a1", "easy", "applied", 85), ("m1", "easy", "manual", 82)]   # m1: an Easy Apply job you moved to your list
        for jid, kind, status, score in rows:
            db.insert(self.conn, job_id=jid, url=f"https://www.linkedin.com/jobs/view/{jid}", title=f"Analyst {jid}",
                      company="Acme", resume="R.docx", apply_type=kind, status=status, score=score)
        db.update(self.conn, "a1", applied_by="bot")
        db.update(self.conn, "e1", priority=1)   # "Let the bot apply next"

    def tearDown(self):
        self.conn.close()

    def ids(self, **kw):
        return sorted(j["job_id"] for j in jobs.jobs(**kw))

    def test_removed_jobs_leave_every_list_and_count(self):
        before = jobs.tab_counts(self.conn)
        self.assertEqual(before, {"easy": 3, "site": 3, "applied": 1})
        self.assertEqual(db.to_apply_count(self.conn), 6)
        self.assertEqual(jobs.remove_jobs(jobs.JobIds(ids=["e1", "s1", "m1", "a1", "nope"])), {"removed": 3})
        self.assertEqual(self.ids(kind="easy"), ["e2", "e3"])
        self.assertEqual(self.ids(kind="site"), ["s2"])
        self.assertEqual(self.ids(kind="applied"), ["a1"])                     # an application sent stays
        self.assertEqual(jobs.tab_counts(self.conn), {"easy": 2, "site": 1, "applied": 1})
        self.assertEqual(db.to_apply_count(self.conn), 3)                     # the Jobs badge
        self.assertEqual(self.conn.execute("SELECT COUNT(*) FROM jobs WHERE status='manual'").fetchone()[0], 1)
        # the bot never takes a removed job, not even one put first with "Let the bot apply next"
        self.assertNotIn("e1", [r["job_id"] for r in db.to_apply(self.conn, 0, 5, 50)])
        # the Removed filter of each tab lists them, in the tab they came from
        self.assertEqual(self.ids(kind="easy", status="removed"), ["e1"])
        self.assertEqual(self.ids(kind="site", status="removed"), ["m1", "s1"])

    def test_a_later_search_never_adds_a_removed_job_again(self):
        jobs.remove_jobs(jobs.JobIds(ids=["s1"]))
        self.assertTrue(db.exists(self.conn, "s1"))                            # same LinkedIn job: skipped as seen
        self.assertTrue(db.is_duplicate(self.conn, "s9", "Acme", "Analyst s1"))  # the same post under a new id
        db.list_site_jobs(self.conn, 0, 10)                                    # the daily list never brings it back
        self.assertEqual(db.get(self.conn, "s1")["status"], "removed")

    def test_undo_puts_each_job_back_where_it_was(self):
        jobs.remove_jobs(jobs.JobIds(ids=["e2", "s3", "m1"]))
        self.assertEqual(jobs.restore_jobs(jobs.JobIds(ids=["e2", "s3", "m1", "a1"])), {"restored": 3})
        self.assertEqual({j: db.get(self.conn, j)["status"] for j in ("e2", "s3", "m1", "a1")},
                         {"e2": "failed", "s3": "reserve", "m1": "manual", "a1": "applied"})
        self.assertIsNone(db.get(self.conn, "e2")["removed_from"])
        self.assertEqual(jobs.tab_counts(self.conn), {"easy": 3, "site": 3, "applied": 1})

    def test_limits(self):
        for ids in ([], [str(i) for i in range(1001)]):
            with self.assertRaises(HTTPException):
                jobs.remove_jobs(jobs.JobIds(ids=ids))


if __name__ == "__main__":
    unittest.main()
