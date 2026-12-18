"""Reply detection: narrow searches, matching emails to applications, forward-only moves, each email once."""
import time
import unittest
from unittest import mock

from jobbot.ai import replies
from jobbot.core import db
from tests.helpers import temp_db


def email(mid, sender, subject, text=""):
    return {"id": mid, "thread_id": mid, "from": sender, "subject": subject, "received": time.time() - 3600, "text": text}


class RepliesTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        for jid, company, title in [("1", "Cremisoft AI", "Associate AI Engineer"), ("2", "Daice Labs", "Data Analyst")]:
            db.insert(self.conn, job_id=jid, title=title, company=company, resume="SDE.docx")
            db.update(self.conn, jid, status="applied")
        db.save_contact(self.conn, job_id="1", company="Cremisoft AI", kind="email", value="hr@cremisoft.com", source="post")

    def tearDown(self):
        self.conn.close()

    def test_turn_on_is_available_on_the_web_version(self):
        from jobbot.api.routes import tracker
        from jobbot.core import config
        env = {"GOOGLE_CLIENT_ID": "id", "GOOGLE_CLIENT_SECRET": "secret"}
        with mock.patch.object(config, "SERVER_MODE", True), mock.patch.dict("os.environ", env):
            self.assertTrue(tracker.tracker()["replies"]["credentials"])  # Google sign-in, no credentials.json
        with mock.patch.object(config, "SERVER_MODE", True), mock.patch.dict("os.environ", {"GOOGLE_CLIENT_ID": ""}):
            self.assertFalse(tracker.tracker()["replies"]["credentials"])

    def test_queries_are_narrow(self):
        jobs = replies.applications(self.conn)
        qs = replies.queries(jobs, 10)
        self.assertTrue(qs[0].startswith("from:(jobs-noreply@linkedin.com"))
        self.assertTrue(any("cremisoft.com" in q for q in qs))
        self.assertTrue(any('"Daice Labs"' in q for q in qs))
        self.assertTrue(all("newer_than:10d" in q for q in qs))

    def test_matching_and_forward_only(self):
        jobs = replies.applications(self.conn)
        self.assertEqual([j["job_id"] for j in replies.candidates(email("a", "HR <hr@cremisoft.com>", "Next steps"), jobs)], ["1"])
        self.assertEqual([j["job_id"] for j in replies.candidates(email("b", "jobs-noreply@linkedin.com", "Your application to Data Analyst at Daice Labs"), jobs)], ["2"])
        self.assertEqual(replies.candidates(email("c", "news@shop.com", "Big sale"), jobs), [])
        self.assertTrue(replies.should_move("applied", "interview"))
        self.assertTrue(replies.should_move("interview", "rejected"))
        self.assertFalse(replies.should_move("interview", "replied"))
        self.assertFalse(replies.should_move("offer", "rejected"))

    def test_scan_moves_cards_once(self):
        inbox = [email("m1", "Priya <hr@cremisoft.com>", "Interview invitation", "We would like to schedule an interview."),
                 email("m2", "jobs-noreply@linkedin.com", "Your application was viewed by Daice Labs"),
                 email("m3", "promo@store.com", "Sale")]
        verdicts = {"m1": {"job_id": "1", "stage": "interview", "summary": "Interview invitation for next week"},
                    "m2": {"job_id": "2", "stage": "none", "summary": "Application viewed"}}
        calls = []

        def fake_ask(system, user, purpose="agent"):
            mid = "m1" if "Interview invitation" in user else "m2"
            calls.append(mid)
            return verdicts[mid]

        with mock.patch.object(replies.gmail, "can_read", return_value=True), \
             mock.patch.object(replies.gmail, "search",
                               side_effect=lambda q, max_results, skip: [e for e in inbox if not skip(e["id"])]), \
             mock.patch.object(replies.llm, "ask_json", side_effect=fake_ask), \
             mock.patch.object(replies.notify, "alert"):
            result = replies.scan()
            self.assertEqual([m["job_id"] for m in result["moved"]], ["1"])
            row = db.get(self.conn, "1")
            self.assertEqual((row["stage"], row["stage_source"]), ("interview", "email"))
            self.assertIn("Interview invitation", row["notes"])
            self.assertIsNone(db.get(self.conn, "2")["stage"])          # "viewed" is not a reply
            self.assertNotIn("m3", calls)                                # unrelated mail never reaches the AI
            again = replies.scan()                                       # every email is read once
            self.assertEqual((again["checked"], again["moved"]), (0, []))
        self.assertEqual(len(calls), 2)

    def test_progress_is_reported_while_reading(self):
        inbox = [email("p1", "hr@cremisoft.com", "Interview with Cremisoft AI"),
                 email("p2", "hr@cremisoft.com", "Next steps at Cremisoft AI")]
        seen = []
        with mock.patch.object(replies.gmail, "can_read", return_value=True), \
             mock.patch.object(replies.gmail, "search",
                               side_effect=lambda q, max_results, skip: [e for e in inbox if not skip(e["id"])]), \
             mock.patch.object(replies.llm, "ask_json", return_value={"job_id": "1", "stage": "none", "summary": ""}), \
             mock.patch.object(replies.notify, "alert"):
            replies.scan(progress=lambda done, total: seen.append((done, total)))
        self.assertEqual(seen, [(0, 2), (1, 2)])


