"""Every recruiter email says which job it is about in the subject (with the job ID when there is one), in a short,
plain body with no padding; messy listing titles are cleaned first."""
import unittest
from unittest import mock

from jobbot.ai import llm
from jobbot.automation import outreach

JOB = {"title": "Data Analyst", "company": "Acme", "url": "https://www.linkedin.com/jobs/view/4376840024/",
       "description": "Requisition ID: REQ-7781. We need SQL.", "status": "applied"}
PROFILE = {"personal": {"full_name": "Asha K", "personal_email": "asha@example.com"}}


def drafted(reply, channel="email", job=JOB):
    with mock.patch.object(llm, "ask_json", return_value=reply) as ask:
        note = outreach.draft(job, channel, "Hiring Team", {"text": "SQL"}, PROFILE)
    return note, ask.call_args[0][1]


class JobRefTest(unittest.TestCase):
    def test_the_ai_gets_the_linkedin_id(self):
        _, prompt = drafted({"subject": "s", "body": "b"})
        self.assertIn("LinkedIn job ID: 4376840024", prompt)

    def test_a_note_naming_the_job_is_kept_as_written(self):
        body = "Dear Hiring Team,\n\nI applied for Data Analyst (REQ-7781) at Acme.\n\nBest regards,"
        note, _ = drafted({"subject": "Data Analyst REQ-7781", "body": body, "job_id": "REQ-7781"})
        self.assertTrue(note["body"].startswith(body.replace("Best regards,", outreach.RESUME_LINE + "\n\nBest regards,")))
        self.assertNotIn("Role:", note["body"])

    def test_no_extra_role_line_the_subject_says_which_job(self):
        """The body is never padded with a "Role: ..." line; the subject always carries the role and job ID."""
        note, _ = drafted({"subject": "Hello", "body": "Dear Team,\n\nI am interested.\n\nBest regards,"})
        self.assertNotIn("Role:", note["body"])
        self.assertIn("I am interested.\n\n" + outreach.RESUME_LINE + "\n\nBest regards,", note["body"])
        self.assertEqual(note["subject"], "Application: Data Analyst (Job ID 4376840024) - Asha K")  # never the AI's own

    def test_a_listing_written_like_a_social_post(self):
        """Emojis, "We're Hiring:" and a repeated company never reach the subject, the AI or the WhatsApp note."""
        title = "\U0001F680 We're Hiring: Founding Cloud & Platform Engineering Intern at Honest Cyber"
        job = {**JOB, "title": title, "company": "Honest Cyber", "url": "https://www.linkedin.com/jobs/view/4483647145/",
               "description": "Cloud."}
        body = "Hi Rahul,\n\nI applied for the Founding Cloud & Platform Engineering Intern role at Honest Cyber.\n\nBest regards,"
        note, prompt = drafted({"body": body, "job_id": ""}, job=job)
        role = "Founding Cloud & Platform Engineering Intern"
        self.assertEqual(note["subject"], f"Application: {role} (Job ID 4483647145) - Asha K")
        self.assertIn(f"Role (name it this way): {role}\n", prompt)
        self.assertNotIn("Role:", note["body"])
        wa = outreach.whatsapp_text(job, PROFILE, "Rahul")
        self.assertIn(f"I have applied for the {role} role at Honest Cyber (Job ID 4483647145).", wa)
        self.assertNotIn("Hiring", wa)
        for messy, clean in [("Urgent Hiring - Data Analyst | Remote", "Data Analyst"), ("Hiring Manager", "Hiring Manager"),
                             ("Looking for a Python Developer!", "Python Developer"), ("Data Analyst @ Acme", "Data Analyst"),
                             ("\u2705 Opening for Java Developer (Fresher)", "Java Developer (Fresher)"),
                             ("Software Engineer at Acme", "Software Engineer"), ("Sales Executive at Acme Corp", "Sales Executive")]:
            self.assertEqual(outreach.short_role(messy, "Acme"), clean, messy)

    def test_subject_and_role_for_a_long_listing_title(self):
        """A listing title with extras gives a short, clear subject, and the body that names the role gets no extra line."""
        job = {**JOB, "title": "AI Python Developer / Python AI Engineer - Immediate Joiners Needed", "description": "Python."}
        body = "Hi Roshan,\n\nI applied for the AI Python Developer role at Acme (Job ID 4376840024).\n\nBest regards,"
        note, prompt = drafted({"subject": "anything", "body": body, "job_id": ""}, job=job)
        self.assertEqual(note["subject"], "Application: AI Python Developer (Job ID 4376840024) - Asha K")
        self.assertNotIn("Role:", note["body"])
        self.assertIn("Role (name it this way): AI Python Developer", prompt)
        self.assertEqual([outreach.short_role(t) for t in ("SDE-1", "UI/UX Designer", "Data Analyst | Remote")],
                         ["SDE-1", "UI/UX Designer", "Data Analyst"])
        long = {"personal": {"full_name": "A" * 60}}
        self.assertLessEqual(len(outreach.email_subject(job, "4376840024", long)), 90)
        huge = outreach.email_subject({"title": "Engineer " * 20, "company": "Acme"}, "4376840024", long)
        self.assertLessEqual(len(huge), 90)
        self.assertTrue(huge.endswith("(Job ID 4376840024)"))  # the job ID is never cut off

    def test_every_email_mentions_the_resume_once(self):
        """The AI's own words about the attached resume are kept; with none, one plain line goes before the closing."""
        for body in ("Dear Team,\n\nI applied for Data Analyst (REQ-7781). Could you look at my resume (attached)?\n\nBest regards,",
                     "Dear Team,\n\nI applied for Data Analyst (REQ-7781).\nPlease find my resume attached.\n\nBest regards,"):
            note, prompt = drafted({"body": body, "job_id": "REQ-7781"})
            self.assertNotIn(outreach.RESUME_LINE, note["body"], body)
            self.assertTrue(note["body"].startswith(body), body)
        note, prompt = drafted({"body": "Dear Team,\n\nI applied for Data Analyst (REQ-7781).\n\nBest regards,", "job_id": "REQ-7781"})
        self.assertEqual(note["body"].count(outreach.RESUME_LINE), 1)
        self.assertIn(outreach.RESUME_LINE + "\n\nBest regards,", note["body"])
        self.assertNotIn("AVAILABILITY", prompt)          # the notice period is never part of the note
        # a filler opening, and the closing right under the text, as seen in a real email
        tight = "Dear Team,\n\nI am writing to apply for the Data Analyst role (REQ-7781).\nBest regards,"
        note, _ = drafted({"body": tight, "job_id": "REQ-7781"})
        self.assertIn("\n\nBest regards,", note["body"])
        self.assertIn("I have applied for the Data Analyst role", note["body"])
        note, _ = drafted({"body": "Hi Hiring Team,\n\nI applied for Data Analyst (REQ-7781).\n\nBest regards,", "job_id": "REQ-7781"})
        self.assertTrue(note["body"].startswith("Dear Hiring Team,"))

    def test_the_email_prompt_asks_for_a_short_plain_note(self):
        self.assertIn("60-90 words", outreach.DRAFT_PROMPT)
        self.assertIn("no bullet points", outreach.DRAFT_PROMPT)

    def test_bullet_points_stand_apart(self):
        body = "Hi,\n\nI applied for Data Analyst (REQ-7781) at Acme.\n- SQL reports for 3 teams.\n- Excel models.\nPlease review it.\n\nBest regards,"
        note, _ = drafted({"body": body, "job_id": "REQ-7781"})
        self.assertIn("at Acme.\n\n- SQL reports for 3 teams.\n- Excel models.\n\nPlease review it.", note["body"])

    def test_jobs_without_an_id(self):
        note, _ = drafted({"body": "Dear Team,\n\nI applied for the Data Analyst role at Acme.\n\nBest regards,"},
                          job={**JOB, "url": "", "description": "SQL."})
        self.assertEqual(note["subject"], "Application: Data Analyst - Asha K")
        self.assertNotIn("Job ID", note["body"])


if __name__ == "__main__":
    unittest.main()
