"""The Chrome extension: its own key (only for /api/ext/), the job queue, and the server-side Easy Apply agent."""
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from fastapi.testclient import TestClient

from jobbot.ai import llm
from jobbot.api import security
from jobbot.automation import remote_agent, snapshot
from jobbot.core import accounts, config, db
from jobbot.integrations import mailer
from tests.helpers import temp_db

H = {"X-JobBot": "1"}


def job_row(job_id="j1", score=90, resume="Resume.docx"):
    return dict(job_id=job_id, url=f"https://www.linkedin.com/jobs/view/{job_id}/", title="Data Scientist",
                company="Acme", location="India", role="ds", resume=resume, apply_type="easy", status="scored",
                score=score, description="Python and SQL.")


class ExtensionApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(tempfile.mkdtemp())
        cls.patches = [mock.patch.dict(os.environ, {"DATABASE_URL": f"sqlite:///{tmp / 'accounts.db'}"}),
                       mock.patch.object(config, "USERS_DIR", tmp / "users"),
                       mock.patch.object(config, "OWNER_WORKSPACE", tmp / "users" / "owner"),
                       mock.patch.object(accounts, "owner_email", lambda: "owner@example.com"),
                       mock.patch.object(mailer, "send_code", lambda *a: None)]
        for p in cls.patches:
            p.start()
        accounts._engine = None
        accounts.create_user("owner@example.com", "Owner", "secret123")
        accounts.create_user("mallory@example.com", "Mallory", "secret123")
        from jobbot.api.app import create_app
        cls.app = create_app()

    @classmethod
    def tearDownClass(cls):
        for p in reversed(cls.patches):
            p.stop()
        accounts._engine = None

    def setUp(self):
        security._failures.clear()
        # The owner's resume is switched on, as on a real account: the extension only takes jobs of resumes that are on.
        ws = accounts.find_by_email("owner@example.com").workspace()
        config.create_workspace(ws)
        with config.using_workspace(ws):
            path = config.CONFIG_DIR / "roles.json"
            roles = json.loads(path.read_text(encoding="utf-8"))
            roles["roles"] = [{"name": "ds", "enabled": True, "resume": "Resume.docx", "titles": ["Data Scientist"]}]
            config.save_json("roles.json", roles)

    def signed_in(self, email):
        c = TestClient(self.app)
        self.assertEqual(c.post("/api/auth/login", json={"email": email, "password": "secret123"}).status_code, 200)
        return c

    def key_for(self, email):
        r = self.signed_in(email).post("/api/ext/connect", headers=H)
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['key']}"}

    def test_the_key_works_only_for_the_extension_api(self):
        auth = self.key_for("owner@example.com")
        c = TestClient(self.app)
        me = c.get("/api/ext/me", headers=auth)
        self.assertEqual(me.status_code, 200, me.text)
        self.assertEqual(me.json()["email"], "owner@example.com")
        self.assertEqual(c.get("/api/jobs", headers=auth).status_code, 401)        # not a site sign-in
        self.assertEqual(c.get("/api/ext/me").status_code, 401)                    # no key
        self.assertEqual(c.get("/api/ext/me", headers={"Authorization": "Bearer nonsense"}).status_code, 401)
        site = self.signed_in("owner@example.com")
        self.assertEqual(site.get("/api/ext/me").status_code, 401)                 # the cookie is not the key

    def test_start_and_stop_on_the_dashboard_reach_the_extension(self):
        auth = self.key_for("owner@example.com")
        site, c = self.signed_in("owner@example.com"), TestClient(self.app)
        beat = lambda running: c.post("/api/ext/heartbeat", headers=auth,
                                      json={"running": running, "status": "Applying: X"}).json()
        from jobbot.api.routes import extension
        extension._live.clear()  # other tests in this class may have left a Start waiting
        owner = accounts.find_by_email("owner@example.com").id
        extension._entry(owner)["auto_at"] = time.time()  # it looked a moment ago: no start by itself now
        self.assertEqual(beat(False), {"start": False, "stop": False})
        extension.request_start(accounts.find_by_email("owner@example.com").id)  # Start, after the search
        self.assertTrue(site.get("/api/state").json()["extension"]["start_pending"])
        self.assertEqual(beat(False), {"start": True, "stop": False})
        self.assertEqual(beat(True), {"start": False, "stop": False})          # asked once only
        live = site.get("/api/state").json()["extension"]
        self.assertEqual((live["running"], live["status"]), (True, "Applying: X"))
        site.post("/api/run/stop", headers=H)                                  # Stop on the Dashboard
        self.assertEqual(beat(True), {"start": False, "stop": True})
        # Stop holds: not restarted by jobs that wait, nor by an hourly check that just finished; after an hour it may
        with mock.patch.object(extension.db, "to_apply", return_value=["job"]), \
                mock.patch.object(extension.remote_agent, "linkedin_limit_today", return_value=False):
            extension.look_now(owner)
            self.assertEqual(beat(False), {"start": False, "stop": False})
            extension._entry(owner).update(quiet_until=time.time() - 1, auto_at=0)
            self.assertEqual(beat(False), {"start": True, "stop": False})

    def test_apply_automatically_off(self):
        """Off: the extension is handed no job except one you chose ("Let the bot apply"), never starts by itself,
        and a run only searches."""
        from jobbot.api.routes import extension
        self.addCleanup(self._auto_apply_on)                                     # the other tests share this account
        auth = self.key_for("owner@example.com")
        with self.owner_workspace():
            (config.RESUME_DIR / "Resume.docx").write_bytes(b"PK resume")
            settings = config.load_settings()
            settings.update(auto_apply=False, schedule={"enabled": True, "times": ["09:30"], "mode": "run"})
            config.save_json("settings.json", settings)
            conn = db.connect()
            db.insert(conn, **job_row("a1", 95))
            db.insert(conn, **job_row("a2", 80))
            conn.close()
        c = TestClient(self.app)
        nothing = c.post("/api/ext/next", headers=auth).json()
        self.assertIsNone(nothing["job"])
        self.assertIn("Apply automatically is off", nothing["reason"])
        with self.owner_workspace():
            self.assertFalse(extension._auto_start_due({"auto_at": 0}))           # no start on its own
        site = self.signed_in("owner@example.com")
        self.assertTrue(site.post("/api/jobs/a2/apply-next", headers=H).json()["ok"])  # you choose one job
        chosen = c.post("/api/ext/next", headers=auth).json()
        self.assertEqual(chosen["job"]["job_id"], "a2")
        self.assertIs(site.get("/api/state").json()["auto_apply"], False)          # the screens know it is off

    def _auto_apply_on(self):
        with self.owner_workspace():
            settings = config.load_settings()
            settings["auto_apply"] = True
            settings["schedule"] = {**settings.get("schedule", {}), "enabled": False}
            config.save_json("settings.json", settings)

    def _drop_jobs(self, *ids):
        with self.owner_workspace():
            conn = db.connect()
            conn.executemany("DELETE FROM jobs WHERE job_id=?", [(i,) for i in ids])
            conn.commit()
            conn.close()

    def test_linkedin_daily_limit_pauses_until_tomorrow(self):
        """Seen on the server: after LinkedIn's "You reached today's Easy Apply limit", every next job failed the same way
        and lost one of its two tries. Now that job goes back in line, that try not counted, and nothing more is tried
        today."""
        from jobbot.api.routes import extension
        from jobbot.automation import remote_agent
        auth = self.key_for("owner@example.com")
        with self.owner_workspace():
            (config.RESUME_DIR / "Resume.docx").write_bytes(b"PK resume")
            conn = db.connect()
            db.insert(conn, **job_row("L1", 95))
            db.insert(conn, **job_row("L2", 80))
            conn.close()
            mark = config.DATA_DIR / remote_agent.LIMIT_FILE
            self.addCleanup(mark.unlink, missing_ok=True)
        self.addCleanup(self._drop_jobs, "L1", "L2")
        c = TestClient(self.app)
        first = c.post("/api/ext/next", headers=auth).json()
        self.assertEqual(first["job"]["job_id"], "L1")
        r = c.post("/api/ext/finish", headers=auth, json={"session": first["session"], "status": "failed",
                                                           "reason": "Reached today's Easy Apply limit on LinkedIn."})
        self.assertEqual(r.json()["status"], "scored")
        with self.owner_workspace():
            conn = db.connect()
            job = db.get(conn, "L1")
            conn.close()
            self.assertEqual((job["status"], job["attempts"]), ("scored", 0))     # back in line, the try not counted
            self.assertTrue(remote_agent.linkedin_limit_today())
            self.assertFalse(extension._auto_start_due({"auto_at": 0}))
        nothing = c.post("/api/ext/next", headers=auth).json()
        self.assertIsNone(nothing["job"])                                          # L2 is not tried today
        self.assertIn("starts again tomorrow", nothing["reason"])
        self.assertTrue(self.signed_in("owner@example.com").get("/api/state").json()["linkedin_limit"])

    def test_a_closed_tab_does_not_use_up_a_try_once(self):
        """Seen on the server: closing the LinkedIn tab mid-application counted as a failed try, and gave jobs up."""
        auth = self.key_for("owner@example.com")
        with self.owner_workspace():
            (config.RESUME_DIR / "Resume.docx").write_bytes(b"PK resume")
            conn = db.connect()
            db.insert(conn, **job_row("T1", 99))
            conn.close()
        self.addCleanup(self._drop_jobs, "T1")
        c = TestClient(self.app)

        def close_tab():
            nxt = c.post("/api/ext/next", headers=auth).json()
            self.assertEqual(nxt["job"]["job_id"], "T1")
            c.post("/api/ext/finish", headers=auth, json={"session": nxt["session"], "status": "failed",
                                                          "reason": "the LinkedIn tab was closed"})
            with self.owner_workspace():
                conn = db.connect()
                job = db.get(conn, "T1")
                conn.close()
            return job["status"], job["attempts"]

        self.assertEqual(close_tab(), ("scored", 0))     # back in line, the try not counted
        self.assertEqual(close_tab(), ("failed", 1))     # the same again: counted, so it cannot loop

    def test_jobs_stopped_by_the_limit_earlier_go_back_in_line(self):
        self.addCleanup(self._drop_jobs, "G1", "G2")
        with self.owner_workspace():
            conn = db.connect()
            db.insert(conn, **job_row("G1", 90))
            db.update(conn, "G1", status="given_up", attempts=2, error="Reached today's LinkedIn Easy Apply limit.")
            db.insert(conn, **job_row("G2", 90))
            db.update(conn, "G2", status="given_up", attempts=2, error="no Easy Apply button on the job page")
            db._migrate(conn)
            self.assertEqual((db.get(conn, "G1")["status"], db.get(conn, "G1")["attempts"]), ("scored", 1))
            self.assertEqual(db.get(conn, "G2")["status"], "given_up")
            conn.close()

    def owner_workspace(self):
        """A fresh `with` block in the owner's workspace each time it is called."""
        return config.using_workspace(accounts.find_by_email("owner@example.com").workspace())

    def test_daily_runs_start_the_extension_by_itself(self):
        auth = self.key_for("owner@example.com")
        with self.owner_workspace():
            settings = config.load_settings()
            settings["schedule"] = {"enabled": True, "times": ["09:30"], "mode": "run"}
            config.save_json("settings.json", settings)
            conn = db.connect()
            db.insert(conn, **job_row("auto1", 91))
            conn.close()
        from jobbot.api.routes import extension
        extension._live.clear()
        try:
            c = TestClient(self.app)
            beat = lambda: c.post("/api/ext/heartbeat", headers=auth, json={"running": False}).json()
            self.assertTrue(beat()["start"])     # no Dashboard needed: jobs are waiting and daily runs are on
            self.assertFalse(beat()["start"])    # not again for a while
        finally:
            with self.owner_workspace():
                settings["schedule"]["enabled"] = False
                config.save_json("settings.json", settings)
                conn = db.connect()
                db.update(conn, "auto1", status="skipped")
                conn.close()
            extension._live.clear()

    def test_the_extension_log_shows_on_the_dashboard(self):
        import sys
        from jobbot.core import runtime
        auth = self.key_for("owner@example.com")
        real, sys.stdout = sys.stdout, runtime.Tee(sys.stdout)  # what the server does at start
        try:
            TestClient(self.app).post("/api/ext/heartbeat", headers=auth,
                                      json={"running": True, "status": "Applying", "lines": ["Applied: Data Analyst"]})
        finally:
            sys.stdout = real
        log = self.signed_in("owner@example.com").get("/api/state").json()["log"]
        self.assertTrue(any("[Chrome] Applied: Data Analyst" in line for line in log))
        from jobbot.api.routes import extension
        extension._live.clear()

    def test_a_company_site_job_moves_to_apply_yourself(self):
        auth = self.key_for("owner@example.com")
        with self.owner_workspace():
            (config.RESUME_DIR / "Resume.docx").write_bytes(b"PK resume")
            conn = db.connect()
            db.insert(conn, **job_row("site1", 99))
            conn.close()
        c = TestClient(self.app)
        nxt = c.post("/api/ext/next", headers=auth).json()
        self.assertEqual(nxt["job"]["job_id"], "site1")
        c.post("/api/ext/finish", headers=auth, json={"session": nxt["session"], "status": "external"})
        with self.owner_workspace():
            conn = db.connect()
            row = db.get(conn, "site1")
            conn.close()
        self.assertEqual((row["status"], row["apply_type"], row["attempts"]), ("manual", "external", 0))

    def test_applied_by_the_bot_has_its_own_tab(self):
        with self.owner_workspace():
            conn = db.connect()
            db.insert(conn, **{**job_row("botdone", 80), "status": "applied", "applied_by": "bot"})
            db.insert(conn, **{**job_row("youdone", 80), "status": "applied", "applied_by": "you"})
            conn.close()
        site = self.signed_in("owner@example.com")
        bot = [j["job_id"] for j in site.get("/api/jobs?kind=bot").json()]
        easy = [j["job_id"] for j in site.get("/api/jobs?kind=easy").json()]
        self.assertIn("botdone", bot)
        self.assertNotIn("youdone", bot)
        self.assertNotIn("botdone", easy)  # Easy Apply shows only jobs still to do

    def test_applied_by_the_bot_can_be_searched_by_company(self):
        with self.owner_workspace():
            conn = db.connect()
            for jid, company in (("s1", "Acme Analytics"), ("s2", "Zeta Labs"), ("s3", "Data_100%"),
                                 ("s4", "Data 1000")):
                db.insert(conn, **{**job_row(jid, 80), "company": company, "status": "applied", "applied_by": "bot"})
            conn.close()
        site = self.signed_in("owner@example.com")
        found = lambda q: sorted(j["job_id"] for j in site.get("/api/jobs", params={"kind": "bot", "q": q}).json())
        self.assertEqual(found("acme"), ["s1"])          # any case, part of the name
        self.assertEqual(found("  LABS "), ["s2"])
        self.assertEqual(found("_100%"), ["s3"])         # _ and % are searched as typed, not as wildcards
        self.assertEqual(found("nobody"), [])
        self.assertLessEqual({"s1", "s2", "s3", "s4"}, set(found("")))  # no search: every application

    def test_jobs_can_be_searched_by_title_too(self):
        with self.owner_workspace():
            conn = db.connect()
            for jid, company, title, place in (("t1", "Acme", "Data Analyst", "Pune, Maharashtra, India"),
                                               ("t2", "Zeta", "Backend Engineer", "Bengaluru, Karnataka, India"),
                                               ("t3", "Analytica", "Designer", "Remote"),
                                               ("t4", "Orbit", "Full Stack Developer", "Hyderabad, Telangana, India"),
                                               ("t5", "Nova", "Senior Python Developer", "Chennai, Tamil Nadu, India")):
                db.insert(conn, **{**job_row(jid, 80), "company": company, "title": title, "location": place})
            conn.close()
        site = self.signed_in("owner@example.com")
        found = lambda q: sorted(j["job_id"] for j in site.get("/api/jobs", params={"kind": "easy", "q": q}).json())
        self.assertEqual(found("backend"), ["t2"])             # a job title
        self.assertEqual(found("ANALY"), ["t1", "t3"])         # a title (Data Analyst) or a company (Analytica)
        self.assertEqual(found("zeta"), ["t2"])                # a company, as before
        self.assertEqual(found("pune"), ["t1"])                # a city
        self.assertEqual(found("bengaluru"), ["t2"])
        self.assertEqual(found("developer"), ["t4", "t5"])     # part of a title: every kind of developer
        self.assertEqual(found("full stack"), ["t4"])

    def test_every_tab_can_be_searched_and_sorted(self):
        with self.owner_workspace():
            conn = db.connect()
            for jid, company, score in (("o1", "Orbit Beta", 70), ("o2", "orbit Alpha", 95), ("o3", "Orbit Gamma", 60)):
                db.insert(conn, **{**job_row(jid, score), "company": company})  # waiting Easy Apply jobs
            db.insert(conn, **{**job_row("o4", 88), "company": "Orbit Site", "apply_type": "external", "status": "manual"})
            conn.close()
        site = self.signed_in("owner@example.com")
        ids = lambda **p: [j["job_id"] for j in site.get("/api/jobs", params={"q": "orbit", **p}).json()]
        self.assertEqual(ids(kind="easy", sort="score"), ["o2", "o1", "o3"])
        self.assertEqual(ids(kind="easy", sort="score_low"), ["o3", "o1", "o2"])
        self.assertEqual(ids(kind="easy", sort="company"), ["o2", "o1", "o3"])  # Alpha, Beta, Gamma (any case)
        self.assertEqual(ids(kind="easy", sort="'; DROP TABLE jobs; --"), ["o2", "o1", "o3"])  # unknown: the bot's order
        self.assertEqual(ids(kind="site"), ["o4"])  # the search works on Apply yourself too

    def test_disconnect_in_the_extension_reaches_the_dashboard(self):
        auth = self.key_for("mallory@example.com")
        c, site = TestClient(self.app), self.signed_in("mallory@example.com")
        c.post("/api/ext/heartbeat", headers=auth, json={"running": False})
        self.assertIsNotNone(site.get("/api/state").json()["extension"])
        self.assertEqual(c.post("/api/ext/disconnect", headers=auth).status_code, 200)
        self.assertIsNone(site.get("/api/state").json()["extension"])     # "not connected" on the Dashboard
        self.assertFalse(site.get("/api/env").json()["extension_connected"])
        self.assertEqual(c.get("/api/ext/me", headers=auth).status_code, 401)  # the code stopped working

    def test_only_switched_on_resumes_that_exist_are_applied_with(self):
        auth = self.key_for("owner@example.com")
        with self.owner_workspace():
            (config.RESUME_DIR / "Resume.docx").write_bytes(b"PK resume")
            path = config.CONFIG_DIR / "roles.json"
            roles = json.loads(path.read_text(encoding="utf-8"))
            roles["roles"] += [{"name": "off", "enabled": False, "resume": "Off.docx", "titles": ["X"]}]
            config.save_json("roles.json", roles)
            (config.RESUME_DIR / "Off.docx").write_bytes(b"PK off")       # Gone.docx was deleted (with its role)
            conn = db.connect()
            db.insert(conn, **job_row("off1", 99, resume="Off.docx"))       # best score, but its resume is off
            db.insert(conn, **job_row("gone1", 98, resume="Gone.docx"))     # its resume was deleted
            db.insert(conn, **job_row("on1", 70))
            conn.close()
        c, picked = TestClient(self.app), []
        for _ in range(10):                                                  # everything the extension would take
            nxt = c.post("/api/ext/next", headers=auth)
            self.assertEqual(nxt.status_code, 200, nxt.text)                 # the deleted resume does not block
            if not nxt.json().get("job"):
                break
            picked.append(nxt.json()["job"]["job_id"])
        self.assertIn("on1", picked)
        self.assertNotIn("off1", picked)
        self.assertNotIn("gone1", picked)

    def test_find_recruiter_shows_progress_then_the_result(self):
        from jobbot.api.routes import contacts as contacts_route
        with self.owner_workspace():
            conn = db.connect()
            db.insert(conn, **{**job_row("find1", 88), "status": "manual", "apply_type": "external"})
            conn.close()
        site = self.signed_in("owner@example.com")
        later = []
        result = {"outcome": "sent", "message": "Email sent to hr@acme.example at Acme, with Resume.docx attached."}
        with mock.patch.object(contacts_route, "browser_task_when_free", side_effect=lambda name, fn, **kw: later.append(fn)),                 mock.patch.object(contacts_route.outreach, "after_apply", return_value=result):
            self.assertTrue(site.post("/api/contacts/find1/find", headers=H).json()["ok"])
            self.assertEqual(site.get("/api/contacts/find1/find").json()["state"], "running")
            with self.owner_workspace():                                   # as the background thread runs it
                later[0](None)                                             # the look-up finishes
        done = site.get("/api/contacts/find1/find").json()
        self.assertEqual((done["state"], done["outcome"]), ("done", "sent"))
        self.assertIn("Email sent to hr@acme.example", done["message"])

    def test_a_background_error_shows_once_not_on_every_refresh(self):
        from jobbot.api import state
        site = self.signed_in("owner@example.com")
        state.state_for(accounts.find_by_email("owner@example.com").id)["task_error"] = "Finding HR contacts: failed"
        self.assertEqual(site.get("/api/state").json()["task_error"], "Finding HR contacts: failed")
        self.assertIsNone(site.get("/api/state").json()["task_error"])  # a refresh does not bring it back

    def test_the_extension_downloads_as_a_zip(self):
        import io
        import zipfile
        r = self.signed_in("owner@example.com").get("/api/extension.zip")
        self.assertEqual(r.status_code, 200)
        names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
        for name in ("manifest.json", "background.js", "page.js", "snapshot.js", "popup.html", "icons/128.png"):
            self.assertIn(name, names)   # at the top, so the unzipped folder is the one to load
        self.assertEqual(TestClient(self.app).get("/api/extension.zip").status_code, 401)  # signed-in users only

    def test_a_new_key_or_disconnect_cancels_the_old_one(self):
        old = self.key_for("mallory@example.com")
        new = self.key_for("mallory@example.com")
        c = TestClient(self.app)
        site = self.signed_in("mallory@example.com")
        self.assertFalse(site.get("/api/env").json()["extension_seen"])  # a code alone is not "Connected"
        self.assertEqual(c.get("/api/ext/me", headers=old).status_code, 401)
        self.assertEqual(c.get("/api/ext/me", headers=new).status_code, 200)
        self.assertTrue(site.get("/api/env").json()["extension_seen"])   # the extension checked in
        site.delete("/api/ext/connect", headers=H)
        self.assertFalse(site.get("/api/env").json()["extension_seen"])
        self.assertEqual(c.get("/api/ext/me", headers=new).status_code, 401)

    def test_an_ai_failure_on_a_step_pauses_instead_of_breaking_the_connection(self):
        """Seen on the server: a Gemini error on a step became a 500, which the extension took for a dropped
        connection and retried in a loop. Now the job stays queued and the extension pauses with the reason."""
        auth = self.key_for("owner@example.com")
        user = accounts.find_by_email("owner@example.com")
        token = config.set_workspace(user.workspace())
        try:
            (config.RESUME_DIR / "Resume.docx").write_bytes(b"PK resume")
            conn = db.connect()
            db.insert(conn, **job_row("p1", 95))
            conn.close()
        finally:
            config._workspace.reset(token)
        c = TestClient(self.app)
        nxt = c.post("/api/ext/next", headers=auth).json()
        snap = {"url": "https://www.linkedin.com/jobs/view/p1/", "title": "Apply", "in_dialog": True, "errors": [],
                "elements": [{"i": 1, "tag": "button", "text": "Next"}], "text": "Contact info"}
        with mock.patch("jobbot.ai.llm.ask_json", side_effect=llm.LLMError("models/x is not found")):
            r = c.post("/api/ext/step", headers=auth, json={"session": nxt["session"], "snapshot": snap, "results": []})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["status"], "paused")
        self.assertIn("could not answer", r.json()["reason"])
        token = config.set_workspace(user.workspace())
        try:
            conn = db.connect()
            self.assertEqual(db.get(conn, "p1")["status"], "scored")   # still queued, no try used up
            conn.close()
        finally:
            config._workspace.reset(token)

    def test_next_job_then_a_step_then_finish(self):
        auth = self.key_for("owner@example.com")
        user = accounts.find_by_email("owner@example.com")
        token = config.set_workspace(user.workspace())
        try:
            (config.RESUME_DIR / "Resume.docx").write_bytes(b"PK resume")
            conn = db.connect()
            db.insert(conn, **job_row("j1", 95))
            db.insert(conn, **job_row("j2", 80))
            conn.close()
        finally:
            config._workspace.reset(token)
        c = TestClient(self.app)
        site = self.signed_in("owner@example.com")
        self.assertTrue(site.post("/api/jobs/j2/apply-next", headers=H).json()["extension"])  # "Apply now"
        first = c.post("/api/ext/next", headers=auth).json()
        self.assertEqual(first["job"]["job_id"], "j2")                              # "Apply now" goes first
        second = c.post("/api/ext/next", headers=auth).json()
        self.assertEqual(second["job"]["job_id"], "j1")                             # then the best score
        first, second = second, first
        resume = c.get(f"/api/ext/resume/{first['session']}", headers=auth).json()
        self.assertEqual(resume["name"], "Resume.docx")
        r = c.post("/api/ext/finish", headers=auth, json={"session": first["session"], "status": "failed",
                                                           "reason": "no Easy Apply button"})
        self.assertEqual(r.json()["status"], "failed")
        self.assertEqual(c.post("/api/ext/finish", headers=auth,
                                json={"session": first["session"], "status": "failed"}).status_code, 404)  # ended
        signed_out = c.post("/api/ext/finish", headers=auth, json={"session": second["session"], "status": "signed_out"})
        self.assertEqual(signed_out.json()["status"], "scored")                     # stays queued
        env = self.signed_in("owner@example.com").get("/api/env").json()
        self.assertTrue(env["extension_connected"])
        self.assertIn("Chrome is not signed in", env["linkedin_signin_needed"])


