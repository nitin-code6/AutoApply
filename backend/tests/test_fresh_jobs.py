"""Jobs posted minutes ago: runs search the last hour first, the freshest jobs are opened and applied to first, and
the hourly check looks only at what was posted since the last one."""
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest import mock

from fastapi import HTTPException

from jobbot import pipeline
from jobbot.api import readiness, scheduler
from jobbot.api import state as run_state
from jobbot.api.routes import extension, preferences
from jobbot.automation import linkedin, linkedin_public
from jobbot.core import config, db
from tests.helpers import temp_db

NOW = datetime(2026, 12, 15, 15, 0)


def ago(**kw):
    return (datetime.now() - timedelta(**kw)).isoformat(timespec="seconds")


def card(jid, posted=None):
    return {"job_id": jid, "title": "Analyst", "company": f"Co {jid}", "location": "India", "posted_at": posted}


class PostedAtTest(unittest.TestCase):
    def test_linkedins_words(self):
        for text, expected in (("Just now", NOW), ("23 minutes ago", NOW - timedelta(minutes=23)),
                               ("1 hour ago", NOW - timedelta(hours=1)), ("2 weeks ago", NOW - timedelta(days=14))):
            self.assertEqual(linkedin_public.posted_at(text, NOW), expected.isoformat(timespec="seconds"))
        self.assertIsNone(linkedin_public.posted_at("", NOW))

    def test_read_from_a_card(self):
        markup = ('<li><div data-entity-urn="urn:li:jobPosting:7"><h3 class="base-search-card__title">Analyst</h3>'
                  '<time class="job-search-card__listdate--new" datetime="2026-12-15">\n\n   4 minutes ago\n </time></div></li>')
        posted = datetime.fromisoformat(linkedin_public.parse_cards(markup)[0]["posted_at"])
        self.assertAlmostEqual((datetime.now() - posted).total_seconds(), 240, delta=5)

    def test_a_window_of_any_length(self):
        role = SimpleNamespace(titles=["A"], posted_within_hours=168, linkedin_job_type_codes=list, linkedin_experience_codes=list)
        params = linkedin.search_params(role, SimpleNamespace(name="India", work_types=[]), hours=70 / 60)
        self.assertEqual(params["f_TPR"], "r4200")


