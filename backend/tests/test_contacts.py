import unittest
from unittest import mock

from jobbot.automation import contacts
from tests.helpers import temp_db

OWN = ({"me@gmail.com"}, {"8891079725"})


@mock.patch.object(contacts, "_own_details", return_value=OWN)
class ContactExtractionTest(unittest.TestCase):
    TEXT = ("Share your CV at talent.acquisition@acme.in or call/WhatsApp 98123 45670. Job ID 9876543210. "
            "Logo icon@2x.png. Me: me@gmail.com, +91 8891079725. noreply@acme.in. HR desk: +91-80-4123-4567.")

    def test_emails_skip_own_noreply_and_images(self, _):
        self.assertEqual(contacts.emails_in(self.TEXT), ["talent.acquisition@acme.in"])

    def test_phones_need_a_hint_and_skip_own(self, _):
        self.assertEqual(contacts.phones_in(self.TEXT), ["+919812345670", "+918041234567"])


class AddressRulesTest(unittest.TestCase):
    def test_role_addresses_use_whole_words(self):
        for e in ("careers@acme.com", "hr.team@acme.com", "talent-acquisition@x.in", "info@x.com"):
            self.assertTrue(contacts._is_role_address(e), e)
        self.assertFalse(contacts._is_role_address("tejashree.patil@techolution.com"))  # 'hr' inside a name

    def test_only_hiring_inboxes_and_people_count_as_job_contacts(self):
        for e in ("careers@acme.com", "hr@acme.com", "hr.team@acme.com", "talent-acquisition@x.in", "jobs@x.io",
                  "recruitment@x.com", "people.ops@x.com", "rahul.mehta@acme.com", "tejashree.patil@x.com"):
            self.assertTrue(contacts.is_job_contact(e), e)
        for e in ("info@acme.com", "support@acme.com", "contact.us@acme.com", "hello@x.io", "sales@x.com",
                  "customer.care@x.com", "office@x.com", "admin@x.com", "marketing@x.com", "enquiries@x.co.uk"):
            self.assertFalse(contacts.is_job_contact(e), e)

    def test_general_inboxes_on_the_company_site_are_skipped(self):
        site = ["info@acme.com", "support@acme.com", "careers@acme.com", "rahul.mehta@acme.com"]
        pages = {"team": [{"name": "Priya Sharma", "title": "Recruiter", "profile": "https://www.linkedin.com/in/priya",
                           "contact": "", "about": "Hiring!", "posts": ""}], "website": "https://acme.com"}
        with mock.patch.object(contacts, "_site_emails", return_value=site), \
                mock.patch.object(contacts, "_own_details", return_value=(set(), set())):
            found = contacts.find(None, {"job_id": "1", "company": "Acme", "description": ""},
                                  use_post_search=False, hunter_min_score=None, linkedin_pages=pages)
        emails = [c["value"] for c in found if c["kind"] == "email"]
        self.assertEqual(sorted(emails), ["careers@acme.com", "rahul.mehta@acme.com"])
        self.assertIn(("linkedin", "https://www.linkedin.com/in/priya"), [(c["kind"], c["value"]) for c in found])

    def test_names_from_personal_addresses_only(self):
        self.assertEqual(contacts._name_from_email("tejashree.patil@techolution.com"), "Tejashree Patil")
        self.assertEqual(contacts._name_from_email("careers@acme.com"), "")

    def test_email_is_tied_to_a_person_only_if_it_matches(self):
        self.assertFalse(contacts._matches("tejashree.patil@techolution.com", "Madhav K"))
        self.assertTrue(contacts._matches("madhav.k@techolution.com", "Madhav K"))


