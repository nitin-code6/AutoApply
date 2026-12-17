"""Daily automation: scheduled runs need nobody signed in; company-site quota; recruiter note wording; code email."""
import os
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from jobbot.api import scheduler
from jobbot.automation import outreach
from jobbot.core import accounts, config, db
from jobbot.integrations import gmail, mailer
from tests.helpers import temp_db


class ScheduledRunTest(unittest.TestCase):
    """The daily run starts on the server by itself: no browser tab, no signed-in session, laptop off."""

    def setUp(self):
        tmp = Path(tempfile.mkdtemp())
        self.patches = [mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"}),
                        mock.patch.object(config, "USERS_DIR", tmp / "users"),
                        mock.patch.object(config, "OWNER_WORKSPACE", tmp / "users" / "owner"),
                        mock.patch.object(accounts, "owner_email", lambda: "owner@example.com")]
        for p in self.patches:
            p.start()
        accounts._engine = None
        self.user = accounts.create_user("member@example.com", "Member", "secret123")
        due = (datetime.now() - timedelta(minutes=5)).strftime("%H:%M")
        with config.using_workspace(self.user.workspace()):
            s = config.load_settings()
            s["schedule"] = {"enabled": True, "times": [due], "mode": "run"}
            config.save_json("settings.json", s)

    def tearDown(self):
        for p in reversed(self.patches):
            p.stop()
        accounts._engine = None

    def test_runs_without_anyone_signed_in(self):
        started = []
        with mock.patch.object(scheduler.readiness, "first_problem", return_value=None), \
             mock.patch.object(scheduler.state, "start_run", side_effect=lambda mode, user=None: started.append((mode, user.email)) or True):
            scheduler._check_users()   # what the server does every 30 seconds
            scheduler._check_users()   # the same slot never runs twice
        self.assertEqual(started, [("run", "member@example.com")])

    def test_not_ready_account_is_skipped_once_with_a_reason(self):
        with mock.patch.object(scheduler.state, "start_run") as start, mock.patch("builtins.print") as out:
            scheduler._check_users()
            scheduler._check_users()   # skipped once, not retried every 30 seconds
        start.assert_not_called()
        logged = " ".join(str(c.args[0]) for c in out.call_args_list)
        self.assertEqual(logged.count("daily run skipped"), 1)
        self.assertRegex(logged, r"skipped\. .+ first")  # says what to set up (this account has nothing yet)

    def test_disabled_account_never_runs(self):
        accounts.update_user(self.user.id, disabled=True)
        with mock.patch.object(scheduler.state, "start_run") as start:
            scheduler._check_users()
        start.assert_not_called()


class SiteQuotaTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        for i in range(8):
            db.insert(self.conn, job_id=f"s{i}", title=f"Site {i}", company="Co", apply_type="external",
                      status="manual", score=60 + i)

    def tearDown(self):
        self.conn.close()

    def test_best_jobs_listed_up_to_ratio_times_cap(self):
        r = db.list_site_jobs(self.conn, per_easy=3, daily_cap=2)          # 3 per Easy Apply x 2 a day = 6
        self.assertEqual((r["added"], r["reserve"], r["target"]), (6, 2, 6))
        reserve = [row["job_id"] for row in self.conn.execute("SELECT job_id FROM jobs WHERE status='reserve'")]
        self.assertEqual(sorted(reserve), ["s0", "s1"])                    # the two weakest wait
        again = db.list_site_jobs(self.conn, per_easy=3, daily_cap=2)      # nothing more today
        self.assertEqual(again["added"], 0)

    def test_easy_apply_jobs_on_your_list_do_not_use_the_quota(self):
        db.insert(self.conn, job_id="e1", title="Easy", company="Co", apply_type="easy", status="manual", score=99,
                  listed_at=db._now())   # an Easy Apply job you moved to Apply yourself
        r = db.list_site_jobs(self.conn, per_easy=3, daily_cap=2)
        self.assertEqual(r["added"], 6)                                     # still 6 company-site jobs
        self.assertEqual(db.get(self.conn, "e1")["status"], "manual")

    def test_zero_means_no_limit(self):
        self.assertEqual(db.list_site_jobs(self.conn, per_easy=0, daily_cap=2)["added"], 8)

    def test_easy_apply_matches_from_old_search_only_runs_go_back_to_the_bot(self):
        db.insert(self.conn, job_id="e2", title="Easy", company="Co", apply_type="easy", status="manual", score=90,
                  listed_at=db._now())
        self.conn.execute("PRAGMA user_version = 0")   # a database from before this change
        db._migrate(self.conn)
        row = db.get(self.conn, "e2")
        self.assertEqual((row["status"], row["listed_at"]), ("scored", None))
        self.assertEqual(db.get(self.conn, "s0")["status"], "manual")   # company-site jobs stay yours
        db.update(self.conn, "e2", status="manual")                      # moving one yourself later sticks
        db._migrate(self.conn)
        self.assertEqual(db.get(self.conn, "e2")["status"], "manual")


class WordingTest(unittest.TestCase):
    def test_note_never_claims_an_application_that_did_not_happen(self):
        self.assertIn("not applied yet", outreach.situation({"status": "manual"}))
        self.assertIn("careers website", outreach.situation({"status": "applied", "applied_by": "you"}))
        self.assertIn("LinkedIn", outreach.situation({"status": "applied", "applied_by": "bot"}))

    def test_whatsapp_note_is_short_true_and_names_the_job(self):
        profile = {"personal": {"full_name": "Riya Sharma", "linkedin": "https://www.linkedin.com/in/riya"},
                   "education": [{"degree": "B.Tech", "field": "Computer Science", "school": "Pune University",
                                  "currently_studying": True}]}
        job = {"title": "Data Analyst - Immediate Joiner", "company": "Acme", "status": "applied",
               "url": "https://www.linkedin.com/jobs/view/4012345678/"}
        note = outreach.whatsapp_text(job, profile, "Priya Mehta")
        self.assertTrue(note.startswith("Hello Priya,"))
        self.assertIn("I'm Riya Sharma, a B.Tech student from Pune University.", note)
        self.assertNotIn("Computer Science", note)                       # the degree only, never the branch
        self.assertIn("I have applied for the Data Analyst role at Acme (Job ID 4012345678)", note)
        self.assertIn("LinkedIn: https://www.linkedin.com/in/riya", note)
        self.assertLess(len(note), 400)
        not_yet = outreach.whatsapp_text({**job, "status": "manual"}, profile)
        self.assertIn("I am interested in", not_yet)                  # never claims an application that did not happen
        self.assertTrue(not_yet.startswith("Hello,"))

    def test_code_email_has_a_designed_and_a_plain_version(self):
        subject, text, html = mailer._content("330493", "signup")
        self.assertIn("330493", subject)
        self.assertIn("330493", text)
        self.assertIn(">330493<", html)                    # one unbroken number: copies cleanly on a phone
        self.assertNotIn("http", html + text)                # no links: a link to a new domain is a spam signal
        self.assertIn("Your code is 330493", html)          # the inbox preview line
        msg = gmail.build_email("someone@example.com", subject, text, html=html, sender="me@gmail.com", sender_name="AutoApply")
        self.assertEqual([p.get_content_type() for p in msg.iter_parts()], ["text/plain", "text/html"])
        self.assertEqual(msg["From"], "AutoApply <me@gmail.com>")
        self.assertEqual(msg["Auto-Submitted"], "auto-generated")


if __name__ == "__main__":
    unittest.main()