class FreshFirstTest(unittest.TestCase):
    def discover(self, by_window, period=168, fresh_hours=None, max_new=40):
        """by_window: hours (None = the chosen period) -> cards. Returns (windows searched, jobs opened in order)."""
        conn = temp_db()
        self.addCleanup(conn.close)
        self.conn = conn
        role = SimpleNamespace(name="da", locations=[SimpleNamespace(name="India", work_types=["remote"])], resume="R.docx",
                               posted_within_hours=period, max_years=2)
        windows, opened = [], []

        def search(role, loc, pages, easy_ids, hours=None):
            windows.append(hours)
            cards = by_window.get(hours, [])
            easy_ids.update(c["job_id"] for c in cards)
            return cards

        def get_job(jid):
            opened.append(jid)
            return {"title": "Analyst", "company": f"Co {jid}", "location": "India", "description": "d", "apply_type": "easy",
                    "external_url": "", "url": "u"}
        with mock.patch.object(config, "load_roles", return_value=[role]), \
                mock.patch.object(pipeline.resume_parser, "build_index", return_value={}), \
                mock.patch.object(pipeline.scorer, "load_blocklist", return_value=[]), \
                mock.patch.object(pipeline.scorer, "prefilter", return_value=None), \
                mock.patch.object(pipeline.scorer, "years_filter", return_value=None), \
                mock.patch.object(pipeline.scorer, "score_jobs", return_value={}), \
                mock.patch.object(pipeline, "candidate_note", return_value=""), \
                mock.patch.object(pipeline, "drop_outside_places"), mock.patch.object(pipeline, "pause"), \
                mock.patch.object(pipeline, "_search", side_effect=search), \
                mock.patch.object(pipeline.linkedin_public, "search", return_value=[]) as self.deep, \
                mock.patch.object(pipeline.linkedin_public, "get_job", side_effect=get_job), mock.patch("builtins.print"):
            pipeline.discover(conn, {"daily_application_cap": 1, "max_new_jobs_per_run": max_new}, fresh_hours=fresh_hours)
        return windows, opened

    def test_last_hour_then_day_then_your_period(self):
        windows, opened = self.discover({1: [card("hour", ago(minutes=5))], 24: [card("day", ago(hours=9))],
                                         None: [card("week", ago(days=4)), card("just", ago(minutes=1))]})
        self.assertEqual(windows, [1, 24, None])
        self.assertEqual(opened, ["just", "hour", "day", "week"])           # the newest post first
        self.assertEqual(db.get(self.conn, "hour")["posted_at"][:13], ago(minutes=5)[:13])

    def test_stops_widening_with_enough_new_jobs(self):
        windows, opened = self.discover({1: [card(f"h{i}", ago(minutes=i)) for i in range(10)]}, max_new=5)
        self.assertEqual(windows, [1])
        self.assertEqual(len(opened), 6)                                    # 1.5x the goal of 4, as before

    def test_a_one_day_period_is_not_searched_twice(self):
        self.assertEqual(self.discover({}, period=24)[0][:2], [1, None])

    def test_an_hourly_check_is_small_and_only_looks_at_new_posts(self):
        windows, opened = self.discover({1.2: [card(f"h{i}", ago(minutes=i)) for i in range(40)]}, fresh_hours=1.2)
        self.assertEqual(windows, [1.2])
        self.assertEqual(len(opened), pipeline.HOURLY_OPEN)
        self.discover({}, fresh_hours=1.2)
        self.deep.assert_not_called()                                       # nothing new: no deeper look either

    def test_the_bot_applies_to_fresh_jobs_first(self):
        conn = temp_db()
        self.addCleanup(conn.close)
        for jid, score, posted, extra in (("old", 95, ago(days=4), {}), ("unknown", 90, None, {}), ("fresh", 70, ago(hours=2), {}),
                                          ("fresh2", 80, ago(hours=20), {}), ("picked", 60, ago(days=5), {"priority": 1})):
            db.insert(conn, job_id=jid, url="u", title="A", company=jid, role="da", apply_type="easy", status="scored",
                      score=score, attempts=0, posted_at=posted, **extra)
        self.assertEqual([r["job_id"] for r in db.to_apply(conn, 65, 2, 10)], ["picked", "fresh2", "fresh", "old", "unknown"])