SNAP = {"url": "https://www.linkedin.com/jobs/view/j1/", "title": "Apply", "in_dialog": True, "errors": [],
        "elements": [{"i": 0, "tag": "input", "type": "text", "label": "Email address"},
                     {"i": 1, "tag": "input", "type": "text", "label": "How many years of Rust experience?", "required": True},
                     {"i": 2, "tag": "button", "text": "Submit application"}],
        "text": "Apply to Acme Contact info"}


class TelegramQuestionsTest(unittest.TestCase):
    """A new question reaches Telegram; replying there saves the answer like the Questions page does."""

    def setUp(self):
        self.conn = temp_db()
        db.insert(self.conn, **{**job_row(), "status": "needs_answer", "error": "question: Notice period in days?"})
        db.open_question(self.conn, "Notice period in days?", [], "j1", "Acme")

    def tearDown(self):
        self.conn.close()

    def test_reply_on_telegram_answers_the_question(self):
        from jobbot.integrations import notify, telegram_questions
        sent = []

        def post(url, data=None, timeout=None):
            sent.append(data)
            return mock.Mock(json=lambda: {"ok": True, "result": {"message_id": 41}})
        updates = {"result": [{"update_id": 7, "message": {"chat": {"id": 123}, "text": "30",
                                                           "reply_to_message": {"message_id": 41}}}]}
        with mock.patch.object(notify, "_tg", return_value=("https://api.example/bot", "123")), \
                mock.patch.object(telegram_questions.requests, "post", side_effect=post), \
                mock.patch.object(telegram_questions.requests, "get", return_value=mock.Mock(json=lambda: updates)):
            self.assertTrue(telegram_questions.send("Notice period in days?", ["15", "30"], dict(db.get(self.conn, "j1"))))
            self.assertIn("Notice period in days?", sent[0]["text"])
            self.assertIn("keyboard", sent[0]["reply_markup"])          # options are buttons to tap
            self.assertEqual(telegram_questions.collect(), 1)
        self.assertEqual(db.find_answer(self.conn, "Notice period in days?")["answer"], "30")
        self.assertEqual(db.get(self.conn, "j1")["status"], "scored")  # the job goes back in line
        self.assertEqual(db.open_questions(self.conn), [])
        self.assertIn("Saved: 30", sent[-1]["text"])                    # the reply confirms it

    def _telegram(self, updates, sent):
        from jobbot.integrations import notify, telegram_questions

        def post(url, data=None, timeout=None):
            sent.append(data)
            return mock.Mock(json=lambda: {"ok": True, "result": {"message_id": 41}})
        return (mock.patch.object(notify, "_tg", return_value=("https://api.example/bot", "123")),
                mock.patch.object(telegram_questions.requests, "post", side_effect=post),
                mock.patch.object(telegram_questions.requests, "get", side_effect=lambda *a, **k: mock.Mock(json=lambda: {"result": updates.pop(0) if updates else []})))

    def test_telegram_tap_edit_and_late_reply_all_work(self):
        """A tapped option (a plain message) answers the open question; editing it changes the answer; replying
        again to the question message changes it too; a message with nothing waiting gets a clear reply."""
        from jobbot.integrations import telegram_questions
        sent = []
        chat = {"id": 123}
        updates = [[{"update_id": 1, "message": {"message_id": 90, "chat": chat, "text": "15"}}],           # tapped
                   [{"update_id": 2, "edited_message": {"message_id": 90, "chat": chat, "text": "45"}}],   # edited
                   [{"update_id": 3, "message": {"message_id": 91, "chat": chat, "text": "60",
                                                 "reply_to_message": {"message_id": 41}}}],               # late reply
                   [{"update_id": 4, "message": {"message_id": 92, "chat": chat, "text": "hello"}}]]       # nothing open
        a, b, c = self._telegram(updates, sent)
        with a, b, c:
            telegram_questions.send("Notice period in days?", ["15", "30"], dict(db.get(self.conn, "j1")))
            self.assertEqual(telegram_questions.collect(), 1)
            self.assertEqual(db.find_answer(self.conn, "Notice period in days?")["answer"], "15")
            self.assertEqual(db.get(self.conn, "j1")["status"], "scored")
            self.assertEqual(telegram_questions.collect(), 1)
            self.assertEqual(db.find_answer(self.conn, "Notice period in days?")["answer"], "45")
            self.assertIn("Changed to: 45", sent[-1]["text"])
            self.assertEqual(telegram_questions.collect(), 1)
            self.assertEqual(db.find_answer(self.conn, "Notice period in days?")["answer"], "60")
            self.assertEqual(telegram_questions.collect(), 0)
            self.assertIn("No question is waiting", sent[-1]["text"])
        self.assertEqual(db.open_questions(self.conn), [])


