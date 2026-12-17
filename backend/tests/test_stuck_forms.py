"""Found in real runs (December 2026): a search LinkedIn refused was never made up for, a date box was given the same
three values for 40 steps, the Easy Apply form that did not open waited for the user, and a job for another nationality
was tried again."""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from jobbot import pipeline
from jobbot.api import scheduler
from jobbot.automation import linkedin_public, remote_agent
from jobbot.core import config, db
from tests.helpers import temp_db


def date_page(refused):
    el = {"i": 5, "tag": "input", "type": "text", "label": "When can you start?"}
    return {"url": "https://www.linkedin.com/jobs/view/1/", "title": "Apply", "in_dialog": True, "text": "Additional questions",
            "errors": ["Invalid input"] if refused else [], "elements": [{**el, "invalid": True} if refused else el,
                                                                          {"i": 7, "tag": "button", "text": "Review"}]}


class FormTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        self.addCleanup(self.conn.close)
        db.insert(self.conn, job_id="1", url="u", title="Intern", company="Acme", role="da", status="scored", score=90,
                  apply_type="easy", resume="Resume.docx")
        self.agent = remote_agent.get(remote_agent.start(7, dict(db.get(self.conn, "1")), config.load_settings(), {}, {}), 7)

    def step(self, snap, *actions):
        with mock.patch("jobbot.ai.llm.ask_json", return_value={"actions": list(actions)}) as ask, mock.patch("builtins.print"):
            return self.agent.step(snap, ["done"]), ask

    def fill(self, value, refused=True):
        out, _ = self.step(date_page(refused), {"type": "fill", "i": 5, "value": value}, {"type": "click", "i": 7})
        return out["actions"][0]["value"] if "actions" in out else out["status"]

    def test_a_refused_date_is_written_another_way(self):
        self.assertEqual(self.fill("2026-12-17", refused=False), "2026-12-17")
        self.assertEqual(self.fill("17/12/2026"), "17/12/2026")      # the AI's own second try
        self.assertEqual(self.fill("17/12/2026"), "12/17/2026")      # the same again: month first, never tried before
        self.assertEqual(self.fill("2026-12-17"), "17-12-2026")

    def test_the_same_value_on_a_page_without_errors_stays(self):
        self.assertEqual(self.fill("2026-12-17", refused=False), "2026-12-17")
        self.assertEqual(self.fill("2026-12-17", refused=False), "2026-12-17")

    def test_a_page_that_keeps_coming_back_is_handed_over_early(self):
        results = [self.fill(f"answer {n}") for n in range(remote_agent.SAME_PAGE_LIMIT + 1)]
        self.assertEqual(results[-1], "needs_human")
        self.assertEqual(len([r for r in results if r != "needs_human"]), remote_agent.SAME_PAGE_LIMIT)
        self.assertIn("When can you start?", db.get(self.conn, "1")["error"])

    def test_the_form_that_never_opens_is_tried_later_without_the_ai(self):
        page = {"url": "https://www.linkedin.com/jobs/view/1/", "title": "Intern", "in_dialog": False, "text": "About the job", "errors": [],
                "elements": [{"i": 3, "tag": "input", "label": "Search"}, {"i": 22, "tag": "button", "text": "Easy Apply", "label": "Easy Apply to this job"}]}
        for _ in range(2):
            out, ask = self.step(page)
            self.assertEqual(out["actions"], [{"type": "click", "i": 22}])
            ask.assert_not_called()
        out, _ = self.step(page)
        self.assertEqual(out["status"], "failed")
        self.assertEqual(db.get(self.conn, "1")["status"], "failed")     # tried again on a later run, not "needs you"

    def test_reasons(self):
        for said in ("The Easy Apply dialog did not open after clicking the button.", "The Easy Apply form did not open",
                     "The Easy Apply modal loaded without any input fields or navigation controls."):
            self.assertTrue(db.linkedin_hiccup(said), said)
        for said in ("Job requires UAE National status, but candidate is an Indian citizen.", "Only US citizens can apply",
                     "The role requires an active security clearance"):
            self.assertTrue(db.not_eligible(said), said)
        for said in ("the LinkedIn page did not answer", "gave up after 40 steps", "The form requires a portfolio link", ""):
            self.assertFalse(db.not_eligible(said), said)
        with mock.patch("builtins.print"):
            self.agent.finish("failed", "Job requires UAE National status, but candidate is an Indian citizen.")
        self.assertEqual(db.get(self.conn, "1")["status"], "filtered")


class RefusedSearchTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        self.addCleanup(self.conn.close)

    def discover(self, answers, fresh_hours=1.2, places=("India",)):
        role = SimpleNamespace(name="r", resume="R.docx", posted_within_hours=168, titles=["Analyst"], exclude_title_words=[], min_years=0,
                               max_years=2, daily_limit=0, locations=[SimpleNamespace(name=p, work_types=["remote"]) for p in places])
        with mock.patch.object(config, "load_roles", return_value=[role]), mock.patch.object(pipeline.resume_parser, "build_index", return_value={}), \
                mock.patch.object(pipeline, "drop_outside_places"), mock.patch.object(pipeline, "pause"), \
                mock.patch.object(pipeline.runtime, "wait") as wait, mock.patch.object(pipeline, "_search", side_effect=answers) as search, \
                mock.patch("builtins.print"):
            pipeline.discover(self.conn, config.load_settings(), fresh_hours=fresh_hours)
        return search, wait

    def test_searched_again_after_a_pause(self):
        search, wait = self.discover([linkedin_public.Refused("LinkedIn answered 429"), []])
        self.assertEqual(search.call_count, 2)
        wait.assert_called_once_with(pipeline.REFUSED_WAIT)
        self.assertFalse(pipeline._missed_file().exists())

    def test_still_refusing_the_rest_is_left_for_the_next_check(self):
        refused = linkedin_public.Refused("LinkedIn answered 429")
        search, _ = self.discover([refused] * 5, places=("India", "Delhi", "Pune"))
        self.assertEqual(search.call_count, 4)    # three searches, then only one more
        self.assertTrue(pipeline._missed_file().exists())

    def test_every_job_refused_waits_only_once(self):
        cards = [{"job_id": str(n), "title": "Analyst", "company": f"C{n}", "location": "India"} for n in range(5)]
        with mock.patch.object(linkedin_public, "get_job", side_effect=linkedin_public.Refused("LinkedIn answered 429")) as job:
            _, wait = self.discover([cards])
        self.assertEqual(job.call_count, 6)      # five jobs, and one of them asked twice
        wait.assert_called_once_with(pipeline.REFUSED_WAIT)
        self.assertTrue(pipeline._missed_file().exists())     # the next hourly check finds them again

    def test_the_missed_time_is_kept_when_a_check_could_not_start(self):
        pipeline._missed_file().parent.mkdir(parents=True, exist_ok=True)
        pipeline._missed_file().write_text("2026-12-17T10:00:00", encoding="utf-8")
        user = SimpleNamespace(id=7)
        for started in (False, True):
            with mock.patch.object(scheduler.state, "state_for", return_value={"running": False}), \
                    mock.patch.object(scheduler.state, "any_running", return_value=False), \
                    mock.patch.object(scheduler.readiness, "first_problem", return_value=None), \
                    mock.patch.object(scheduler, "hourly_window", return_value=1.2), \
                    mock.patch.object(scheduler.state, "start_run", return_value=started) as run, mock.patch("builtins.print"):
                scheduler._maybe_hourly_check(user, {"hourly_check": True}, datetime(2026, 12, 17, 12, 0))
            self.assertGreater(run.call_args.kwargs["fresh_hours"], 2)
            self.assertEqual(pipeline._missed_file().exists(), not started)

    def test_refused_twice_the_next_check_looks_back_further(self):
        refused = linkedin_public.Refused("LinkedIn answered 429")
        self.discover([refused, refused])
        now = datetime.now() + timedelta(hours=1)
        self.assertAlmostEqual(scheduler._with_missed(1.2, now), 1 + 1.2 + 10 / 60, places=1)
        self.assertEqual(scheduler._with_missed(1.2, now + timedelta(days=3)), 24)
        pipeline._missed_file().unlink()
        self.assertEqual(scheduler._with_missed(1.2, now), 1.2)


if __name__ == "__main__":
    unittest.main()
