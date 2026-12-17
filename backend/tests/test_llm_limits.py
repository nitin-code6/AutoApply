import time
import unittest

from jobbot.ai import llm
from jobbot.core import config, db, runtime
from tests.helpers import temp_db


class RateLimitTest(unittest.TestCase):
    def setUp(self):
        temp_db()
        self._providers = dict(llm._PROVIDERS)
        self._settings = llm._llm_settings
        llm._windows.clear()
        llm._busy_until.clear()
        llm._PROVIDERS["gemini"] = lambda m, s, u, i: '{"ok": true}'
        llm._PROVIDERS["groq"] = lambda m, s, u, i: '{"via": "groq"}'
        llm._llm_settings = lambda: {"agent_model": "fake-flash", "scoring_model": "fake-lite",
                                     "limits": {"fake-flash": {"rpm": 100, "rpd": 3}}}
        config.set_env({"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "x", "GROQ_API_KEY": ""})

    def tearDown(self):
        llm._PROVIDERS.update(self._providers)
        llm._llm_settings = self._settings

    def test_daily_limit_then_groq_fallback(self):
        for _ in range(3):
            self.assertEqual(llm.ask_json("s", "u"), {"ok": True})
        with self.assertRaises(llm.QuotaExhausted):
            llm.ask_json("s", "u")
        config.set_env({"GROQ_API_KEY": "g"})
        self.assertEqual(llm.ask_json("s", "u"), {"via": "groq"})

    def test_falls_through_model_chain_when_quota_used_up(self):
        used = []
        llm._PROVIDERS["gemini"] = lambda m, s, u, i: (used.append(m), '{"model": "%s"}' % m)[1]
        llm._llm_settings = lambda: {"agent_model": "m1", "agent_models": ["m1", "m2"],
                                     "limits": {"m1": {"rpm": 100, "rpd": 2}, "m2": {"rpm": 100, "rpd": 5}}}
        self.assertEqual(llm.ask_json("s", "u")["model"], "m1")
        self.assertEqual(llm.ask_json("s", "u")["model"], "m1")
        self.assertEqual(llm.ask_json("s", "u")["model"], "m2")  # m1's daily limit reached
        self.assertEqual(llm.model_for("agent"), "m2")

    def test_provider_daily_429_marks_model_exhausted(self):
        def boom(m, s, u, i):
            raise llm._RateLimited("GenerateRequestsPerDayPerProjectPerModel", None, daily=True)
        llm._PROVIDERS["gemini"] = boom
        with self.assertRaises(llm.QuotaExhausted):
            llm.ask_json("s", "u", purpose="scoring")
        self.assertTrue(db.llm_calls_today(db.connect(), "fake-lite")[1])


class BusyTest(unittest.TestCase):
    """Google's "503 high demand": one short retry, then the next model (the other task's models too); all busy:
    a clear Busy, never minutes of retries on the same model."""

    def setUp(self):
        RateLimitTest.setUp(self)  # the same fake providers and a fresh database
        llm._llm_settings = lambda: {"scoring_model": "lite-a", "scoring_models": ["lite-a", "lite-b"],
                                     "agent_model": "flash-a", "agent_models": ["flash-a"]}
        self.calls = []
        self.waits = []
        self._wait = runtime.wait
        runtime.wait = lambda s: self.waits.append(s)

    def tearDown(self):
        runtime.wait = self._wait
        RateLimitTest.tearDown(self)

    def answer(self, busy_models):
        def reply(model, s, u, i):
            self.calls.append(model)
            if model in busy_models:
                raise RuntimeError("503 UNAVAILABLE. This model is currently experiencing high demand.")
            return '{"model": "%s"}' % model
        llm._PROVIDERS["gemini"] = reply

    def test_next_model_then_the_other_tasks_models(self):
        self.answer({"lite-a"})
        self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"model": "lite-b"})
        self.assertEqual(self.calls, ["lite-a", "lite-a", "lite-b"])      # one short retry, then the next
        self.assertEqual(self.waits, [5])
        self.calls.clear()
        self.answer({"lite-a", "lite-b"})
        self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"model": "flash-a"})  # the form models too

    def test_all_busy(self):
        self.answer({"lite-a", "lite-b", "flash-a"})
        with self.assertRaises(llm.Busy) as e:
            llm.ask_json("s", "u", purpose="scoring")
        self.assertIn("busy", str(e.exception))
        self.assertLessEqual(sum(self.waits), 20)                       # seconds, not minutes
        config.set_env({"GROQ_API_KEY": "g"})
        self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"via": "groq"})


class MissingModelTest(BusyTest):
    """Seen on the server: "models/gemini-flash-lite-latest is not found" stopped everything. A model this key cannot
    use is skipped; with none left, Groq answers, or the message says what is wrong."""

    def answer_missing(self, missing):
        from google.genai import errors

        def reply(model, s, u, i):
            self.calls.append(model)
            if model in missing:
                raise llm.ModelMissing(f"{model} is not available for this key")
            return '{"model": "%s"}' % model
        llm._PROVIDERS["gemini"] = reply
        return errors

    def test_next_model_then_groq(self):
        self.answer_missing({"lite-a"})
        self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"model": "lite-b"})
        self.answer_missing({"lite-a", "lite-b", "flash-a"})
        with self.assertRaises(llm.LLMError) as e:
            llm.ask_json("s", "u", purpose="scoring")
        self.assertIn("none of the Gemini models", str(e.exception))
        config.set_env({"GROQ_API_KEY": "g"})
        self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"via": "groq"})

    def test_a_404_from_gemini_is_a_missing_model(self):
        from google.genai import errors
        api_error = errors.ClientError(404, {"error": {"code": 404, "message": "models/x is not found", "status": "NOT_FOUND"}})
        fake = type("C", (), {"models": type("M", (), {"generate_content": staticmethod(lambda **k: (_ for _ in ()).throw(api_error))})()})()
        llm._gemini_clients["x"] = fake
        try:
            with self.assertRaises(llm.ModelMissing):
                self._providers["gemini"]("gemini-x", "s", "u", None)
        finally:
            llm._gemini_clients.pop("x", None)


