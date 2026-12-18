"""Scheduled runs: missed times are caught up the same day, never twice."""
import unittest
from datetime import datetime

from jobbot.api import scheduler


class DueSlotsTest(unittest.TestCase):
    def test_catch_up_window(self):
        now = datetime(2026, 10, 24, 12, 0)
        times = ["09:30", "11:59", "18:30", "05:00", "bad"]
        self.assertEqual(scheduler.due_slots(times, now, set()), ["2026-10-24 09:30", "2026-10-24 11:59"])
        # 05:00 is more than 6 hours ago; 18:30 has not come yet
        done = {"2026-10-24 09:30"}
        self.assertEqual(scheduler.due_slots(times, now, done), ["2026-10-24 11:59"])
        self.assertEqual(scheduler.due_slots([], now, set()), [])

    def test_a_run_missed_just_before_midnight_is_caught_up(self):
        """Seen on a test run at 00:04: a 23:59 slot was never run, because only today's times were looked at."""
        now = datetime(2026, 11, 7, 0, 4)
        self.assertEqual(scheduler.due_slots(["23:59", "18:30"], now, set()), ["2026-11-06 18:30", "2026-11-06 23:59"])
        # yesterday's 18:30 that did run is remembered (3 days), so it never runs again after midnight
        self.assertEqual(scheduler.due_slots(["23:59", "18:30"], now, {"2026-11-06 18:30"}), ["2026-11-06 23:59"])
        self.assertEqual(scheduler.due_slots(["23:59"], now, {"2026-11-06 23:59"}), [])   # never twice
        self.assertEqual(scheduler.due_slots(["00:02"], now, set()), ["2026-11-07 00:02"])


if __name__ == "__main__":
    unittest.main()
