"""Delete on the Setup page: a saved key is gone at once, a key in .env does not stand in for it, saving a key again
works as before, and only the secret keys can be deleted."""
import os
import unittest
from unittest import mock

from fastapi import HTTPException

from jobbot.api.routes import setup
from jobbot.core import config
from tests.helpers import temp_db


class DeleteKeyTest(unittest.TestCase):
    def setUp(self):
        temp_db().close()

    def test_delete_then_save_again(self):
        config.set_env({"GEMINI_API_KEY": "AIza-test-key", "HUNTER_API_KEY": "h-key"})
        self.assertTrue(setup.get_env()["keys_saved"]["GEMINI_API_KEY"])
        out = setup.delete_key("GEMINI_API_KEY")
        self.assertFalse(out["keys_saved"]["GEMINI_API_KEY"])
        self.assertTrue(out["keys_saved"]["HUNTER_API_KEY"])               # the others stay
        self.assertEqual(config.secret("GEMINI_API_KEY"), "")
        config.set_env({"GEMINI_API_KEY": "AIza-new-key"})                  # pasted again later
        self.assertEqual(config.secret("GEMINI_API_KEY"), "AIza-new-key")

    def test_a_key_in_env_does_not_come_back(self):
        with mock.patch.dict(os.environ, {"GEMINI_API_KEY": "from-dotenv"}), \
                mock.patch.object(config, "workspace", lambda: config.ROOT):    # a single-user install reads .env
            self.assertEqual(config.secret("GEMINI_API_KEY"), "from-dotenv")
            config.delete_secret("GEMINI_API_KEY")
            self.assertEqual(config.secret("GEMINI_API_KEY"), "")

    def test_telegram_forgets_its_chat_and_other_settings_cannot_be_deleted(self):
        config.set_env({"TELEGRAM_BOT_TOKEN": "123:abc", "TELEGRAM_CHAT_ID": "42"})
        setup.delete_key("TELEGRAM_BOT_TOKEN")
        self.assertEqual(config.secret("TELEGRAM_CHAT_ID"), "")
        for key in ("APPLY_EMAIL", "LLM_PROVIDER", "VAULT_KEY", "anything"):
            with self.assertRaises(HTTPException):
                setup.delete_key(key)


if __name__ == "__main__":
    unittest.main()