class RecruiterEmailAfterApplyTest(unittest.TestCase):
    """After the extension applies: the recruiter it read in Chrome is emailed with the job's resume, and the HR
    contacts page shows the email as sent to that company."""

    def setUp(self):
        self.conn = temp_db()
        (config.RESUME_DIR / "Resume_DS.docx").write_bytes(b"PK resume")
        db.insert(self.conn, **{**job_row(resume="Resume_DS.docx"), "status": "applied", "applied_by": "bot"})

    def tearDown(self):
        self.conn.close()

    def test_found_emailed_and_shown(self):
        from jobbot.api.routes import contacts as contacts_page
        from jobbot.automation import contacts, outreach
        pages = {"team": [{"name": "Priya Sharma", "title": "Recruiter", "profile": "https://www.linkedin.com/in/priya",
                           "contact": "Email priya.sharma@acme.example", "about": "", "posts": ""}]}
        sent = []
        with mock.patch.object(outreach.gmail, "can_send", return_value=True),                 mock.patch.object(outreach.gmail, "send_email", side_effect=lambda to, subject, body, attachments=None:
                                  sent.append((to, subject, attachments))),                 mock.patch.object(outreach.llm, "ask_json", return_value={"subject": "Data Scientist application",
                                                                          "body": "Hello Priya, I applied today."}),                 mock.patch.object(contacts, "_own_details", return_value=(set(), set())):
            result = outreach.after_apply(None, dict(db.get(self.conn, "j1")), {}, {"personal": {"full_name": "A"}}, pages)
            again = outreach.after_apply(None, dict(db.get(self.conn, "j1")), {}, {"personal": {"full_name": "A"}}, pages)
            db.insert(self.conn, **{**job_row("j9", resume="Resume_DS.docx"), "company": "Globex", "status": "applied"})
            with mock.patch.object(contacts, "_company_website", return_value=None):
                nobody = outreach.after_apply(None, dict(db.get(self.conn, "j9")), {}, {}, {"team": []})
        self.assertEqual(result["outcome"], "sent")
        self.assertIn("Email sent to priya.sharma@acme.example at Acme", result["message"])
        self.assertEqual(again["outcome"], "already")       # never emails the same person twice for a job
        self.assertEqual(nobody["outcome"], "none")
        self.assertIn("No hiring contact found for Globex", nobody["message"])
        later = outreach.after_apply(None, dict(db.get(self.conn, "j1")), {}, {}, None)
        self.assertEqual(later["outcome"], "already")       # Find recruiter later still knows the saved contact
        self.assertEqual(len(sent), 1)
        to, subject, attachments = sent[0]
        self.assertEqual(to, "priya.sharma@acme.example")
        self.assertEqual([a.name for a in attachments], ["Resume_DS.docx"])  # the resume chosen for this job
        page = contacts_page.list_contacts()                                 # what the HR contacts page shows
        job = next(j for j in page["jobs"] if j["job_id"] == "j1")
        self.assertEqual(job["company"], "Acme")
        self.assertIn("priya.sharma@acme.example", [c["value"] for c in job["contacts"]])
        self.assertEqual([(m["channel"], m["recipient"], m["status"]) for m in job["messages"]],
                         [("email", "priya.sharma@acme.example", "sent")])
        self.assertEqual(page["sent_today"], 1)

    def test_the_lookup_waits_while_a_search_holds_the_browser(self):
        import threading
        import time as clock
        from jobbot.api import state
        ran = threading.Event()
        self.assertTrue(state.acquire_browser())              # a search is running
        with mock.patch("jobbot.automation.browser.Browser") as browser:
            browser.return_value.__enter__.return_value = mock.Mock(pages=[mock.Mock()])
            state.browser_task_when_free("Finding HR contacts for Acme", lambda page: ran.set())
            clock.sleep(1)
            self.assertFalse(ran.is_set())                    # waiting, not skipped
            state.release_browser()                           # the search ends
            self.assertTrue(ran.wait(15))                     # then the recruiter look-up runs
        self.assertIsNone(state._browser_owner)            # and gives the browser back


