"""Gmail client: one connection per thread (Google's client is not thread-safe), a new one after the login changes,
and a wait-and-retry when Google says "too many requests"."""
import threading
import unittest
from unittest import mock

from jobbot.integrations import gmail
from tests.helpers import temp_db


class GmailClientTest(unittest.TestCase):
    def setUp(self):
        temp_db().close()  # a throwaway workspace

    def test_each_thread_gets_its_own_connection(self):
        with mock.patch.object(gmail, "authorize"), mock.patch("googleapiclient.discovery.build",
                                                               side_effect=lambda *a, **k: object()):
            here = gmail._gmail()
            self.assertIs(gmail._gmail(), here)                     # reused within a thread
            other = []
            t = threading.Thread(target=lambda: other.append(gmail._gmail()))
            t.start()
            t.join()
            self.assertIsNot(other[0], here)                        # never shared with another thread
            gmail._forget()                                         # the login changed
            self.assertIsNot(gmail._gmail(), here)

    def test_rate_limit_waits_and_retries(self):
        from googleapiclient.errors import HttpError
        busy = HttpError(mock.Mock(status=429), b"rateLimitExceeded")
        request = mock.Mock()
        request.execute.side_effect = [busy, busy, {"messages": []}]
        with mock.patch.object(gmail.time, "sleep") as slept:
            self.assertEqual(gmail._execute(request), {"messages": []})
        self.assertEqual(slept.call_count, 2)
        request.execute.side_effect = HttpError(mock.Mock(status=404), b"not found")  # other errors: at once
        with self.assertRaises(HttpError):
            gmail._execute(request)

    def test_messages_already_read_are_not_downloaded(self):
        service = mock.Mock()
        service.users().messages().list().execute.return_value = {"messages": [{"id": "old"}, {"id": "new"}]}
        service.users().messages().get().execute.return_value = {"payload": {"headers": []}, "internalDate": "0"}
        service.users().messages().get.reset_mock()
        with mock.patch.object(gmail, "_gmail", return_value=service):
            found = gmail.search("q", skip=lambda mid: mid == "old")
        self.assertEqual([m["id"] for m in found], ["new"])
        self.assertEqual(service.users().messages().get.call_args.kwargs["id"], "new")


if __name__ == "__main__":
    unittest.main()
