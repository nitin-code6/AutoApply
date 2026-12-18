"""Old extension warning, deeper search when nothing is new, Follow company boxes, and one follow-up email."""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from jobbot import pipeline
from jobbot.automation import linkedin_public, outreach, remote_agent
from jobbot.core import config, db
from jobbot.integrations import gmail
from tests.helpers import temp_db


class ExtensionVersionTest(unittest.TestCase):
    def test_older_versions(self):
        from jobbot.api.routes import extension
        self.assertTrue(extension._older("1.0.3", "1.0.4"))
        self.assertTrue(extension._older("", "1.0.4"))       # too old to say its version
        self.assertFalse(extension._older("1.0.4", "1.0.4"))
        self.assertFalse(extension._older("1.0.10", "1.0.9"))
        self.assertTrue(extension.latest_version())         # read from extension/manifest.json


class ReplyDetectionSettingTest(unittest.TestCase):
    def test_saving_settings_keeps_reply_detection(self):
        from jobbot.api.routes import preferences
        temp_db().close()
        on = {**config.load_settings(), "reply_detection": True}
        config.save_json("settings.json", on)
        preferences.put_settings({**on, "reply_detection": False})  # a Settings page loaded before it was switched on
        self.assertTrue(config.load_settings()["reply_detection"])


class DeeperSearchTest(unittest.TestCase):
    def test_search_can_start_after_the_first_pages(self):
        seen = []

        def fake_get(url, params=None):
            seen.append(params.get("start", 0))
            return ""
        role = SimpleNamespace(titles=["Data Scientist"], posted_within_hours=24,
                               linkedin_job_type_codes=lambda: ["F"], linkedin_experience_codes=lambda: ["2"])
        with mock.patch.object(linkedin_public, "_get", side_effect=fake_get):
            linkedin_public.search(role, SimpleNamespace(name="India", work_types=["remote"]), max_pages=6,
                                   easy_only=True, first_page=2)
        self.assertEqual(seen, [50])  # the first two pages (50 jobs) are not fetched again

    def discover(self, first_pass_cards, deep_cards):
        conn = temp_db()
        db.insert(conn, job_id="old", url="u", title="Analyst", company="Acme", role="da", status="applied")
        loc = SimpleNamespace(name="India", work_types=["remote"])
        role = SimpleNamespace(name="da", locations=[loc], resume="R.docx", posted_within_hours=168, max_years=2)
        deep = mock.Mock(return_value=deep_cards)

        def first(role, loc, pages, easy_ids, hours=None):
            easy_ids.update(c["job_id"] for c in first_pass_cards)
            return first_pass_cards
        with mock.patch.object(config, "load_roles", return_value=[role]), \
                mock.patch.object(pipeline.resume_parser, "build_index", return_value={}), \
                mock.patch.object(pipeline.scorer, "load_blocklist", return_value=[]), \
                mock.patch.object(pipeline.scorer, "prefilter", return_value=None), \
                mock.patch.object(pipeline, "drop_outside_places"), mock.patch.object(pipeline, "pause"), \
                mock.patch.object(pipeline, "_search", side_effect=first), \
                mock.patch.object(pipeline.linkedin_public, "search", deep), \
                mock.patch.object(pipeline.linkedin_public, "get_job", side_effect=Exception("not opened")), \
                mock.patch.object(pipeline.db, "list_site_jobs", return_value={"added": 0, "reserve": 0}):
            pipeline.discover(conn, {"daily_application_cap": 10, "search_pages_per_query": 1})
        conn.close()
        return deep

    def test_reads_deeper_only_when_no_new_easy_apply_job(self):
        card = lambda jid: {"job_id": jid, "title": "Analyst", "company": "Acme", "location": "India"}  # noqa: E731
        deep = self.discover([card("old")], [card("new1")])
        deep.assert_called_once()
        self.assertEqual(deep.call_args.kwargs["first_page"], 2)
        self.assertTrue(deep.call_args.kwargs["easy_only"])
        self.discover([card("fresh")], []).assert_not_called()


