"""End-to-end tests: a real AutoApply server, driven in a real browser the way a person uses it.

Run:  ..\\.venv\\Scripts\\python.exe -m unittest tests_e2e.test_e2e -v      (from backend/)
Every test fails on console errors or uncaught exceptions, so broken pages are caught even when they look fine.
Screenshots of every page land in tests_e2e/artifacts/.
"""
import unittest
from datetime import datetime

from playwright.sync_api import expect, sync_playwright

from tests_e2e.harness import ARTIFACTS, OWNER, PASSWORD, PageWatch, Server, launch_browser

PAGES = ["dashboard", "resumes", "jobs", "tracker", "contacts", "questions", "profile", "setup", "settings", "help", "admin"]
SECOND = "member@e2e.test"
server = pw = browser = None


def setUpModule():
    global server, pw, browser
    ARTIFACTS.mkdir(parents=True, exist_ok=True)
    server = Server()
    pw = sync_playwright().start()
    browser = launch_browser(pw)


def tearDownModule():
    for close in (lambda: browser.close(), lambda: pw.stop(), lambda: server.stop()):
        try:
            close()
        except Exception:
            pass


def sign_up(page, email, name="E2E User"):
    page.goto(server.base + "/signup")
    page.fill("#su-name", name)
    page.fill("#su-email", email)
    page.click("#f-signup button[type=submit]")
    expect(page.locator("#f-verify")).to_be_visible()
    page.fill("#v-code", server.code_for(email))
    page.fill("#v-pass", PASSWORD)
    page.click("#f-verify button[type=submit]")
    page.wait_for_url("**/app**")
    expect(page.locator("#page-title")).to_have_text("Home")


def go(page, page_id):
    page.evaluate(f"location.hash = '{page_id}'")
    expect(page.locator(f".nav-item[data-page={page_id}]")).to_have_class("nav-item active")
    page.wait_for_timeout(600)  # let the page load its data


def seed_jobs(workspace):
    """Two Easy Apply jobs and two company-site jobs, as a search would leave them."""
    db_file = workspace / "data" / "jobs.db"
    db_file.parent.mkdir(parents=True, exist_ok=True)
    from jobbot.core import config, db  # schema comes from the app itself
    with config.using_workspace(workspace):
        conn = db.connect()
        now = datetime.now().isoformat(timespec="seconds")
        rows = [("e1", "Backend Engineer", "Acme", "easy", "scored", 88), ("e2", "Data Analyst", "Globex", "easy", "scored", 76),
                ("s1", "ML Engineer", "Initech", "external", "manual", 91), ("s2", "AI Intern", "Umbrella", "external", "manual", 70),
                ("e3", "Python Developer", "Hooli", "easy", "manual", 84)]   # an Easy Apply job you moved to Apply yourself
        for jid, title, company, kind, status, score in rows:
            db.insert(conn, job_id=jid, title=title, company=company, location="India", url=f"https://example.com/{jid}",
                      apply_type=kind, status=status, score=score, resume="Resume_SDE.docx", created_at=now)
        conn.execute("INSERT INTO questions (question, question_norm, options, job_id, company, status, created_at) "
                     "VALUES ('Are you willing to work night shifts?', 'willing work night shifts', '[]', 'e1', 'Acme', 'open', ?)", (now,))
        conn.commit()
        conn.close()