class BrowserLockTest(unittest.TestCase):
    def test_a_stale_chrome_lock_is_cleared(self):
        """A lock left by a Chrome that is gone (a restarted server) used to make the next start hang."""
        from jobbot.automation import browser
        folder = Path(tempfile.mkdtemp())
        for name in ("SingletonLock", "SingletonCookie", "SingletonSocket"):
            (folder / name).write_text("old-host-1234")
        (folder / "Default").mkdir()
        browser._clear_stale_lock(folder)
        self.assertEqual(sorted(f.name for f in folder.iterdir()), ["Default"])


class RemoteAgentTest(unittest.TestCase):
    def setUp(self):
        self.conn = temp_db()
        db.insert(self.conn, **job_row())
        settings = config.load_settings()
        self.sid = remote_agent.start(7, dict(db.get(self.conn, "j1")), settings, {}, {"name": "Nitin"})
        self.agent = remote_agent.get(self.sid, 7)

    def tearDown(self):
        self.conn.close()

    def reply(self, *actions):
        return mock.patch("jobbot.ai.llm.ask_json", return_value={"thought": "FORM", "actions": list(actions)})

    def test_fills_then_submits_then_sees_the_confirmation(self):
        with mock.patch.object(config, "secret", lambda k, d="": "me@example.com" if k == "APPLY_EMAIL" else d):
            self.agent.email = "me@example.com"
        with self.reply({"type": "fill", "i": 0, "value": "{{EMAIL}}"}, {"type": "click", "i": 2},
                        {"type": "fill", "i": 1, "value": "never sent"}):
            out = self.agent.step(SNAP, [])
        self.assertEqual(out["actions"][0]["value"], "me@example.com")
        self.assertEqual([a["type"] for a in out["actions"]], ["fill", "click"])   # nothing after a click
        self.assertTrue(self.agent.submit_clicked)
        done = self.agent.step({**SNAP, "text": "Your application was sent to Acme"}, ["filled [0]", "clicked [2]"])
        self.assertEqual(done["status"], "applied")
        row = db.get(self.conn, "j1")
        self.assertEqual((row["status"], row["applied_by"]), ("applied", "bot"))
        self.assertIsNone(remote_agent.get(self.sid, 7))                          # the session is over

    def test_a_new_question_is_asked_on_the_site(self):
        with self.reply({"type": "ask_user", "i": 1, "question": "How many years of Rust experience?"}):
            out = self.agent.step(SNAP, [])
        self.assertEqual(out["status"], "needs_answer")
        row = db.get(self.conn, "j1")
        self.assertEqual((row["status"], row["error"], row["attempts"]),
                         ("needs_answer", "question: How many years of Rust experience?", 0))
        self.assertTrue(db.open_questions(self.conn))

    def test_a_saved_answer_is_used_without_asking(self):
        db.save_answer(self.conn, "How many years of Rust experience?", "2")
        answers = [{"thought": "FORM", "actions": [{"type": "ask_user", "question": "How many years of Rust experience?"}]},
                   {"thought": "FORM", "actions": [{"type": "fill", "i": 1, "value": "2"}]}]
        with mock.patch("jobbot.ai.llm.ask_json", side_effect=answers):
            out = self.agent.step(SNAP, [])
        self.assertEqual(out["actions"], [{"type": "fill", "i": 1, "value": "2"}])

    def test_a_location_box_gets_a_suggestion_picked_not_just_typed(self):
        """LinkedIn's Location box only takes a city from its list: typing alone left page 1 invalid and the bot
        clicked Next in circles. A fill there becomes a select; a value longer than a field's limit is trimmed."""
        snap = {**SNAP, "elements": [
            {"i": 0, "tag": "input", "role": "combobox", "expanded": False, "label": "Location (city)", "required": True},
            {"i": 1, "tag": "input", "label": "Which models have you worked with?", "maxlength": "20"},
            {"i": 2, "tag": "button", "text": "Next"}]}
        with self.reply({"type": "fill", "i": 0, "value": "Kozhikode"},
                        {"type": "fill", "i": 1, "value": "LLMs, Diffusion, Speech models"}, {"type": "click", "i": 2}):
            out = self.agent.step(snap, [])
        self.assertEqual(out["actions"][0], {"type": "select", "i": 0, "value": "Kozhikode"})
        self.assertEqual(out["actions"][1]["value"], "LLMs, Diffusion, Spe")
        self.assertLessEqual(len(out["actions"][1]["value"]), 20)
        self.assertEqual(out["actions"][2]["type"], "click")
        self.assertIn("never fill", remote_agent.EASY_APPLY_PROMPT)

    def test_only_safe_actions_reach_the_browser(self):
        answers = [{"thought": "FORM", "actions": [{"type": "goto", "url": "https://evil.example"}]},
                   {"thought": "FORM", "actions": [{"type": "fill", "i": 1, "value": "1"}]}]
        with mock.patch("jobbot.ai.llm.ask_json", side_effect=answers):
            out = self.agent.step(SNAP, [])
        self.assertEqual(out, {"actions": [{"type": "fill", "i": 1, "value": "1"}]})  # goto refused, never sent
        with self.reply({"type": "goto", "url": "https://evil.example"}):
            out = self.agent.step(SNAP, [])
        self.assertEqual(out["status"], "needs_human")                              # asked again and again: stop
        self.setUp()
        with self.reply({"type": "fill", "i": 1, "value": "{{PASSWORD}}"}, {"type": "need_human", "reason": "stuck"}):
            out = self.agent.step(SNAP, [])
        self.assertEqual(out["status"], "needs_human")


