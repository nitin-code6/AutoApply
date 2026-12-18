"""Every contact links to where it was found; a number from a post belongs to who posted it, and notes greet them;
a question you skip is closed without saving anything."""
import unittest
from unittest import mock

from jobbot.ai import llm
from jobbot.automation import contacts, outreach
from jobbot.core import db
from tests.helpers import temp_db

POST = "https://www.linkedin.com/feed/update/urn:li:activity:7300000000000000001/"


class ContactSourceTest(unittest.TestCase):
    def find(self, pages, description=""):
        with mock.patch.object(contacts, "_own_details", return_value=(set(), set())):
            return contacts.find(None, {"job_id": "42", "company": "Acme", "description": description,
                                        "url": "https://www.linkedin.com/jobs/view/42/"},
                                 use_company_site=False, hunter_min_score=None, linkedin_pages=pages)

    def test_each_contact_has_the_page_it_came_from(self):
        pages = {"team": [{"name": "Priya Sharma", "title": "Recruiter", "profile": "https://www.linkedin.com/in/priya",
                           "contact": "priya.sharma@acme.com", "about": "", "posts": ""}]}
        found = {c["value"]: c for c in self.find(pages, "Call or WhatsApp 98123 45670")}
        self.assertEqual(found["+919812345670"]["url"], "https://www.linkedin.com/jobs/view/42/")
        self.assertEqual(found["priya.sharma@acme.com"]["url"], "https://www.linkedin.com/in/priya/overlay/contact-info/")

    def test_a_number_in_a_post_belongs_to_its_author(self):
        pages = {"team": [], "post_list": [{"url": POST, "author": "Rahul Verma", "author_title": "HR at Acme",
                                            "text": "Acme is hiring! WhatsApp me at 98123 45678"}]}
        phone = next(c for c in self.find(pages) if c["kind"] == "phone")
        self.assertEqual((phone["name"], phone["title"], phone["url"]), ("Rahul Verma", "HR at Acme", POST))

    def test_old_extension_posts_text_still_works(self):
        pages = {"team": [], "posts": "Acme is hiring, call 98123 45678",
                 "posts_url": "https://www.linkedin.com/search/results/content/?keywords=acme"}
        phone = next(c for c in self.find(pages) if c["kind"] == "phone")
        self.assertEqual((phone["name"], phone["url"]), ("", pages["posts_url"]))  # the hiring-posts search it was on

    def test_notes_greet_the_person_by_name(self):
        job = {"title": "Data Analyst", "company": "Acme", "url": "", "description": ""}
        with mock.patch.object(llm, "ask_json", return_value={"subject": "", "body": "Hi, I am Asha, applying for Data Analyst."}):
            note = outreach.draft(job, "whatsapp", "Rahul Verma", {}, {"personal": {}}, name="Rahul Verma")
        self.assertTrue(note["body"].startswith("Hi Rahul, I am Asha"))
        with mock.patch.object(llm, "ask_json", return_value={"subject": "", "body": "Hi Rahul, I am Asha (Data Analyst)."}):
            note = outreach.draft(job, "whatsapp", "Rahul Verma", {}, {"personal": {}}, name="Rahul Verma")
        self.assertTrue(note["body"].startswith("Hi Rahul, I am Asha"))        # already greeted: unchanged


class SkipQuestionTest(unittest.TestCase):
    def test_skipping_saves_nothing_and_skips_the_jobs_waiting_on_it(self):
        conn = temp_db()
        for job_id in ("1", "2"):
            db.insert(conn, job_id=job_id, title="Engineer", company="Acme", url="u")
            db.update(conn, job_id, status="needs_answer", error="question: What is your Japanese level?")
        qid = db.open_question(conn, "What is your Japanese level?", [], "1", "Acme")
        db.open_question(conn, "What is your Japanese level?", [], "2", "Acme")
        self.assertEqual(db.dismiss_question(conn, qid), 2)
        self.assertEqual(db.open_questions(conn), [])
        self.assertEqual(list(db.all_answers(conn)), [])
        self.assertEqual({db.get(conn, j)["status"] for j in ("1", "2")}, {"skipped"})
        conn.close()


if __name__ == "__main__":
    unittest.main()
