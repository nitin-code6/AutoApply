"""The bot only starts when the account is ready: AI key, resume switched on, required profile (and the extension for Easy Apply)."""
import unittest
from unittest import mock

from jobbot.api import readiness
from jobbot.core import config
from tests.helpers import temp_db


class ReadinessTest(unittest.TestCase):
    def setUp(self):
        temp_db().close()
        self.ws = config.workspace()

    def test_each_missing_step_is_named_in_order(self):
        with mock.patch.dict("os.environ", {"GEMINI_API_KEY": "", "LLM_PROVIDER": ""}):
            self.assertIn("Gemini API key", readiness.first_problem())
            config.set_env({"GEMINI_API_KEY": "k"})
            self.assertIn("Upload at least one resume", readiness.first_problem())
            (self.ws / "resumes" / "Resume_SDE.docx").write_bytes(b"PK")
            self.assertIn("Switch on at least one resume", readiness.first_problem())
            config.save_json("roles.json", {"roles": [{"name": "sde", "resume": "Resume_SDE.docx", "titles": ["SDE"],
                                                       "job_types": ["full_time"], "locations": [{"name": "India"}]}]})
            self.assertIn("Profile page", readiness.first_problem("run"))  # searching needs no LinkedIn sign-in
            self.assertIn("Chrome extension", readiness.first_problem("apply"))
            config.set_env({"EXTENSION_KEY": "k"})
            self.assertIn("Profile page", readiness.first_problem("apply"))
            self.assertIsNone(readiness.first_problem("discover"))  # search only does not need the profile


if __name__ == "__main__":
    unittest.main()