class ExtensionFilesTest(unittest.TestCase):
    def test_extension_snapshot_matches_the_server_one(self):
        js = (config.PROJECT / "extension" / "snapshot.js").read_text(encoding="utf-8")
        self.assertIn(snapshot._SNAPSHOT_JS.strip(), js)

    def test_easy_apply_search_and_fast_form_model(self):
        from types import SimpleNamespace
        from jobbot.ai import llm
        from jobbot.automation import linkedin
        role = SimpleNamespace(titles=["Analyst"], posted_within_hours=168, linkedin_job_type_codes=lambda: ["F"],
                               linkedin_experience_codes=lambda: ["2"])
        loc = SimpleNamespace(name="India", work_types=["remote"])
        self.assertEqual(linkedin.search_params(role, loc, easy_only=True)["f_AL"], "true")  # LinkedIn's own filter
        self.assertNotIn("f_AL", linkedin.search_params(role, loc))
        self.assertEqual(linkedin.search_params(role, loc)["f_TPR"], "r604800")             # 1 week
        temp_db().close()
        form = llm.models_for("form", "gemini")
        self.assertIn("lite", form[0])                                       # fast model first for forms
        self.assertTrue(set(llm.models_for("agent", "gemini")) <= set(form))  # stronger ones as backup

    def test_manifest_asks_only_for_linkedin_up_front(self):
        import json
        m = json.loads((config.PROJECT / "extension" / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(m["manifest_version"], 3)
        self.assertEqual(m["host_permissions"], ["https://www.linkedin.com/*"])
        for name in ("background.js", "page.js", "popup.html", "popup.js", "icons/128.png"):
            self.assertTrue((config.PROJECT / "extension" / name).exists(), name)
        page = (config.PROJECT / "extension" / "page.js").read_text(encoding="utf-8")
        self.assertTrue(re.search(r"function JOBBOT_ACT\(actions, files\)", page))


if __name__ == "__main__":
    unittest.main()
