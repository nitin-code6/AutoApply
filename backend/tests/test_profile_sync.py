"""Answers to application questions fill the matching empty profile field, converted to its format."""
import unittest
from datetime import date

from jobbot.core import config, profile_sync
from tests.helpers import temp_db


def wp():
    return config.load_profile()["work_preferences"]


class ProfileSyncTest(unittest.TestCase):
    def setUp(self):
        temp_db().close()

    def test_pay_notice_date_and_yes_no_are_converted(self):
        f = profile_sync.fill_from_answer
        self.assertEqual(f("What is your expected CTC?", "15-20 LPA"), ["Expected CTC"])
        self.assertEqual((wp()["expected_salary_min_lpa"], wp()["expected_salary_max_lpa"]), (15.0, 20.0))
        self.assertEqual(f("Notice period?", "30 days"), ["Notice period"])
        self.assertEqual(wp()["notice_period_days"], 30)
        self.assertEqual(f("Current CTC (per annum)", "4,80,000 per year"), ["Current salary / stipend"])
        self.assertEqual(wp()["current_pay_per_month"], 40000)
        self.assertEqual(f("What is your earliest start date?", "1 December 2026"), ["Earliest start date"])
        self.assertEqual(wp()["earliest_start_date"], "2026-12-01")
        self.assertEqual(f("Are you willing to relocate to Pune?", "Yes"), ["Willing to relocate"])
        self.assertEqual(wp()["willing_to_relocate"], "Yes")
        self.assertEqual(f("Expected stipend per month", "25000"), ["Expected stipend"])
        self.assertEqual(wp()["expected_stipend_per_month"], 25000)

    def test_never_overwrites_what_you_entered(self):
        p = config.load_profile()
        p["work_preferences"]["expected_salary_min_lpa"] = 12
        config.save_json("profile.json", p)
        self.assertEqual(profile_sync.fill_from_answer("Expected salary?", "30 LPA"), [])
        self.assertEqual(wp()["expected_salary_min_lpa"], 12)

    def test_unclear_questions_and_answers_change_nothing(self):
        before = config.load_profile()
        self.assertEqual(profile_sync.fill_from_answer("Rate your Python skills from 1 to 10", "8"), [])
        self.assertEqual(profile_sync.fill_from_answer("Expected CTC?", "Negotiable"), [])
        self.assertEqual(profile_sync.fill_from_answer("Willing to relocate?", "Depends on the city"), [])
        self.assertEqual(profile_sync.fill_from_answer("Notice period?", "skip"), [])
        self.assertEqual(config.load_profile(), before)

    def test_amounts_in_any_unit(self):
        self.assertEqual(profile_sync._lpa_range("1500000"), (15.0, 15.0))
        self.assertEqual(profile_sync._lpa_range("1,25,000 per month"), (15.0, 15.0))
        self.assertEqual(profile_sync._per_month("4.8 LPA"), 40000)
        self.assertEqual(profile_sync._days("2 months"), 60)
        self.assertEqual(profile_sync._days("Immediately"), 0)
        self.assertEqual(profile_sync._date("15/01/2027"), "2027-01-15")
        self.assertEqual(profile_sync._date("asap"), date.today().isoformat())


if __name__ == "__main__":
    unittest.main()