class EmailTest(unittest.TestCase):
    def test_resume_is_attached_and_signature_has_links(self):
        from jobbot.automation import outreach
        from jobbot.core import config
        from jobbot.integrations import gmail
        profile = {"personal": {"full_name": "A B", "phone_country_code": "+91", "phone": "9", "personal_email": "a@b.c",
                                "linkedin": "https://linkedin.com/in/x", "github": "https://github.com/x",
                                "portfolio": "https://x.dev"}}
        sig = outreach.signature(profile)
        for part in ("LinkedIn: https://linkedin.com/in/x", "GitHub: https://github.com/x", "Portfolio: https://x.dev"):
            self.assertIn(part, sig)
        temp_db().close()
        resume = config.RESUME_DIR / "Resume_SDE.docx"
        resume.write_bytes(b"PK resume")
        msg = gmail.build_email("hr@x.com", "Hi", "Body\n\n" + sig, [resume])
        files = [p.get_filename() for p in msg.iter_attachments()]
        self.assertEqual(files, [resume.name])
        self.assertIn("officedocument", next(msg.iter_attachments()).get_content_type())



class SendToAnotherContactTest(unittest.TestCase):
    """Send mail on HR contacts / job details: any email found for the job, once each, never a typed address."""

    def test_send_to_each_found_email_once(self):
        from pathlib import Path
        from jobbot.ai import resume_parser
        from jobbot.automation import outreach
        from jobbot.core import config, db
        from jobbot.integrations import gmail

        conn = temp_db()
        db.insert(conn, job_id="j1", url="u", title="Data Analyst", company="Acme", role="da", resume="Resume.docx",
                  status="applied")
        for addr in ("priya@acme.in", "rahul@acme.in"):
            db.save_contact(conn, job_id="j1", company="Acme", name="", title="", kind="email", value=addr,
                            source="LinkedIn post", auto_send=1)
        db.log_outreach(conn, job_id="j1", company="Acme", channel="email", recipient="priya@acme.in", status="sent",
                        subject="Application for Data Analyst", body="Dear Priya Shah,\n\nI have just applied.\n\nBest regards,")
        conn.close()
        sent = []
        with mock.patch.object(outreach, "job_resume", return_value=Path("Resume.docx")), \
                mock.patch.object(outreach, "draft", side_effect=AssertionError("the AI must not write a new note")), \
                mock.patch.object(gmail, "can_send", return_value=True), \
                mock.patch.object(gmail, "send_email", side_effect=lambda to, *a, **k: sent.append((to, *a[:2]))), \
                mock.patch.object(resume_parser, "load_index", return_value={}), \
                mock.patch.object(config, "load_profile", return_value={}):
            self.assertEqual(outreach.send_to("j1", "Rahul@acme.in")["outcome"], "sent")
            self.assertEqual(outreach.send_to("j1", "rahul@acme.in")["outcome"], "already")
            self.assertEqual(outreach.send_to("j1", "priya@acme.in")["outcome"], "already")
            self.assertEqual(outreach.send_to("j1", "guess@acme.in")["outcome"], "failed")  # not found for this job
        # The second HR gets the same email as the first, greeted by name.
        self.assertEqual(sent, [("rahul@acme.in", "Application for Data Analyst",
                                 "Dear Hiring Team,\n\nI have just applied.\n\nBest regards,")])

    def test_second_hr_greeted_by_name_from_address(self):
        from jobbot.automation import outreach
        conn = temp_db()
        db = __import__("jobbot.core.db", fromlist=["db"])
        db.log_outreach(conn, job_id="j2", company="Acme", channel="email", recipient="a@acme.in", status="sent",
                        subject="S", body="Dear Sonali Satpathy,\n\nSame note.")
        note = outreach.earlier_email(conn, "j2", {"value": "lipika.verma@acme.in", "name": ""})
        self.assertEqual(note, {"subject": "S", "body": "Dear Lipika Verma,\n\nSame note."})
        self.assertIsNone(outreach.earlier_email(conn, "other", {"value": "x@acme.in", "name": ""}))


