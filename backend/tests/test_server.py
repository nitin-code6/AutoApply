"""Web version: the owner's first sign-up code on a new server."""
import unittest
from unittest import mock

from jobbot.core import accounts
from jobbot.integrations import mailer


class OwnerCodeTest(unittest.TestCase):
    def test_only_the_owner_code_is_logged_when_no_sender(self):
        with mock.patch.object(mailer, "_resend", return_value=False), \
             mock.patch.object(mailer, "_owner_gmail", return_value=False), \
             mock.patch.object(accounts, "owner_email", return_value="owner@example.com"), \
             mock.patch.dict("os.environ", {"DEV_PRINT_CODES": ""}):
            with mock.patch("builtins.print") as out:
                mailer.send_code("Owner@Example.com", "123456", "signup")
            self.assertIn("123456", out.call_args[0][0])
            with self.assertRaises(RuntimeError):
                mailer.send_code("someone@example.com", "654321", "signup")


if __name__ == "__main__":
    unittest.main()