class EndToEnd(unittest.TestCase):
    """Runs in order (test_01 ... test_14) on one owner account and one member account."""

    @classmethod
    def setUpClass(cls):
        cls.ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        cls.page = cls.ctx.new_page()
        cls.page.on("dialog", lambda d: d.accept())
        cls.watch = PageWatch(cls.page, server.base)

    @classmethod
    def tearDownClass(cls):
        cls.ctx.close()

    def tearDown(self):
        errors = self.watch.take()
        if errors:
            self.page.screenshot(path=str(ARTIFACTS / f"FAILED-{self._testMethodName}.png"))
        self.assertEqual(errors, [], "Browser console errors or exceptions")

    # ---------- public pages ----------

    def test_01_public_pages(self):
        p = self.page
        for path, text in [("/", "AutoApply"), ("/docs", "How AutoApply works"), ("/login", "Sign in"), ("/signup", "Create your account"),
                           ("/privacy", "Google API Services User Data Policy"), ("/terms", "Terms of use"),
                           ("/about", "Nitin Kumar")]:
            p.goto(server.base + path)
            expect(p.locator("body")).to_contain_text(text)
        p.goto(server.base + "/about")
        expect(p.locator("body")).to_contain_text("nitbit710@gmail.com")  # support contact on the About page
        p.goto(server.base + "/")
        p.click(".hero [data-video]")                                            # the setup guide opens in a pop-up
        expect(p.locator("#video-dialog")).to_be_visible()
        p.click("#video-dialog [data-close]")
        expect(p.locator("#video-dialog")).to_be_hidden()

    def test_02_signed_out_is_blocked(self):
        p = self.page
        p.goto(server.base + "/app")
        p.wait_for_url("**/login")
        self.assertEqual(p.request.get(server.base + "/api/state").status, 401)
        self.assertEqual(p.request.post(server.base + "/api/run/start", headers={"X-JobBot": "1"}).status, 401)

    # ---------- owner journey ----------

    def test_03_owner_signs_up(self):
        sign_up(self.page, OWNER, "Owner Person")
        expect(self.page.locator(".nav-item[data-page=admin]")).to_be_visible()  # owner sees Admin
        guide = self.page.locator("#checklist-card")                            # the Get started guide
        expect(guide).to_be_visible()
        expect(guide.locator("#checklist li")).to_have_count(6)
        expect(guide.locator("#gs-next [data-go]")).to_be_visible()             # the next step has its button

    def test_04_every_page_loads(self):
        p = self.page
        for width, label in ((1440, "desktop"), (390, "mobile")):
            p.set_viewport_size({"width": width, "height": 900})
            for page_id in PAGES:
                go(p, page_id)
                overflow = p.evaluate("document.documentElement.scrollWidth - document.documentElement.clientWidth")
                self.assertLessEqual(overflow, 1, f"{page_id} scrolls sideways on {label}")
                p.screenshot(path=str(ARTIFACTS / f"{label}-{page_id}.png"))
        p.set_viewport_size({"width": 1440, "height": 900})

    def test_05_theme_toggle_persists(self):
        p = self.page
        before = p.evaluate("document.documentElement.dataset.theme || ''")
        p.click("#theme")
        after = p.evaluate("document.documentElement.dataset.theme")
        self.assertNotEqual(before, after)
        p.reload()
        self.assertEqual(p.evaluate("document.documentElement.dataset.theme"), after)
        p.click("#theme")  # back

    def test_06_profile_required_fields(self):
        p = self.page
        go(p, "profile")
        notice = p.locator("#profile-missing")
        expect(notice).to_be_visible()
        filled = lambda: int(notice.locator(".pp-words b").inner_text().split()[0])  # "N of M required fields filled"
        before = filled()
        p.locator("label.field", has_text="First name").locator("input").fill("Owner")
        p.locator("label.field", has_text="Last name").locator("input").fill("Person")
        p.locator("label.field", has_text="Phone number").locator("input").fill("9876543210")
        p.locator("#save:visible").click()
        expect(p.locator("#toast")).to_contain_text("Saved")
        expect(notice.locator(".pp-words b")).to_contain_text(f"{before + 3} of")
        self.assertEqual(filled(), before + 3)
        profile = p.request.get(server.base + "/api/profile").json()
        self.assertEqual(profile["personal"]["full_name"], "Owner Person")  # kept in step automatically

    def test_07_settings_save_and_reload(self):
        p = self.page
        go(p, "settings")
        p.fill("#s-cap", "7")
        picker = p.locator("#s-times")
        while picker.locator("[data-remove]").count():                 # clear the run times, then add two
            picker.locator("[data-remove]").first.click()
        expect(picker).to_contain_text("No times yet")
        for t in ("18:30", "09:30", "09:30"):                           # a repeat is ignored; times are kept in order
            picker.locator("input[type=time]").fill(t)
            picker.get_by_role("button", name="Add time").click()
        expect(picker.locator(".time-chip")).to_have_text(["9:30 AM ×", "6:30 PM ×"])
        expect(p.locator("#s-skip-unpaid")).to_be_checked()             # on by default
        p.locator("label.toggle:has(#s-skip-unpaid)").click()
        p.locator("#save:visible").click()
        expect(p.locator("#toast")).to_contain_text("Settings saved")
        self.assertIs(p.request.get(server.base + "/api/settings").json()["skip_unpaid"], False)
        p.reload()
        go(p, "settings")
        expect(p.locator("#s-skip-unpaid")).not_to_be_checked()
        p.locator("label.toggle:has(#s-skip-unpaid)").scroll_into_view_if_needed()
        p.screenshot(path=str(ARTIFACTS / "settings_unpaid.png"))
        s = p.request.get(server.base + "/api/settings").json()
        self.assertEqual(s["daily_application_cap"], 7)
        self.assertEqual(s["schedule"]["times"], ["09:30", "18:30"])
        self.assertFalse(s["review_before_submit"])
        go(p, "dashboard")
        expect(p.locator("#stats")).to_contain_text("/ 7")  # Home shows today's applications against the new limit

    def test_08_setup_key_saved_never_shown(self):
        p = self.page
        go(p, "setup")
        p.fill("#env-GEMINI_API_KEY", "dummy-e2e-key-123")
        p.click("#save-keys")
        expect(p.locator("#kf-GEMINI_API_KEY .key-saved")).to_be_visible()
        expect(p.locator("#st-ai")).to_have_text("Key saved")
        self.assertNotIn("dummy-e2e-key-123", p.request.get(server.base + "/api/env").text())
        p.click("[data-test-key=GEMINI_API_KEY]")                       # a fake key fails with a clear message
        expect(p.locator("#kr-GEMINI_API_KEY")).to_have_class("key-result bad", timeout=60000)
        expect(p.locator("#kr-GEMINI_API_KEY")).to_contain_text("did not work")
        self.watch.errors = [e for e in self.watch.errors if "/api/llm/test" not in e]  # that 400 was the point
        p.click("[data-replace=GEMINI_API_KEY]")
        expect(p.locator("#env-GEMINI_API_KEY")).to_be_visible()
        p.click("[data-cancel=GEMINI_API_KEY]")
        expect(p.locator("#kf-GEMINI_API_KEY .key-saved")).to_be_visible()

    def test_09_jobs_tabs_and_counting(self):
        p = self.page
        seed_jobs(server.workspace(None))
        go(p, "jobs")
        p.click("[data-tab=easy]")
        expect(p.locator("#rows tr")).to_have_count(2)
        p.click("[data-tab=site]")
        expect(p.locator("#rows tr")).to_have_count(3)   # includes the Search only Easy Apply match
        # Hand that one back to the bot
        easy_row = p.locator("#rows tr", has_text="Python Developer")
        easy_row.locator("summary.dd-toggle").click()
        easy_row.locator("[data-botapply]").click()
        expect(p.locator("#toast")).to_contain_text("Moved to the bot")
        expect(p.locator("#rows tr")).to_have_count(2)
        p.click("[data-tab=easy]")
        expect(p.locator("#rows tr")).to_have_count(3)
        p.click("[data-tab=site]")
        # Mark a company-site job as applied through the row's menu
        row = p.locator("#rows tr", has_text="ML Engineer")
        row.locator("summary.dd-toggle").click()
        row.locator("[data-done]").click()
        expect(p.locator("#toast")).to_contain_text("Marked as applied")
        expect(p.locator("#rows tr", has_text="ML Engineer")).to_have_count(0)  # Apply yourself holds only what is left
        p.click("[data-tab=applied]")                                        # every application is under Applied
        p.select_option("#filter", "you")
        expect(p.locator("#rows tr", has_text="ML Engineer")).to_contain_text("Applied by you")
        state = p.request.get(server.base + "/api/state").json()
        self.assertEqual(state["applied"]["you_today"], 1)
        self.assertEqual(state["applied_today"], 0)  # the bot's daily limit is not used up
        go(p, "dashboard")
        expect(p.locator("#stats")).to_contain_text("1 you")
        expect(p.locator("#needs")).to_contain_text("to apply to yourself")  # Needs you points to the rest
        go(p, "jobs")
        p.click("[data-tab=site]")
        row = p.locator("#rows tr", has_text="AI Intern")
        expect(row.locator("[data-find]")).to_have_text("Find recruiter")
        # The daily automatic switch (Settings) saves a schedule
        go(p, "settings")
        if not p.locator("#s-sched").is_checked():
            p.locator("label.toggle", has=p.locator("#s-sched")).click()
        p.locator("#save:visible").click()
        expect(p.locator("#toast")).to_contain_text("Settings saved")
        sched = p.request.get(server.base + "/api/settings").json()["schedule"]
        self.assertTrue(sched["enabled"])
        self.assertTrue(sched["times"])

    def test_09b_remove_jobs_one_or_many_with_undo(self):
        p = self.page
        go(p, "jobs")
        p.click("[data-tab=easy]")
        p.select_option("#filter", "")
        expect(p.locator("#rows tr")).to_have_count(3)
        expect(p.locator("#pick-bar")).to_be_hidden()
        # Tick two jobs: the bar says how many, Remove takes them off the list and out of the counts
        p.locator("#rows tr", has_text="Backend Engineer").locator(".pick").check()
        p.locator("#rows tr", has_text="Data Analyst").locator(".pick").check()
        expect(p.locator("#pick-count")).to_have_text("2 selected")
        p.click("#pick-remove")
        expect(p.locator("#toast")).to_contain_text("Removed 2 jobs")
        expect(p.locator("#rows tr")).to_have_count(1)
        expect(p.locator("#pick-bar")).to_be_hidden()
        self.assertEqual(p.request.get(server.base + "/api/state").json()["job_tabs"]["easy"], 1)
        expect(p.locator("#easy-count")).to_have_text("1")
        p.click("#toast .toast-action")                                       # Undo
        expect(p.locator("#rows tr")).to_have_count(3)
        # The page's tick box selects every job shown; Clear unticks them
        p.check("#pick-page")
        expect(p.locator("#pick-count")).to_have_text("3 selected")
        p.click("#pick-clear")
        expect(p.locator("#pick-bar")).to_be_hidden()
        # One job through its menu, then back from Show: Removed
        p.click("[data-tab=site]")
        row = p.locator("#rows tr", has_text="AI Intern")
        row.locator("summary.dd-toggle").click()
        row.locator("[data-remove]").click()
        expect(p.locator("#toast")).to_contain_text("Removed 1 job")
        expect(p.locator("#rows tr", has_text="AI Intern")).to_have_count(0)
        p.select_option("#filter", "removed")
        expect(p.locator("#tab-note")).to_contain_text("Jobs you removed")
        p.locator("#rows tr", has_text="AI Intern").locator("[data-restore]").click()
        expect(p.locator("#toast")).to_contain_text("Restored")
        p.select_option("#filter", "")
        expect(p.locator("#rows tr", has_text="AI Intern")).to_have_count(1)
        # Applications already sent have no tick box and no Remove
        p.click("[data-tab=applied]")
        expect(p.locator("#rows .pick")).to_have_count(0)
        expect(p.locator("#rows [data-remove]")).to_have_count(0)

    def test_09c_new_shell_status_search_bell_activity(self):
        p = self.page
        go(p, "dashboard")
        # the live status in the top bar, with Start while idle
        expect(p.locator("#status-pill")).to_contain_text("Idle")
        expect(p.locator("#status-pill .live-start")).to_be_visible()
        # Ctrl+K: pages and actions; Enter opens; Esc closes
        p.keyboard.press("Control+k")
        expect(p.locator(".pal-overlay")).to_be_visible()
        p.keyboard.type("Tracker")
        p.keyboard.press("Enter")
        expect(p.locator("#page-title")).to_have_text("Tracker")
        p.click(".side-search")
        expect(p.locator(".pal-overlay")).to_be_visible()
        p.keyboard.press("Escape")
        expect(p.locator(".pal-overlay")).to_have_count(0)
        # the bell lists what needs you (a question is waiting from the seeded jobs) and opens its page
        p.click("#bell")
        expect(p.locator(".notes-pop")).to_be_visible()
        p.locator(".note-item[data-go=questions]").click()
        expect(p.locator("#page-title")).to_have_text("Questions")
        # the Activity log page and its tools
        go(p, "activity")
        expect(p.locator("#act-list")).to_be_visible()
        p.click("[data-f=problem]")
        expect(p.locator("[data-f=problem]")).to_have_class("on")
        p.check("#act-tech")
        p.click("[data-f=all]")

    def test_10_tracker_stage_persists(self):
        p = self.page
        go(p, "tracker")
        card = p.locator(".track-card", has_text="ML Engineer")
        expect(card).to_be_visible()
        card.locator("select[data-stage]").select_option("interview")
        expect(p.locator("#toast")).to_contain_text("Interview")
        p.reload()
        go(p, "tracker")
        expect(p.locator(".track-col[data-stage-col=interview] .track-card", has_text="ML Engineer")).to_be_visible()
        data = p.request.get(server.base + "/api/tracker").json()
        self.assertEqual(data["total"]["interviews"], 1)

    def test_11_questions_answer_is_saved(self):
        p = self.page
        go(p, "questions")
        expect(p.locator("body")).to_contain_text("night shifts")
        p.locator("[data-ans]").first.fill("Yes")
        p.locator("[data-save]").first.click()
        expect(p.locator("#toast")).to_be_visible()
        saved = p.request.get(server.base + "/api/questions").json()["saved"]
        self.assertTrue(any(a["answer"] == "Yes" for a in saved))

    # ---------- a second person ----------

    def test_12_member_cannot_see_admin_and_owner_manages_them(self):
        member_ctx = browser.new_context(viewport={"width": 1440, "height": 900})
        member = member_ctx.new_page()
        watch = PageWatch(member, server.base)
        try:
            sign_up(member, SECOND, "Member Person")
            member.wait_for_timeout(800)
            expect(member.locator(".nav-item[data-page=admin]")).to_be_hidden()
            self.assertEqual(member.request.get(server.base + "/api/admin/users").status, 403)
            self.assertEqual(member.request.get(server.base + "/api/jobs").json(), [])  # no access to the owner's jobs
            # The owner sees both accounts and disables the member
            p = self.page
            go(p, "admin")
            expect(p.locator("#admin-rows tr")).to_have_count(2)
            p.select_option("#admin-sort", "oldest")                               # sorting: the owner joined first
            expect(p.locator("#admin-rows tr").first).to_contain_text("Owner")
            p.select_option("#admin-sort", "newest")
            expect(p.locator("#admin-rows tr").first).to_contain_text(SECOND)
            row = p.locator("#admin-rows tr", has_text=SECOND)
            row.locator("summary").click()                                           # the row's ⋯ menu
            row.locator("[data-act=disable]").click()
            expect(p.locator("#toast")).to_contain_text("disabled")
            self.assertEqual(member.request.get(server.base + "/api/state").status, 401)  # signed out at once
            row = p.locator("#admin-rows tr", has_text=SECOND)
            row.locator("summary").click()
            row.locator("[data-act=enable]").click()
            expect(p.locator("#toast")).to_contain_text("enabled")
            self.assertEqual(watch.take(), [], "Console errors on the member's pages")
        finally:
            member_ctx.close()

    # ---------- signing out, in, and resetting the password ----------

    def test_13_sign_out_and_in(self):
        p = self.page
        p.click("#avatar")
        p.click("#signout")
        p.wait_for_url("**/login")
        p.fill("#si-email", OWNER)
        p.fill("#si-pass", "wrong-password1")
        p.click("#f-signin button[type=submit]")
        expect(p.locator("#alert")).to_contain_text("not correct")
        p.fill("#si-pass", PASSWORD)
        p.click("#f-signin button[type=submit]")
        p.wait_for_url("**/app**")

    def test_14_password_reset(self):
        ctx = browser.new_context()
        page = ctx.new_page()
        try:
            page.goto(server.base + "/forgot")
            page.fill("#fo-email", SECOND)
            page.click("#f-forgot button[type=submit]")
            expect(page.locator("#f-reset")).to_be_visible()
            page.fill("#re-code", server.code_for(SECOND, "reset"))
            page.fill("#re-pass", "newpass456")
            page.click("#f-reset button[type=submit]")
            page.wait_for_url("**/app**")
            ok = page.request.post(server.base + "/api/auth/login", data={"email": SECOND, "password": "newpass456"})
            self.assertEqual(ok.status, 200)
        finally:
            ctx.close()

    def test_15_every_read_endpoint_answers(self):
        p = self.page
        # Daily automatic runs, switched on in test 09, stay on through everything since then
        # (profile and settings saves, answers, signing out and in, server restarts read the same file)
        self.assertTrue(p.request.get(server.base + "/api/settings").json()["schedule"]["enabled"])
        # Start is refused until the account is ready: this one has no resume, and its made-up Gemini key was refused
        # by Google in test 08 when there was a network (then the key is named first: no job could be scored)
        r = p.request.post(server.base + "/api/run/start", data={"mode": "run"}, headers={"X-JobBot": "1"})
        self.assertEqual(r.status, 400)
        self.assertRegex(r.json()["detail"], "resume|Gemini API key stopped working")
        for path in ["/api/state", "/api/env", "/api/resumes", "/api/profile", "/api/profile/meta", "/api/settings",
                     "/api/jobs", "/api/jobs?kind=easy", "/api/jobs?kind=site", "/api/tracker", "/api/questions",
                     "/api/contacts", "/api/admin/users", "/api/system/autostart", "/api/auth/me"]:
            r = p.request.get(server.base + path)
            self.assertEqual(r.status, 200, f"{path} -> {r.status}: {r.text()[:200]}")
        self.assertNotIn("Traceback", server.log(), "The server logged an error")


if __name__ == "__main__":
    unittest.main()
