"""Two switched-on resumes with almost the same job titles find the same jobs. The resume whose search runs first must
not decide alone: a job is left out only when no resume's rules allow it, the AI's best pick is sent when its years
limit allows the job, and otherwise another resume that allows it is used."""
import unittest

from jobbot import pipeline
from jobbot.ai import scorer
from jobbot.core import config, db
from tests.helpers import temp_db


def role(name, resume, max_years=1, places=("India",), exclude=()):
    return config.Role(name=name, resume=resume, titles=["Data Analyst"], job_types=["full_time"], min_years=0,
                       max_years=max_years, locations=[config.Location(p, ["onsite"]) for p in places],
                       posted_within_hours=24, exclude_title_words=list(exclude))


FRESHER = role("Fresher", "Analyst_Fresher.docx", max_years=0, exclude=("sales",))
EXPERIENCED = role("Experienced", "Analyst_2yrs.docx", max_years=3, places=("Bengaluru",))
ROLES = [FRESHER, EXPERIENCED]


class BestResumeTest(unittest.TestCase):
    def test_a_job_one_resume_would_drop_is_kept_for_the_other(self):
        check = lambda r: scorer.years_filter("We need 2+ years of experience in SQL.", r)  # noqa: E731
        self.assertEqual(pipeline.first_fit(ROLES, FRESHER, check), (EXPERIENCED, None))  # found by Fresher
        words = lambda r: scorer.prefilter("Sales Data Analyst", "Acme", r, [])  # noqa: E731
        self.assertEqual(pipeline.first_fit(ROLES, FRESHER, words)[0], EXPERIENCED)        # its own title rule
        # the resume that found it is kept when its rules allow the job
        self.assertEqual(pipeline.first_fit(ROLES, EXPERIENCED, lambda r: None), (EXPERIENCED, None))
        # dropped only when every resume's rules leave it out, with the finder's reason
        role_, reason = pipeline.first_fit(ROLES, FRESHER, lambda r: scorer.years_filter("Needs 6+ years of experience.", r))
        self.assertEqual((role_, reason), (FRESHER, "asks for 6+ years"))

    def test_the_ai_pick_is_sent_when_its_years_allow_it(self):
        self.assertIs(pipeline.resume_for(ROLES, "Analyst_2yrs.docx", "Fresher", 2), EXPERIENCED)
        self.assertIs(pipeline.resume_for(ROLES, "Analyst_Fresher.docx", "Experienced", 0), FRESHER)
        # the AI picked the fresher resume for a 2-year job: the one that allows it goes out instead
        self.assertIs(pipeline.resume_for(ROLES, "Analyst_Fresher.docx", "Fresher", 2), EXPERIENCED)
        self.assertIsNone(pipeline.resume_for(ROLES, "Analyst_2yrs.docx", "Fresher", 5))  # too senior for both

    def test_saved_with_the_chosen_resume_and_kept_in_the_queue(self):
        conn = temp_db()
        settings = {"min_match_score": 60, "easy_apply_only": True}
        for jid in ("j1", "j2", "j3"):
            db.insert(conn, job_id=jid, url="u", title="Data Analyst", company="Acme", location="Pune, India",
                      role="Fresher", resume="Analyst_Fresher.docx", apply_type="easy", status="new", found_in="India")
        rows = {r["job_id"]: r for r in conn.execute("SELECT * FROM jobs")}
        pipeline.apply_score(conn, rows["j1"], {"match_score": 85, "required_years": 2,
                                                "best_resume": "Analyst_2yrs.docx", "reason": "SQL, 2 years"}, ROLES, settings)
        pipeline.apply_score(conn, rows["j2"], {"match_score": 80, "required_years": 0,
                                                "best_resume": "Analyst_Fresher.docx"}, ROLES, settings)
        pipeline.apply_score(conn, rows["j3"], {"match_score": 90, "required_years": 5,
                                                "best_resume": "Analyst_2yrs.docx"}, ROLES, settings)
        got = {j: tuple(db.get(conn, j)[k] for k in ("status", "resume", "role")) for j in ("j1", "j2", "j3")}
        self.assertEqual(got["j1"], ("scored", "Analyst_2yrs.docx", "Experienced"))
        self.assertEqual(got["j2"], ("scored", "Analyst_Fresher.docx", "Fresher"))
        self.assertEqual(got["j3"][0], "filtered")                                  # too senior for every resume
        # a later queue check keeps j1: found in India by the other resume, now sent with Analyst_2yrs
        self.assertEqual(pipeline.drop_outside_places(conn, ROLES), 0)
        self.assertEqual(db.get(conn, "j1")["status"], "scored")
        conn.close()

    def test_a_made_up_resume_name_falls_back_to_the_one_that_found_the_job(self):
        from unittest import mock
        reply = {"results": [{"job_id": "j1", "match_score": 70, "best_resume": "Resume_final(2).docx"}]}
        with mock.patch("jobbot.ai.llm.ask_json", return_value=reply):
            out = scorer.score_jobs([{"job_id": "j1", "title": "t", "company": "c", "location": "", "description": "",
                                      "resume": "Analyst_2yrs.docx"}], {}, ["Analyst_Fresher.docx", "Analyst_2yrs.docx"])
        self.assertEqual(out["j1"]["best_resume"], "Analyst_2yrs.docx")


if __name__ == "__main__":
    unittest.main()
