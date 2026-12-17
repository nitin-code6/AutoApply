"""Jobs that can never be applied to leave the lists: failed on every try (given up), or the post is closed or
deleted. Jobs that need your help stay."""
import unittest

from jobbot.automation import remote_agent
from jobbot.core import config, db
from tests.helpers import temp_db


class JobCleanupTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()

    def tearDown(self):
        self.conn.close()

    def finish(self, job_id, status, reason, attempts=0):
        db.insert(self.conn, job_id=job_id, url="u", title="Analyst", company="Acme", role="da", status="scored",
                  apply_type="easy", resume="Resume.docx", attempts=attempts)
        agent = remote_agent.get(remote_agent.start(7, dict(db.get(self.conn, job_id)), config.load_settings(), {}, {}), 7)
        agent.finish(status, reason)
        return db.get(self.conn, job_id)["status"]

    def test_post_gone(self):
        for reason in ("The job is no longer accepting applications", "This job posting has expired", "Job not found",
                       "The posting was removed by the employer", "Page not found (404)", "This position has been filled",
                       # LinkedIn's newer wording (seen in December 2026)
                       "no Easy Apply button (the job panel shows: Zoneix Junior Developer Hybrid Full-time Not currently accepting applications)"):
            self.assertTrue(db.post_gone(reason), reason)
        for reason in ("The bot went in circles on this form. The contact info page is already correctly filled",
                       "no Easy Apply button on the job page", "the LinkedIn page did not answer",
                       "This form asks for a photo: add a profile photo on the Profile page"):
            self.assertFalse(db.post_gone(reason), reason)

    def test_what_the_job_becomes(self):
        self.assertEqual(self.finish("c1", "needs_human", "The job is no longer accepting applications"), "closed")
        self.assertEqual(self.finish("c2", "failed", "This posting was deleted"), "closed")
        self.assertEqual(self.finish("h1", "needs_human", "Persistent validation errors on the salary field"), "needs_human")
        self.assertEqual(self.finish("f1", "failed", "the Easy Apply form did not open"), "failed")       # 1st try
        self.assertEqual(self.finish("f2", "failed", "the Easy Apply form did not open", attempts=1), "given_up")  # last

    def test_linkedin_passing_errors_are_tried_again(self):
        for reason in ("LinkedIn is showing an error and failing to submit the application: 'We couldn’t submit your application. Please try again.'",
                       "LinkedIn is showing an error ('We couldn't submit your application. Please try again.') when clicking Submit",
                       "Something went wrong. Please try again later."):
            self.assertTrue(db.linkedin_hiccup(reason), reason)
        for reason in ("Persistent validation errors on the salary field", "This form asks for a photo",
                       "The job is no longer accepting applications"):
            self.assertFalse(db.linkedin_hiccup(reason), reason)
        self.assertEqual(self.finish("l1", "needs_human", "We couldn't submit your application. Please try again."), "failed")
        self.assertIn("tried again", db.get(self.conn, "l1")["error"])
        self.assertEqual(self.finish("l2", "needs_human", "We couldn't submit your application.", attempts=1), "given_up")  # still bounded

    def test_old_jobs_move_to_removed(self):
        from datetime import datetime, timedelta
        old = (datetime.now() - timedelta(days=9)).isoformat(timespec="seconds")
        new = (datetime.now() - timedelta(days=2)).isoformat(timespec="seconds")
        rows = [("o1", "scored", old, None), ("o2", "manual", old, None), ("o3", "applied", old, None),
                ("o4", "scored", old, 1), ("o5", "scored", new, None), ("o6", "failed", old, None)]
        for jid, status, when, priority in rows:
            db.insert(self.conn, job_id=jid, url="u", title="Analyst", company="Acme", status=status, apply_type="easy",
                      created_at=when, priority=priority)
        self.assertEqual(db.remove_stale(self.conn, 0), 0)                       # 0 = keep them
        self.assertEqual(db.remove_stale(self.conn, 7), 3)                       # o1, o2, o6
        status = lambda j: db.get(self.conn, j)["status"]
        self.assertEqual([status(j) for j in ("o1", "o2", "o6")], ["removed"] * 3)
        self.assertEqual(status("o3"), "applied")                                # applied never moves
        self.assertEqual(status("o4"), "scored")                                 # you asked the bot to apply to it
        self.assertEqual(status("o5"), "scored")                                 # found 2 days ago
        db.restore_jobs(self.conn, ["o2"])
        self.assertEqual(status("o2"), "manual")                                 # and one comes back as it was

    def test_hidden_from_the_lists(self):
        for jid, status in (("g1", "given_up"), ("x1", "closed"), ("n1", "needs_human"), ("f1", "failed")):
            db.insert(self.conn, job_id=jid, url="u", title="Analyst", company="Acme", status=status, apply_type="easy")
        from jobbot.api.routes import jobs
        listed = {j["job_id"] for j in jobs.jobs(kind="easy")}
        self.assertEqual(listed, {"n1", "f1"})

    def test_apply_yourself_is_only_what_is_left_and_applied_holds_both(self):
        from jobbot.api.routes import jobs
        rows = (("todo", "manual", "external", None), ("mine", "applied", "external", "you"),
                ("bots", "applied", "easy", "bot"), ("queued", "scored", "easy", None))
        for jid, status, kind, by in rows:
            db.insert(self.conn, job_id=jid, url="u", title="A", company="Acme", status=status, apply_type=kind, applied_by=by)
        ids = lambda **kw: sorted(j["job_id"] for j in jobs.jobs(**kw))  # noqa: E731
        self.assertEqual(ids(kind="site"), ["todo"])
        self.assertEqual(ids(kind="applied"), ["bots", "mine"])
        self.assertEqual(ids(kind="applied", status="bot"), ["bots"])
        self.assertEqual(ids(kind="applied", status="you"), ["mine"])
        self.assertEqual(ids(kind="bot"), ["bots"])          # the Dashboard's list of the bot's applications

    def test_earlier_jobs_are_cleaned_up(self):
        db.insert(self.conn, job_id="old", url="u", title="A", company="B", status="failed", attempts=2, error="x")
        db.insert(self.conn, job_id="gone", url="u", title="A", company="B", status="needs_human",
                  error="The job is no longer accepting applications")
        db.insert(self.conn, job_id="once", url="u", title="A", company="B", status="failed", attempts=1, error="x")
        db._migrate(self.conn)
        self.assertEqual([db.get(self.conn, j)["status"] for j in ("old", "gone", "once")], ["given_up", "closed", "failed"])


if __name__ == "__main__":
    unittest.main()