class FollowCompanyBoxTest(unittest.TestCase):
    SNAP = {"url": "https://www.linkedin.com/jobs/view/j1/", "title": "Apply", "in_dialog": True, "errors": [],
            "elements": [{"i": 4, "tag": "input", "type": "checkbox", "label": "Follow ShareChat", "checked": True},
                         {"i": 5, "tag": "button", "text": "Submit application"}],
            "text": "Review your application"}

    def test_clicking_the_box_then_submit_both_happen(self):
        conn = temp_db()
        db.insert(conn, job_id="j1", url="u", title="Business Analyst", company="ShareChat", role="da",
                  status="scored", apply_type="easy", resume="Resume.docx")
        sid = remote_agent.start(7, dict(db.get(conn, "j1")), config.load_settings(), {}, {})
        agent = remote_agent.get(sid, 7)
        reply = {"thought": "Uncheck follow company and submit",
                 "actions": [{"type": "click", "i": 4}, {"type": "click", "i": 5}]}
        with mock.patch("jobbot.ai.llm.ask_json", return_value=reply):
            out = agent.step(self.SNAP, [])
        self.assertEqual(out["actions"], [{"type": "uncheck", "i": 4}, {"type": "click", "i": 5}])
        self.assertTrue(agent.submit_clicked)
        agent.finish("scored")
        conn.close()


class FollowUpTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        self.heard = mock.patch.object(gmail, "heard_back", return_value=False)  # nobody answered, unless a test says so
        self.heard.start()
        self.addCleanup(self.heard.stop)
        self.waits = []  # the pauses between emails, recorded instead of waited (SpacingTest checks them)
        waiting = mock.patch.object(outreach.runtime, "wait", side_effect=self.waits.append)
        waiting.start()
        self.addCleanup(waiting.stop)
        old = (datetime.now() - timedelta(days=7)).isoformat(timespec="seconds")
        for jid, stage in (("j1", None), ("j2", "replied")):
            db.insert(self.conn, job_id=jid, url="u", title="Data Analyst", company="Acme", role="da", status="applied")
            db.update(self.conn, jid, stage=stage)
            db.log_outreach(self.conn, job_id=jid, company="Acme", channel="email", recipient=f"hr-{jid}@acme.in",
                            subject="Application for Data Analyst", body="Dear Priya Shah,\n\nI applied.",
                            status="sent", gmail_thread="t-" + jid, message_id=f"<m-{jid}@gmail.com>")
        self.conn.execute("UPDATE outreach SET created_at=?", (old,))
        self.conn.commit()

    def tearDown(self):
        self.conn.close()

    def test_no_reminder_after_any_answer(self):
        """A recruiter wrote back ("I am forwarding your resume to the concerned person") but the Tracker did not
        move: Gmail is checked right before sending, so no reminder goes, and the card moves to Replied."""
        self.heard.stop()
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "can_read", return_value=True), \
                mock.patch.object(config, "load_profile", return_value={"personal": {"full_name": "Nitin"}}), \
                mock.patch.object(gmail, "heard_back", return_value=True) as heard, \
                mock.patch.object(gmail, "send_email") as send:
            self.assertEqual(outreach.send_follow_ups(), [])
            self.assertEqual(outreach.send_follow_ups(), [])            # decided once
        send.assert_not_called()
        heard.assert_called_once()
        row = self.conn.execute("SELECT status, error FROM outreach WHERE follow_up_of IS NOT NULL").fetchone()
        self.assertEqual((row["status"], row["error"]), ("skipped", "they already answered, so no reminder"))
        self.assertEqual(db.get(self.conn, "j1")["stage"], "replied")
        self.heard.start()

    def test_no_reminder_when_gmail_cannot_be_checked(self):
        self.heard.stop()
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "can_read", return_value=True), \
                mock.patch.object(config, "load_profile", return_value={"personal": {"full_name": "Nitin"}}), \
                mock.patch.object(gmail, "heard_back", side_effect=RuntimeError("network down")), \
                mock.patch.object(gmail, "send_email") as send:
            self.assertEqual(outreach.send_follow_ups(), [])
        send.assert_not_called()                                         # unsure means no reminder (tried again later)
        self.heard.start()

    def test_due_only_without_reply_and_only_once(self):
        due = outreach.follow_ups_due(self.conn, 6)
        self.assertEqual([d["recipient"] for d in due], ["hr-j1@acme.in"])   # j2 got a reply
        self.assertEqual(outreach.follow_ups_due(self.conn, 8), [])          # not yet 8 days

        sent = []
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "can_read", return_value=True), \
                mock.patch.object(config, "load_profile", return_value={"personal": {"full_name": "Nitin"}}), \
                mock.patch.object(gmail, "send_email", side_effect=lambda *a, **k: sent.append((a, k)) or
                                  {"id": "x", "thread_id": k["thread_id"], "message_id": "<new@gmail.com>"}):
            self.assertEqual(outreach.send_follow_ups(), ["hr-j1@acme.in"])
            self.assertEqual(outreach.send_follow_ups(), [])                    # never a second reminder
        (to, subject, body), kw = sent[0]
        self.assertEqual((to, subject), ("hr-j1@acme.in", "Re: Application for Data Analyst"))
        self.assertTrue(body.startswith("Dear Priya Shah,\n\nI wanted to follow up"))
        self.assertEqual(kw, {"thread_id": "t-j1", "in_reply_to": "<m-j1@gmail.com>"})  # a reply in the same thread

    def test_one_reminder_per_job_and_only_to_hiring_contacts(self):
        """Seen on the server: three reminders to one company (careers@, brands@, creators@) and one to info@."""
        old = (datetime.now() - timedelta(days=7)).isoformat(timespec="seconds")
        db.insert(self.conn, job_id="f1", url="u", title="AI Engineer", company="Fancall", role="da", status="applied")
        db.insert(self.conn, job_id="s1", url="u", title="Data Analyst", company="Staff-Link", role="da", status="applied")
        for jid, to in (("f1", "careers@fancall.in"), ("f1", "brands@fancall.in"), ("f1", "creators@fancall.in"),
                        ("s1", "info@staff-link.eu")):
            db.log_outreach(self.conn, job_id=jid, company="x", channel="email", recipient=to, subject="Application",
                            body="Dear Team,\n\nHi.", status="sent", gmail_thread="t", message_id="<m@x>")
        self.conn.execute("UPDATE outreach SET created_at=?", (old,))
        self.conn.commit()
        sent = []
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "can_read", return_value=True), \
                mock.patch.object(config, "load_profile", return_value={"personal": {"full_name": "Nitin"}}), \
                mock.patch("jobbot.automation.contacts._own_details", return_value=(set(), set())), \
                mock.patch.object(gmail, "send_email", side_effect=lambda to, *a, **k: sent.append(to) or
                                  {"id": "x", "thread_id": "t", "message_id": "<n@x>"}):
            outreach.send_follow_ups()
            outreach.send_follow_ups()   # decided once: nothing more the next time
        self.assertEqual(sorted(sent), ["careers@fancall.in", "hr-j1@acme.in"])
        skipped = dict(self.conn.execute("SELECT recipient, error FROM outreach WHERE status='skipped'").fetchall())
        self.assertEqual(skipped["brands@fancall.in"], "a reminder already went to another address for this job")
        self.assertEqual(skipped["info@staff-link.eu"], "not a hiring contact")

    def test_old_email_is_found_in_sent(self):
        """An email sent before AutoApply kept the thread: found in Sent and answered there, never a new email."""
        self.conn.execute("UPDATE outreach SET gmail_thread=NULL, message_id=NULL")
        self.conn.commit()
        sent, looked = [], []
        found = lambda to, subject: looked.append((to, subject)) or {"thread_id": "t-old", "message_id": "<old@gmail.com>"}
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "can_read", return_value=True), \
                mock.patch.object(config, "load_profile", return_value={"personal": {"full_name": "Nitin"}}), \
                mock.patch.object(gmail, "find_sent", side_effect=found), \
                mock.patch.object(gmail, "send_email", side_effect=lambda *a, **k: sent.append(k) or
                                  {"id": "x", "thread_id": k["thread_id"], "message_id": "<new@gmail.com>"}):
            self.assertEqual(outreach.send_follow_ups(), ["hr-j1@acme.in"])
        self.assertEqual(looked, [("hr-j1@acme.in", "Application for Data Analyst")])
        self.assertEqual(sent, [{"thread_id": "t-old", "in_reply_to": "<old@gmail.com>"}])
        kept = self.conn.execute("SELECT gmail_thread, message_id FROM outreach WHERE job_id='j1' AND follow_up_of IS NULL").fetchone()
        self.assertEqual(tuple(kept), ("t-old", "<old@gmail.com>"))  # remembered for next time

    def test_not_in_sent_means_no_follow_up(self):
        self.conn.execute("UPDATE outreach SET gmail_thread=NULL, message_id=NULL")
        self.conn.commit()
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "can_read", return_value=True), \
                mock.patch.object(config, "load_profile", return_value={"personal": {"full_name": "Nitin"}}), \
                mock.patch.object(gmail, "find_sent", return_value=None), \
                mock.patch.object(gmail, "send_email") as send:
            self.assertEqual(outreach.send_follow_ups(), [])
            self.assertEqual(outreach.send_follow_ups(), [])   # decided once, not looked up on every check
        send.assert_not_called()
        row = self.conn.execute("SELECT status, error FROM outreach WHERE follow_up_of IS NOT NULL").fetchone()
        self.assertEqual(row["status"], "skipped")
        self.assertIn("not in Gmail Sent", row["error"])

    def test_find_sent_takes_the_first_email(self):
        """In Sent, the email with exactly this subject (not a later "Re:"), oldest first."""
        msgs = {"new": {"threadId": "t", "payload": {"headers": [{"name": "Subject", "value": "Re: Application"},
                                                                  {"name": "Message-ID", "value": "<re@x>"}]}},
                "old": {"threadId": "t", "payload": {"headers": [{"name": "Subject", "value": "Application"},
                                                                  {"name": "Message-ID", "value": "<first@x>"}]}}}
        api = mock.MagicMock()
        api.users().messages().list.return_value = "list"
        api.users().messages().get.side_effect = lambda userId, id, **k: id
        run = lambda req: {"messages": [{"id": "new"}, {"id": "old"}]} if req == "list" else msgs[req]
        with mock.patch.object(gmail, "_gmail", return_value=api), mock.patch.object(gmail, "_execute", side_effect=run):
            self.assertEqual(gmail.find_sent("hr@acme.in", "Application"), {"thread_id": "t", "message_id": "<first@x>"})
            q = api.users().messages().list.call_args.kwargs["q"]
            self.assertEqual(q, 'in:sent to:hr@acme.in subject:"Application"')
            self.assertIsNone(gmail.find_sent("hr@acme.in", ""))

    def test_nothing_without_reply_detection(self):
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "can_read", return_value=False), \
                mock.patch.object(gmail, "send_email") as send:
            self.assertEqual(outreach.send_follow_ups(), [])
        send.assert_not_called()

    def test_reply_headers(self):
        msg = gmail.build_email("hr@acme.in", "Re: X", "Body", sender="me@gmail.com", in_reply_to="<m@gmail.com>")
        self.assertEqual((msg["In-Reply-To"], msg["References"]), ("<m@gmail.com>", "<m@gmail.com>"))
        self.assertTrue(msg["Message-ID"].endswith("@gmail.com>"))


