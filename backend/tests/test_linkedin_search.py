"""LinkedIn: public search without sign-in, "Global" means worldwide, Easy Apply only through the extension."""
import unittest
from types import SimpleNamespace
from unittest import mock

from jobbot.automation import linkedin, linkedin_public
from tests.helpers import temp_db


def role(hours=24):
    return SimpleNamespace(titles=["Data Scientist"], posted_within_hours=hours,
                           linkedin_job_type_codes=lambda: ["F"], linkedin_experience_codes=lambda: ["2"])


class SearchUrlTest(unittest.TestCase):
    def test_global_names_mean_worldwide(self):
        for name in ("Global", "worldwide", "Anywhere", "International"):
            params = linkedin.search_params(role(), SimpleNamespace(name=name, work_types=["remote"]))
            self.assertEqual(params["location"], "Worldwide")
            self.assertEqual(params["geoId"], "92000000")
        params = linkedin.search_params(role(), SimpleNamespace(name="Bengaluru", work_types=["onsite"]))
        self.assertEqual(params["location"], "Bengaluru")

    def test_wider_window(self):
        params = linkedin.search_params(role(), SimpleNamespace(name="India", work_types=["remote"]), hours=168)
        self.assertEqual(params["f_TPR"], "r604800")


CARD = """<li><div class="base-card base-search-card job-search-card" data-entity-urn="urn:li:jobPosting:{id}">
  <h3 class="base-search-card__title">  Data Scientist  </h3>
  <h4 class="base-search-card__subtitle"><a class="hidden-nested-link" href="#">Acme &amp; Co</a></h4>
  <span class="job-search-card__location">Bengaluru, Karnataka, India</span></div></li>"""

JOB = """<h2 class="top-card-layout__title topcard__title">Data Scientist</h2>
<a class="topcard__org-name-link topcard__flavor--black-link" href="#"> Acme </a>
<span class="topcard__flavor topcard__flavor--bullet"> Pune, India </span>
<a data-tracking-control-name="{control}" href="#">Apply</a>
<div class="show-more-less-html__markup">We need <strong>Python</strong>.<br>Requirements:<ul><li>3 years</li></ul></div>"""


class PublicSearchTest(unittest.TestCase):
    """Searching and reading jobs use LinkedIn's public pages: no sign-in."""

    def test_cards(self):
        cards = linkedin_public.parse_cards(CARD.format(id=11) + CARD.format(id=12))
        self.assertEqual([c["job_id"] for c in cards], ["11", "12"])
        self.assertEqual((cards[0]["title"], cards[0]["company"], cards[0]["location"]),
                         ("Data Scientist", "Acme & Co", "Bengaluru, Karnataka, India"))

    def test_job_page(self):
        easy = linkedin_public.parse_job(JOB.format(control="public_jobs_apply-link-onsite"))
        self.assertEqual((easy["apply_type"], easy["title"], easy["company"], easy["location"]),
                         ("easy", "Data Scientist", "Acme", "Pune, India"))
        self.assertIn("Python", easy["description"])
        self.assertIn("- 3 years", easy["description"])
        site = linkedin_public.parse_job(JOB.format(control="public_jobs_apply-link-offsite_sign-in"))
        self.assertEqual(site["apply_type"], "external")
        closed = linkedin_public.parse_job(JOB.format(control="x") + "No longer accepting applications")
        self.assertEqual(closed["apply_type"], "closed")

    def test_search_pages_until_the_last_one(self):
        pages = {0: "".join(CARD.format(id=i) for i in range(10)), 10: CARD.format(id=99)}
        seen = []

        def fake_get(url, params=None):
            seen.append(params.get("start", 0))
            return pages.get(seen[-1], "")
        loc = SimpleNamespace(name="Global", work_types=["remote"])
        with mock.patch.object(linkedin_public, "_get", side_effect=fake_get), \
                mock.patch.object(linkedin_public.runtime, "wait"):
            cards = linkedin_public.search(role(), loc, max_pages=2)
        self.assertEqual(len(cards), 11)
        self.assertEqual(seen, [0, 10])  # stopped at the short page

    def test_search_params_are_shared(self):
        params = linkedin.search_params(role(), SimpleNamespace(name="Global", work_types=["remote"]), start=20)
        self.assertEqual((params["location"], params["geoId"], params["start"]), ("Worldwide", "92000000", 20))


class RunTest(unittest.TestCase):
    """A run searches here; Easy Apply is left to the Chrome extension (this server never signs in to LinkedIn)."""

    def setUp(self):
        temp_db().close()

    def test_run_searches_and_leaves_easy_apply_to_the_extension(self):
        from jobbot import pipeline
        with mock.patch.object(pipeline, "discover", return_value=3) as discover,                 mock.patch.object(pipeline.notify, "alert"), mock.patch("builtins.print") as printed:
            result = pipeline.run(True, True)
        discover.assert_called_once()
        self.assertEqual(result["opened"], 3)
        self.assertIn("Connect the AutoApply Chrome extension", " ".join(str(c) for c in printed.call_args_list))


class StopTest(unittest.TestCase):
    def test_stop_ends_a_wait_at_once_inside_a_run_only(self):
        import threading
        import time as clock
        from jobbot.core import runtime
        runtime.stop_for(0).clear()
        token = runtime.in_run.set(True)
        try:
            threading.Timer(0.2, runtime.stop_for(0).set).start()
            started = clock.time()
            with self.assertRaises(runtime.StopRequested):
                runtime.wait(30)                      # a 30-second wait ends when Stop is pressed
            self.assertLess(clock.time() - started, 5)
        finally:
            runtime.in_run.reset(token)
        runtime.check_stop()                          # outside a run (e.g. the extension's requests): no effect
        runtime.stop_for(0).clear()


if __name__ == "__main__":
    unittest.main()