class InvalidKeyTest(BusyTest):
    """Seen on the server: a deleted Gemini key failed every check with Google's raw 401. Now it is said plainly,
    Home shows it, Groq answers when there is a Groq key, and a new key (or a working call) clears it."""

    def gemini_refuses(self):
        from google.genai import errors
        api_error = errors.ClientError(400, {"error": {"code": 400, "message": "API key not valid. Please pass a valid API key.",
                                                       "status": "INVALID_ARGUMENT", "details": [{"reason": "API_KEY_INVALID"}]}})
        fake = type("C", (), {"models": type("M", (), {"generate_content": staticmethod(lambda **k: (_ for _ in ()).throw(api_error))})()})()
        llm._gemini_clients["x"] = fake
        self.addCleanup(llm._gemini_clients.pop, "x", None)
        llm._PROVIDERS["gemini"] = lambda m, s, u, i: (self.calls.append(m), self._providers["gemini"](m, s, u, i))[1]

    def test_said_plainly_then_cleared(self):
        llm.set_key_bad(False)
        self.gemini_refuses()
        with self.assertRaises(llm.KeyInvalid) as e:
            llm.ask_json("s", "u", purpose="scoring")
        self.assertIn("Setup page", str(e.exception))
        self.assertEqual(self.calls, ["lite-a"])                 # no point trying every other model with the same key
        self.assertTrue(llm.key_bad())
        config.set_env({"GROQ_API_KEY": "g"})
        self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"via": "groq"})
        llm._PROVIDERS["gemini"] = lambda m, s, u, i: '{"ok": true}'
        config.set_env({"GROQ_API_KEY": ""})
        self.assertEqual(llm.ask_json("s", "u", purpose="scoring"), {"ok": True})
        self.assertFalse(llm.key_bad())                          # it works again


class BadKeyStopsWorkTest(unittest.TestCase):
    """Seen on the server: one account's refused key logged "batch failed" 83 times in 5 days, every run searching
    LinkedIn for jobs it could not score. The scorer stops at the first refusal, and runs wait for a new key."""

    def setUp(self):
        temp_db()
        config.set_env({"LLM_PROVIDER": "gemini", "GEMINI_API_KEY": "x", "GROQ_API_KEY": ""})
        self.addCleanup(llm.set_key_bad, False)

    def test_scorer_stops_at_the_first_refusal(self):
        from unittest import mock
        from jobbot.ai import scorer
        jobs = [{"job_id": f"j{i}", "title": "t", "company": "c", "location": "", "description": ""} for i in range(40)]
        with mock.patch.object(llm, "ask_json", side_effect=llm.KeyInvalid(llm.KEY_BAD_MESSAGE)) as ask, \
                mock.patch("builtins.print"):
            self.assertEqual(scorer.score_jobs(jobs, {}, ["R.docx"], ""), {})
        self.assertEqual(ask.call_count, 1)

    def test_runs_wait_for_a_new_key_unless_groq_can_answer(self):
        from jobbot.api import readiness
        llm.set_key_bad(True)
        self.assertIn("Gemini API key stopped working", readiness.first_problem("discover"))
        config.set_env({"GROQ_API_KEY": "g"})
        self.assertNotIn("Gemini", readiness.first_problem("discover") or "")
        config.set_env({"GROQ_API_KEY": ""})
        llm.set_key_bad(False)
        self.assertNotIn("Gemini", readiness.first_problem("discover") or "")


class GroqModelsTest(unittest.TestCase):
    """Groq renames and retires models: one this key cannot use is skipped, the next answers."""

    def test_skips_a_model_this_key_cannot_use(self):
        RateLimitTest.setUp(self)
        tried = []

        def groq(model, s, u, i):
            tried.append(model)
            if model == llm.GROQ_MODELS[0]:
                raise RuntimeError('404 {"error":{"message":"The model `%s` does not exist","code":"model_not_found"}}' % model)
            return '{"via": "%s"}' % model
        try:
            llm._PROVIDERS["groq"] = groq
            config.set_env({"LLM_PROVIDER": "groq", "GROQ_API_KEY": "g"})
            self.assertEqual(llm.ask_json("s", "u"), {"via": llm.GROQ_MODELS[1]})
            self.assertEqual(tried, list(llm.GROQ_MODELS[:2]))
            llm._PROVIDERS["groq"] = lambda m, s, u, i: (_ for _ in ()).throw(RuntimeError("401 invalid api key"))
            with self.assertRaises(llm.LLMError):  # any other problem is reported, not hidden behind a model switch
                llm.ask_json("s", "u")
        finally:
            RateLimitTest.tearDown(self)


class StopTest(unittest.TestCase):
    def test_stop_interrupts_wait(self):
        runtime.stop_for(0).set()
        token = runtime.in_run.set(True)  # Stop ends runs only
        started = time.time()
        try:
            with self.assertRaises(runtime.StopRequested):
                runtime.wait(30)
        finally:
            runtime.in_run.reset(token)
            runtime.stop_for(0).clear()
        self.assertLess(time.time() - started, 5)  # at once, not after 30 seconds


if __name__ == "__main__":
    unittest.main()