if __name__ == "__main__":
    unittest.main()


class NoFollowUpAfterLeftTest(FollowUpTest):
    def test_no_reminder_to_someone_who_left(self):
        db.stop_emailing(self.conn, "hr-j1@acme.in", "said they no longer work at Acme or are not in this role")
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "can_read", return_value=True), \
                mock.patch.object(config, "load_profile", return_value={"personal": {"full_name": "Nitin"}}), \
                mock.patch.object(gmail, "send_email", return_value={}) as send:
            outreach.send_follow_ups()
        self.assertNotIn("hr-j1@acme.in", [c.args[0] for c in send.call_args_list])
        row = self.conn.execute("SELECT status, error FROM outreach WHERE follow_up_of IS NOT NULL AND recipient='hr-j1@acme.in'").fetchone()
        self.assertEqual(row["status"], "skipped")
        self.assertIn("no longer work at Acme", row["error"])


class SpamSafetyTest(FollowUpTest):  # noqa: the FollowUpTest checks run again here, with spacing in place
    """Recruiter emails go from your own Gmail. What makes spam filters suspicious: bursts (follow-ups went out
    seconds apart) and mail to addresses that bounce. Follow-ups are spaced; a bounced address is never emailed again."""

    def both_waiting(self):
        db.update(self.conn, "j2", stage=None)  # both jobs waiting for an answer

    def follow_up(self):
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "can_read", return_value=True), \
                mock.patch.object(config, "load_profile", return_value={"personal": {"full_name": "Nitin"}}), \
                mock.patch.object(gmail, "send_email", side_effect=lambda *a, **k: {"thread_id": "t", "message_id": "<x>"}) as send:
            outreach.send_follow_ups()
        return [c.args[0] for c in send.call_args_list]

    def test_follow_ups_are_spaced(self):
        self.both_waiting()
        self.assertEqual(sorted(self.follow_up()), ["hr-j1@acme.in", "hr-j2@acme.in"])
        # the first follow-up comes a week after the last email (no wait); the second waits about 3 minutes
        self.assertEqual(len(self.waits), 1)
        self.assertGreaterEqual(self.waits[0], outreach.FOLLOW_UP_GAP - 5)

    def test_a_bounced_address_is_never_emailed_again(self):
        self.both_waiting()
        bounce = {"id": "b1", "from": "Mail Delivery Subsystem <mailer-daemon@googlemail.com>", "received": 1.7e9,
                  "subject": "Delivery Status Notification (Failure)",
                  "text": "Address not found Your message wasn't delivered to hr-j1@acme.in because the address couldn't "
                          "be found. The response was: 550 5.1.1 The email account that you tried to reach does not exist."}
        delay = {"id": "b2", "from": "mailer-daemon@googlemail.com", "received": 1.7e9,
                 "subject": "Delivery Status Notification (Delay)",
                 "text": "Message not delivered yet to hr-j2@acme.in. Gmail will keep trying for 47 more hours."}
        with mock.patch.object(gmail, "can_read", return_value=True), \
                mock.patch.object(gmail, "search", side_effect=lambda q, max_results, skip: [e for e in (bounce, delay) if not skip(e["id"])]) as search:
            self.assertEqual(outreach.check_bounces(), ["hr-j1@acme.in"])
            self.assertEqual(outreach.check_bounces(), [])                       # each message is read once
        self.assertIn("mailer-daemon", search.call_args.args[0])
        self.assertIn("bounced", db.no_email_reason(self.conn, "hr-j1@acme.in"))
        self.assertEqual(db.no_email_reason(self.conn, "hr-j2@acme.in"), "")     # a delay is not a bounce
        self.assertEqual(self.follow_up(), ["hr-j2@acme.in"])                    # no reminder to the dead address

    def test_an_email_you_send_yourself_goes_at_once(self):
        db.save_contact(self.conn, job_id="j1", company="Acme", kind="email", value="priya@acme.in", source="post")
        resume = config.RESUME_DIR / "R.docx"
        resume.parent.mkdir(parents=True, exist_ok=True)
        resume.write_bytes(b"PK")
        db.update(self.conn, "j1", resume="R.docx")
        self.conn.execute("UPDATE outreach SET created_at=?", (datetime.now().isoformat(timespec="seconds"),))  # just emailed
        self.conn.commit()
        with mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "send_email", return_value={"thread_id": "t", "message_id": "<y>"}), \
                mock.patch.object(config, "load_profile", return_value={"personal": {"full_name": "Nitin"}}):
            self.assertEqual(outreach.send_to("j1", "priya@acme.in")["outcome"], "sent")
        self.assertEqual(self.waits, [])
