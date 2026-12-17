import unittest
from pathlib import Path

from jobbot.ai import scorer
from jobbot.automation import linkedin
from jobbot.core import config


def role(**over):
    base = dict(name="t", resume="r.pdf", titles=["Software Engineer"], job_types=["internship", "full_time"],
                min_years=0, max_years=1, locations=[config.Location("India", ["onsite", "remote"])],
                posted_within_hours=24, exclude_title_words=["senior", "lead"])
    base.update(over)
    return config.Role(**base)


class ScorerFilterTest(unittest.TestCase):
    def test_years_mentioned(self):
        cases = {
            "We need 3+ years of experience in Python": 3,
            "Minimum 2-4 years of relevant experience": 2,
            "0-1 years experience. Freshers welcome": 0,
            "Founded 15 years ago, we are great": None,
            "Internship for students": None,
        }
        for text, want in cases.items():
            self.assertEqual(scorer.min_years_mentioned(text), want, text)

    def test_prefilter(self):
        r = role()
        self.assertIn("senior", scorer.prefilter("Senior Software Engineer", "Acme", r, []))
        self.assertIsNone(scorer.prefilter("Software Engineer Intern", "Acme", r, []))
        self.assertIsNone(scorer.prefilter("Engineer, Leadership Programs", "Acme", r, []))  # 'lead' only as a word
        self.assertIn("blocklisted", scorer.prefilter("SDE", "XYZ Staffing", r, ["staffing"]))
        self.assertIn("3+", scorer.years_filter("Requires 3+ years of experience", r))

    def test_seniority_words_only_screen_junior_searches(self):
        words = ["senior", "lead", "manager", "sales"]
        junior, experienced = role(exclude_title_words=words), role(exclude_title_words=words, min_years=3, max_years=8)
        self.assertIn("senior", scorer.prefilter("Senior Mechanical Design Engineer", "Acme", junior, []))
        self.assertIsNone(scorer.prefilter("Senior Mechanical Design Engineer", "Acme", experienced, []))
        self.assertIsNone(scorer.prefilter("Plant Manager", "Acme", experienced, []))
        self.assertIn("sales", scorer.prefilter("Sales Executive", "Acme", experienced, []))  # your own words still apply

    def test_senior_titles_are_skipped_automatically_for_junior_searches(self):
        """Nobody has to list senior words: under 3 years they apply on their own; 3+ years keeps senior jobs."""
        junior, experienced = role(exclude_title_words=[]), role(exclude_title_words=[], min_years=3, max_years=8)
        self.assertIn("senior", scorer.prefilter("Senior Data Analyst", "Acme", junior, []))
        self.assertIn("lead", scorer.prefilter("Team Lead, Operations", "Acme", junior, []))
        self.assertIsNone(scorer.prefilter("Senior Data Analyst", "Acme", experienced, []))
        self.assertIsNone(scorer.prefilter("Relationship Manager Trainee", "Acme", junior, []))   # entry-level manager titles stay
        self.assertIsNone(scorer.prefilter("Data Analyst Intern", "Acme", junior, []))

    def test_cities_become_their_own_searches_and_countries_stay_as_before(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:   # a throwaway workspace, never your own roles
            config.create_workspace(Path(tmp))
            with config.using_workspace(Path(tmp)):
                self._cities()

    def _cities(self):
        base = {"resume": "Resume.docx", "titles": ["Data Analyst"], "job_types": ["full_time"]}
        roles = {"defaults": {}, "roles": [{**base, "name": "a", "enabled": True, "locations": [
            {"name": "India", "work_types": ["onsite"], "cities": ["Pune, Maharashtra", "Kolhapur, Maharashtra"], "distance_km": 40},
            {"name": "Worldwide", "work_types": ["remote"]}]}]}
        (config.RESUME_DIR / "Resume.docx").write_bytes(b"PK")
        config.save_json("roles.json", roles)
        locs = config.load_roles()[0].locations
        self.assertEqual([l.name for l in locs], ["Pune, Maharashtra, India", "Kolhapur, Maharashtra, India", "Worldwide"])
        pune = linkedin.search_params(config.load_roles()[0], locs[0])
        self.assertEqual((pune["location"], pune["distance"]), ("Pune, Maharashtra, India", "25"))
        world = linkedin.search_params(config.load_roles()[0], locs[2])
        self.assertEqual((world["location"], world["geoId"]), ("Worldwide", "92000000"))   # Worldwide unchanged
        self.assertNotIn("distance", world)
        roles["roles"][0]["locations"] = [{"name": "India", "work_types": ["onsite"]}]    # no cities: all of India
        config.save_json("roles.json", roles)
        india = config.load_roles()[0].locations
        self.assertEqual([l.name for l in india], ["India"])
        self.assertEqual(linkedin.search_params(config.load_roles()[0], india[0])["geoId"], "102713980")
        roles["roles"][0]["locations"] = [{"name": "India", "work_types": ["onsite"], "cities": [f"City {i}" for i in range(11)]}]
        config.save_json("roles.json", roles)
        with self.assertRaises(config.ConfigError):
            config.load_roles()

    def test_new_accounts_do_not_skip_manager_titles(self):
        import json
        defaults = json.loads((config.TEMPLATES / "roles.json").read_text(encoding="utf-8"))["defaults"]
        self.assertNotIn("manager", defaults["exclude_title_words"])  # Relationship Manager Trainee and the like


class LinkedInFiltersTest(unittest.TestCase):
    def test_experience_codes_follow_job_type_and_years(self):
        self.assertEqual(role().linkedin_experience_codes(), ["1", "2"])
        self.assertEqual(role(job_types=["full_time"], min_years=2, max_years=5).linkedin_experience_codes(), ["3", "4"])

    def test_search_params(self):
        params = linkedin.search_params(role(), role().locations[0])
        self.assertEqual(params["f_JT"], "I,F")
        self.assertEqual(params["geoId"], "102713980")
        self.assertEqual(params["f_TPR"], "r86400")


if __name__ == "__main__":
    unittest.main()
