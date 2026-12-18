"""Seen in a user's log: Gemini overloaded for half an hour. Scoring 164 jobs tried the same busy models first on every
batch (each one 5-90 s wasted), and right after Stop a scheduled run started by itself.
Now: a busy model waits at the back of the line for 5 minutes, and a scheduled time that comes while your own run is
going (or that you stop) is covered, never started afterwards."""
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

from jobbot.ai import llm
from jobbot.api import scheduler
from jobbot.api import state as run_state
from jobbot.core import config, runtime
from tests.helpers import temp_db


class BusyModelWaitsTest(unittest.TestCase):
    def setUp(self):
        temp_db()
        self._providers = dict(llm._PROVIDERS)
        self._settings = llm._llm_settings
        self._wait = runtime.wait
        runtime.wait = lambda s: None
        llm._windows.clear()
        llm._busy_until.clear()
        llm._llm_settings = lambda: {"scoring_model": "lite-a", "scoring_models": ["lite-a", "lite-b"],
                                     "agent_model": "flash-a", "agent_models": ["flash-a"],
                                     "default_limits": {"rpm": 100, "rpd": 100}}
        config.set_env({"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "x", "GROQ_API_KEY": ""})
        self.calls = []

        def reply(model, *_):
            self.calls.append(model)
            if model in self.busy:
                raise RuntimeError("503 UNAVAILABLE. This model is currently experiencing high demand.")
            return '{"model": "%s"}' % model
        llm._PROVIDERS["gemini"] = reply

    def tearDown(self):
        llm._PROVIDERS.update(self._providers)
        llm._llm_settings = self._settings
        runtime.wait = self._wait
        llm._busy_until.clear()

    def test_a_busy_model_is_not_tried_first_on_every_batch(self):
        self.busy = {"lite-a"}
        with mock.patch("builtins.print"):
            for _ in range(5):                                   # five scoring batches in a row
                self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"model": "lite-b"})
        self.assertEqual(self.calls, ["lite-a", "lite-a"] + ["lite-b"] * 5)  # lite-a tried on the first batch only

    def test_it_comes_back_after_the_wait_or_when_nothing_else_answers(self):
        self.busy = {"lite-a"}
        with mock.patch("builtins.print"):
            llm.ask_json("s", "u", purpose="scoring")
            self.busy = set()
            llm._busy_until["lite-a"] = time.time() - 1          # 5 minutes later
            self.calls.clear()
            self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"model": "lite-a"})
            self.busy = {"lite-b", "flash-a"}                    # still tried when every other model is busy
            llm._busy_until["lite-a"] = time.time() + 300
            self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"model": "lite-a"})


class ScheduleAfterStopTest(unittest.TestCase):
    def setUp(self):
        temp_db().close()
        config.save_json("settings.json", {**config.load_settings(),
                                           "schedule": {"enabled": True, "times": [(datetime.now() - timedelta(minutes=5)).strftime("%H:%M")]}})
        self.user = mock.Mock(id=4242, disabled=False, email="u@example.com")
        self.user.workspace.return_value = config.workspace()

    def due(self):
        sched = config.load_settings()["schedule"]
        return scheduler.due_slots(sched["times"], datetime.now(), scheduler._done_slots())

    def test_a_time_that_comes_during_your_run_is_covered_by_it(self):
        st = run_state.state_for(self.user.id)
        st["running"] = True
        try:
            with mock.patch.object(run_state, "start_run") as start, mock.patch("builtins.print") as out:
                scheduler._check_user(self.user, datetime.now())
            self.assertEqual(self.due(), [])                     # covered: nothing starts when the run ends
            start.assert_not_called()
            self.assertIn("the run already going covers it", " ".join(str(c) for c in out.call_args_list))
        finally:
            st["running"] = False

    def test_stop_never_sets_off_a_scheduled_run(self):
        self.assertTrue(self.due())
        with mock.patch("builtins.print") as out:
            scheduler.cover_due_slots(self.user.id, why="you pressed Stop")
        self.assertEqual(self.due(), [])
        self.assertIn("you pressed Stop", " ".join(str(c) for c in out.call_args_list))
        with mock.patch.object(run_state, "start_run") as start:
            scheduler._check_user(self.user, datetime.now())
        start.assert_not_called()


    def test_a_skipped_daily_run_says_why_in_your_own_log(self):
        from jobbot.api import readiness
        with mock.patch.object(readiness, "first_problem", return_value="Upload at least one resume first."),                 mock.patch.object(run_state, "start_run") as start, mock.patch("builtins.print") as out:
            scheduler._check_user(self.user, datetime.now())
        start.assert_not_called()
        said = " ".join(str(c) for c in out.call_args_list)
        self.assertIn("run was skipped. Upload at least one resume first.", said)   # the line for their Activity log
        self.assertEqual(self.due(), [])                                          # and it is not retried every 30 s


class StaleJobsTest(unittest.TestCase):
    """Once a day per account, jobs left waiting too long move to Removed, and the Activity log says so."""

    def setUp(self):
        temp_db().close()
        self.user = mock.Mock(id=4545, disabled=False, email="s@example.com")
        self.user.workspace.return_value = config.workspace()
        scheduler._tidied.pop(self.user.id, None)

    def test_once_a_day_and_said(self):
        from jobbot.core import db
        with mock.patch.object(db, "remove_stale", return_value=4) as rm, mock.patch("builtins.print") as out:
            scheduler._remove_stale_jobs(self.user, {"remove_after_days": 7}, datetime.now())
            scheduler._remove_stale_jobs(self.user, {"remove_after_days": 7}, datetime.now())   # same day: nothing more
        rm.assert_called_once()
        self.assertIn("4 jobs found more than 7 days ago", " ".join(str(c) for c in out.call_args_list))
        scheduler._tidied.pop(self.user.id, None)
        with mock.patch.object(db, "remove_stale") as rm:
            scheduler._remove_stale_jobs(self.user, {"remove_after_days": 0}, datetime.now())   # 0 = never
        rm.assert_not_called()


class NewScheduleTest(unittest.TestCase):
    """Turning daily runs on (or adding a time) after that time has passed today never starts a run at once."""

    def setUp(self):
        temp_db().close()
        self.past = (datetime.now() - timedelta(minutes=20)).strftime("%H:%M")
        config.save_json("settings.json", {**config.load_settings(), "schedule": {"enabled": False, "times": [self.past]}})
        self.user = mock.Mock(id=4343, disabled=False, email="n@example.com")
        self.user.workspace.return_value = config.workspace()

    def save(self, schedule):
        from jobbot.api.routes import preferences
        from jobbot.core import accounts
        token = accounts.current_user.set(self.user)
        try:
            with mock.patch("builtins.print"):
                preferences.patch_settings({"schedule": schedule})
        finally:
            accounts.current_user.reset(token)

    def test_turning_it_on_waits_for_the_next_time(self):
        self.save({"enabled": True, "times": [self.past]})
        with mock.patch.object(run_state, "start_run") as start:
            scheduler._check_user(self.user, datetime.now())
        start.assert_not_called()

    def test_a_missed_time_of_a_schedule_already_on_is_still_caught_up(self):
        config.save_json("settings.json", {**config.load_settings(), "schedule": {"enabled": True, "times": [self.past]}})
        self.save({"enabled": True, "times": [self.past]})   # saved again unchanged: nothing is skipped
        sched = config.load_settings()["schedule"]
        self.assertTrue(scheduler.due_slots(sched["times"], datetime.now(), scheduler._done_slots()))


if __name__ == "__main__":
    unittest.main()