class HourlyCheckTest(unittest.TestCase):
    def setUp(self):
        temp_db().close()
        self.settings = config.load_settings()
        self.user = mock.Mock(id=4646, disabled=False, email="h@example.com")
        self.user.workspace.return_value = config.workspace()
        scheduler._hourly_file().unlink(missing_ok=True)
        self.addCleanup(lambda: scheduler._hourly_file().unlink(missing_ok=True))
        self.addCleanup(run_state._states.pop, self.user.id, None)

    def check(self, now, on=True, problem=None):
        with mock.patch.object(run_state, "start_run", return_value=True) as start, \
                mock.patch.object(readiness, "first_problem", return_value=problem), mock.patch("builtins.print"):
            scheduler._maybe_hourly_check(self.user, {**self.settings, "hourly_check": on}, now)
        return start.call_args.kwargs["fresh_hours"] if start.called else None

    def test_every_hour_of_the_day_since_the_last_one(self):
        self.assertIsNone(self.check(NOW, on=False))                        # switched off
        self.assertIsNone(self.check(NOW, problem="Add your key"))
        self.assertEqual(self.check(NOW), 1)
        self.assertIsNone(self.check(NOW + timedelta(minutes=59)))
        self.assertAlmostEqual(self.check(NOW + timedelta(minutes=60)), 1 + 1 / 6)     # no gap between two checks
        self.assertIsNone(self.check(NOW.replace(hour=23)))                 # not at night
        self.assertAlmostEqual(self.check(NOW.replace(day=16, hour=8)), 16 + 1 / 6)    # the morning looks back over it

    def test_one_account_at_a_time(self):
        run_state.state_for(4747).update(running=True, mode="hourly")
        self.addCleanup(run_state._states.pop, 4747, None)
        self.assertIsNone(self.check(NOW))
        run_state.state_for(4747).update(running=False, mode=None)
        self.assertEqual(self.check(NOW), 1)

    def test_the_account_that_waited_longest_goes_first(self):
        users = [SimpleNamespace(id=i, disabled=False, email=f"u{i}@example.com", workspace=lambda i=i: config.ROOT / f"turn{i}")
                 for i in (1, 2, 3)]
        for user, last in zip(users, ("2026-12-15T14:00:00", "2026-12-15T12:30:00", None)):
            with config.using_workspace(user.workspace()):
                if last:
                    scheduler._hourly_file().parent.mkdir(parents=True, exist_ok=True)
                    scheduler._hourly_file().write_text(last, encoding="utf-8")
                    self.addCleanup(scheduler._hourly_file().unlink)
        with mock.patch.object(scheduler.accounts, "all_users", return_value=users), \
                mock.patch.object(scheduler, "_check_user") as check:
            scheduler._check_users()
        self.assertEqual([c.args[0].id for c in check.call_args_list], [3, 2, 1])

    def test_a_daily_run_waits_for_an_hourly_check_instead_of_being_dropped(self):
        due = (datetime.now() - timedelta(minutes=2)).strftime("%H:%M")
        settings = {**self.settings, "schedule": {"enabled": True, "times": [due], "mode": "run"}}
        run_state.state_for(self.user.id).update(running=True, mode="hourly")
        with mock.patch.object(run_state, "start_run", return_value=True) as start, \
                mock.patch.object(readiness, "first_problem", return_value=None), mock.patch("builtins.print"):
            scheduler._maybe_daily_run(self.user, settings, datetime.now())
            start.assert_not_called()
            run_state.state_for(self.user.id).update(running=False, mode=None)
            scheduler._maybe_daily_run(self.user, settings, datetime.now())
        start.assert_called_once()

    def test_it_says_what_it_found_without_an_alert(self):
        with mock.patch.object(pipeline, "discover", return_value=4) as discover, \
                mock.patch.object(pipeline.notify, "alert") as alert, mock.patch("builtins.print") as out:
            self.assertEqual(pipeline.run(True, True, fresh_hours=1.2), {"opened": 4})
        self.assertEqual(discover.call_args.kwargs["fresh_hours"], 1.2)
        alert.assert_not_called()                                           # else Telegram would get one every hour
        self.assertIn("Hourly check finished: 4 new jobs opened", " ".join(str(c) for c in out.call_args_list))

    def test_the_extension_starts_by_itself_with_only_the_hourly_check_on(self):
        settings = {**self.settings, "schedule": {"enabled": False}, "auto_apply": True}
        with mock.patch.object(db, "to_apply", return_value=["job"]), \
                mock.patch.object(extension.remote_agent, "linkedin_limit_today", return_value=False):
            for on in (True, False):
                with mock.patch.object(config, "load_settings", return_value={**settings, "hourly_check": on}):
                    self.assertIs(extension._auto_start_due({"auto_at": 0}), on)

    def test_on_for_everyone_unless_switched_off(self):
        self.assertTrue(config.hourly_check({}))                            # an account from before the setting
        self.assertTrue(config.hourly_check(config.load_settings()))        # a new account
        self.assertFalse(config.hourly_check({"hourly_check": False}))

    def test_the_setting_is_on_or_off(self):
        with self.assertRaises(HTTPException):
            preferences._validate({**self.settings, "hourly_check": "yes"})
        preferences._validate({**self.settings, "hourly_check": True})


if __name__ == "__main__":
    unittest.main()