class StricterFilterTest(unittest.TestCase):
    """Only addresses and numbers that reach someone hiring at this company are kept."""

    def setUp(self):
        self.patch = mock.patch.object(contacts, "_own_details", return_value=(set(), set()))
        self.patch.start()

    def tearDown(self):
        self.patch.stop()

    def test_job_boards_placeholders_and_fake_numbers(self):
        text = "Mail hr@acme.in, jobs@naukri.com, name@company.com, you@domain.in or priya@gmail.com"
        self.assertEqual(contacts.emails_in(text), ["hr@acme.in", "priya@gmail.com"])
        calls = "call 1800 123 4567, call +91 1860 500 5000, call 9999999999, call 9876543210, call 98123 45670"
        self.assertEqual(contacts.phones_in(calls), ["+919812345670"])

    def test_the_company_site_is_its_own_domain(self):
        self.assertTrue(contacts.same_site("hr@careers.acme.co.in", "https://www.acme.com/"))
        self.assertFalse(contacts.same_site("hello@webagency.com", "https://acme.com"))
        self.assertEqual([contacts._base(h) for h in ("careers.acme.co.in", "acme.com", "x.acme-group.io")],
                         ["acme", "acme", "acme-group"])

    def test_a_post_number_needs_the_company_close_by(self):
        text = "Acme is hiring! WhatsApp 9123456780 to apply. " + "x " * 400 + "Other Corp: call 9871234560"
        self.assertEqual([c["value"] for c in contacts._post_contacts(text, "Acme", None)], ["+919123456780"])

    def test_general_inboxes_and_other_peoples_addresses_are_skipped(self):
        job = {"job_id": "7", "company": "Acme", "description": "Questions: info@acme.in. CVs to careers@acme.in"}
        pages = {"team": [{"name": "Priya Shah", "title": "Recruiter", "profile": "https://www.linkedin.com/in/priya",
                           "posts": "Sharing a friend's opening: jobs@othercorp.com. Or write to priya.shah@acme.in"}]}
        found = [c["value"] for c in contacts.find(None, job, use_company_site=False, use_post_search=False,
                                                     hunter_min_score=None, linkedin_pages=pages) if c["kind"] == "email"]
        self.assertIn("careers@acme.in", found)
        self.assertIn("priya.shah@acme.in", found)
        self.assertNotIn("info@acme.in", found)
        self.assertNotIn("jobs@othercorp.com", found)

    def test_company_site_keeps_its_own_and_company_named_addresses(self):
        job = {"job_id": "8", "company": "Acme Analytics", "description": ""}
        site = ["careers@acme.in", "hello@pixelstudio.design", "jobs@acmeanalytics.com"]
        with mock.patch.object(contacts, "_site_emails", return_value=site):
            found = [c["value"] for c in contacts.find(None, job, use_company_site=True, use_post_search=False,
                                                         hunter_min_score=None,
                                                         linkedin_pages={"website": "https://acme.wixsite.com/home"})]
        self.assertIn("careers@acme.in", found)                 # named after the company
        self.assertIn("jobs@acmeanalytics.com", found)
        self.assertNotIn("hello@pixelstudio.design", found)     # the web agency that built the site


if __name__ == "__main__":
    unittest.main()


class SiteEmailsTest(unittest.TestCase):
    def test_a_mailto_contact_link_is_not_opened_as_a_page(self):
        """A "Contact" link to mailto:contact@acme.com gives its address; only web pages are opened."""
        opened = []
        page = mock.Mock()
        page.evaluate.side_effect = lambda js: ([["mailto:contact@acme.com", "Contact"], ["https://acme.com/careers", "Careers"]]
                                                if "a[href]')].map(a => [a.href" in js else ["contact@acme.com"])
        with mock.patch.object(contacts, "_text", side_effect=lambda p, url, *a: opened.append(url) or ""):
            found = contacts._site_emails(page, "https://acme.com")
        self.assertEqual(opened, ["https://acme.com", "https://acme.com/careers"])
        self.assertIn("contact@acme.com", found)