if __name__ == "__main__":
    unittest.main()


class LeftTheRoleTest(unittest.TestCase):
    """Seen on the Tracker: "Sender is no longer at the company and directs to support" moved the card to Replied, and
    the bot could have emailed that person again. Now the address goes on the do-not-email list and the card stays."""

    def setUp(self):
        self.conn = temp_db()
        db.insert(self.conn, job_id="1", title="Backend Engineer", company="Jobgether", resume="SDE.docx")
        db.update(self.conn, "1", status="applied")
        db.save_contact(self.conn, job_id="1", company="Jobgether", kind="email", value="sam@jobgether.com", source="post")

    def tearDown(self):
        self.conn.close()

    def test_never_emailed_again_and_the_card_stays(self):
        from jobbot.automation import outreach
        inbox = [email("m1", "Sam <Sam@Jobgether.com>", "Re: Backend Engineer", "I no longer work at Jobgether, write to support.")]
        verdict = {"job_id": "1", "stage": "replied", "left": True, "summary": "Sender is no longer at the company"}
        with mock.patch.object(replies.gmail, "can_read", return_value=True), \
             mock.patch.object(replies.gmail, "search", side_effect=lambda q, max_results, skip: [e for e in inbox if not skip(e["id"])]), \
             mock.patch.object(replies.llm, "ask_json", return_value=verdict), \
             mock.patch.object(replies.notify, "alert"):
            self.assertEqual(replies.scan()["moved"], [])
        self.assertIsNone(db.get(self.conn, "1")["stage"])                       # not "Replied"
        self.assertIn("Jobgether", db.no_email_reason(self.conn, "sam@jobgether.com"))
        with mock.patch.object(outreach.gmail, "send_email") as send:
            r = outreach.send_email(self.conn, dict(db.get(self.conn, "1")), {"value": "sam@jobgether.com", "name": ""},
                                    {}, {}, {"daily_cap": 10})
        self.assertEqual(r["outcome"], "left")
        send.assert_not_called()

    def test_earlier_replies_are_read_once(self):
        db.save_reply_scan(self.conn, message_id="old", sender="Sam <sam@jobgether.com>", received_at="", job_id="1",
                           stage="replied", summary="Sender is no longer at the company and directs to support.")
        db.save_reply_scan(self.conn, message_id="old2", sender="hr@acme.com", received_at="", job_id="1",
                           stage="interview", summary="Interview on Monday")
        self.conn.execute("PRAGMA user_version = 1")
        self.conn.commit()
        db._migrate(self.conn)
        self.assertEqual(list(db.no_email_list(self.conn)), ["sam@jobgether.com"])
