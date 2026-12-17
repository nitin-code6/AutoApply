"""Seen on the server: Gemini was overloaded, the run switched models, then one call never answered. The run sat on
"switching to gemini-flash-latest" for good, Stop did nothing and Start said it was already running.
Now: Stop ends a run within a second even mid-call, a call that never answers moves on to the next model, and Start
always works again after Stop."""
import threading
import time
import unittest
from unittest import mock

from jobbot.ai import llm
from jobbot.api import state as run_state
from jobbot.core import config, runtime
from tests.helpers import temp_db


def hang(*_):  # a server that never answers
    threading.Event().wait(30)
    return '{"late": true}'


class StopDuringAICallTest(unittest.TestCase):
    def setUp(self):
        temp_db()
        self._providers = dict(llm._PROVIDERS)
        self._settings = llm._llm_settings
        llm._windows.clear()
        llm._busy_until.clear()
        llm._llm_settings = lambda: {"scoring_model": "lite-a", "scoring_models": ["lite-a", "lite-b"],
                                     "agent_model": "flash-a", "agent_models": ["flash-a"],
                                     "default_limits": {"rpm": 100, "rpd": 100}}
        config.set_env({"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "x", "GROQ_API_KEY": ""})

    def tearDown(self):
        llm._PROVIDERS.update(self._providers)
        llm._llm_settings = self._settings
        runtime.stop_for(0).clear()

    def test_stop_ends_a_run_while_the_ai_call_hangs(self):
        llm._PROVIDERS["gemini"] = hang
        number, token = runtime.begin_run(), runtime.in_run.set(True)
        threading.Timer(0.5, runtime.stop_for(0).set).start()   # the user presses Stop
        started = time.time()
        try:
            with self.assertRaises(runtime.StopRequested):
                llm.ask_json("s", "u", purpose="scoring")
        finally:
            runtime.in_run.reset(token)
            runtime.run_number.reset(number)
        self.assertLess(time.time() - started, 3)                  # within a second, not after the call

    def test_a_call_that_never_answers_moves_to_the_next_model(self):
        calls = []

        def reply(model, *_):
            calls.append(model)
            if model == "lite-a":
                return hang()
            return '{"model": "%s"}' % model
        llm._PROVIDERS["gemini"] = reply
        with mock.patch.object(llm, "CALL_TIMEOUT", 1), mock.patch("builtins.print") as out:
            self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"model": "lite-b"})
        self.assertEqual(calls, ["lite-a", "lite-b"])
        self.assertIn("lite-a is busy right now, switching to lite-b", " ".join(str(c) for c in out.call_args_list))

    def test_a_newer_run_ends_an_older_stuck_one(self):
        old = runtime.begin_run()
        token = runtime.in_run.set(True)
        try:
            runtime.check_stop()                                     # still the current run
            new = runtime.run_number.set(runtime._runs[0] + 1)       # what the next run's begin_run does
            runtime._runs[0] += 1
            runtime.run_number.reset(new)
            with self.assertRaises(runtime.StopRequested):           # the old one ends at its next check
                runtime.check_stop()
        finally:
            runtime.in_run.reset(token)
            runtime.run_number.reset(old)


class StartAfterStopTest(unittest.TestCase):
    def test_start_works_again_after_stop_even_if_the_old_run_never_ends(self):
        st = run_state.state_for(0)
        st.update(running=True, stop_at=None, run_id=7)
        with mock.patch.object(run_state, "spawn"), mock.patch.object(run_state.config, "WEB_ONLY", False):
            self.assertFalse(run_state.start_run("discover"))         # running, no Stop: refused
            st["stop_at"] = time.time()
            self.assertFalse(run_state.start_run("discover"))         # Stop just pressed: give it a moment
            st["stop_at"] = time.time() - run_state.STOP_GRACE - 1
            with mock.patch("builtins.print"):
                self.assertTrue(run_state.start_run("discover"))      # it never ended: the new run takes over
        self.assertEqual((st["running"], st["run_id"], st["stop_at"]), (True, 8, None))
        st.update(running=False)


if __name__ == "__main__":
    unittest.main()
