"""Places: after Worldwide (or any place) is removed, waiting jobs outside the remaining places leave the queue.
What a place looks like is learned from the jobs its searches found, for any country or city; applied jobs and
places nothing is known about are never touched."""
import unittest
from types import SimpleNamespace as NS

from jobbot import pipeline
from jobbot.core import db, places
from tests.helpers import temp_db


def role(name, *locs, max_years=5):
    return NS(name=name, max_years=max_years, locations=[NS(name=l, work_types=["onsite", "hybrid", "remote"]) for l in locs])


class FitsTest(unittest.TestCase):
    def test_learned_from_searches_for_any_country(self):
        known = places.learn([("India", "Bengaluru, Karnataka, India"), ("India", "Greater Hyderabad Area"),
                              ("India", "Pune, Maharashtra, India"), ("Germany", "Berlin, Germany"),
                              ("Germany", "Munich, Bavaria, Germany"), ("Worldwide", "Hanoi Capital Region")])
        self.assertNotIn("worldwide", known)                                   # Worldwide teaches nothing
        for loc in ("Hyderabad, Telangana", "Pune/Pimpri-Chinchwad Area", "Gurugram, Haryana, India"):
            self.assertTrue(places.fits(loc, ["India"], known), loc)
        for loc in ("Hanoi Capital Region", "United States", "Berlin, Germany"):
            self.assertFalse(places.fits(loc, ["India"], known), loc)
        self.assertTrue(places.fits("Munich Metropolitan Area", ["Germany"], known))
        self.assertFalse(places.fits("Pune, Maharashtra, India", ["Germany"], known))
        self.assertTrue(places.fits("Hanoi Capital Region", ["India", "Worldwide"], known))
        self.assertTrue(places.fits("Anywhere at all", ["Kenya"], known))       # nothing known yet: kept
        self.assertTrue(places.fits("", ["India"], known))


class DropOutsidePlacesTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()

    def tearDown(self):
        self.conn.close()

    def add(self, jid, location, found_in=None, status="scored", role_name="ds", years=0):
        db.insert(self.conn, job_id=jid, url="u", title="Data Scientist", company="C", location=location,
                  role=role_name, resume="R.docx", apply_type="easy", status=status, score=85, found_in=found_in,
                  required_years=years)

    def test_removing_worldwide_takes_foreign_jobs_out_of_the_queue(self):
        self.add("seen1", "Mumbai, Maharashtra, India", found_in="India", status="applied")   # what India looks like
        self.add("seen2", "Greater Hyderabad Area", found_in="India", status="applied")
        self.add("vn", "Hanoi Capital Region", found_in="Worldwide")
        self.add("us", "United States", found_in="Worldwide", status="manual")
        self.add("blr", "Bengaluru, Karnataka, India", found_in="Worldwide")   # found by Worldwide, but names India
        self.add("hyd", "Hyderabad, Telangana", found_in="Worldwide")          # a known part of India
        self.add("old", "Mumbai Metropolitan Region")                          # found before places were recorded
        self.add("old2", "Singapore")
        self.add("done", "Hanoi Capital Region", found_in="Worldwide", status="applied")   # applied: left alone
        self.add("other", "Hanoi Capital Region", found_in="Worldwide", role_name="gone")  # its resume is gone

        self.assertEqual(pipeline.drop_outside_places(self.conn, [role("ds", "India", "Worldwide")]), 0)
        self.assertEqual(pipeline.drop_outside_places(self.conn, [role("ds", "India")]), 3)
        status = {r["job_id"]: r["status"] for r in self.conn.execute("SELECT job_id, status FROM jobs")}
        self.assertEqual({k for k, v in status.items() if v == "filtered"}, {"vn", "us", "old2"})
        self.assertEqual([status[k] for k in ("blr", "hyd", "old", "done", "other")],
                         ["scored", "scored", "scored", "applied", "scored"])
        self.assertIn("outside the places you search now", db.get(self.conn, "vn")["reason"])


    def test_lowering_the_experience_limit_drops_jobs_asking_for_more(self):
        self.add("y0", "Pune, Maharashtra, India", found_in="India", years=0)
        self.add("y3", "Pune, Maharashtra, India", found_in="India", years=3)
        self.assertEqual(pipeline.drop_outside_places(self.conn, [role("ds", "India", max_years=5)]), 0)
        self.assertEqual(pipeline.drop_outside_places(self.conn, [role("ds", "India", max_years=1)]), 1)
        self.assertEqual(db.get(self.conn, "y3")["status"], "filtered")
        self.assertIn("asks for 3+ years", db.get(self.conn, "y3")["reason"])
        self.assertEqual(db.get(self.conn, "y0")["status"], "scored")


if __name__ == "__main__":
    unittest.main()
