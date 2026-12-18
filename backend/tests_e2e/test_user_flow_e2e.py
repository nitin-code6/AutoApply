"""The whole site the way a new user goes through it, in a real browser against a real AutoApply server:
sign up, upload a resume, fill the profile, Search only, the three Jobs tabs, Find recruiter with its result, the HR
contacts page, every page's text (nothing outdated), no console errors, and every page on a phone with no sideways
scrolling. LinkedIn, the company website and the AI are stand-ins (tests_e2e/fakes.py): nothing reaches the internet.

Run:  ..\\.venv\\Scripts\\python.exe -m unittest tests_e2e.test_user_flow_e2e -v      (from backend/)
"""
import io
import os
import unittest
import zipfile

from playwright.sync_api import expect, sync_playwright

import tests_e2e.test_e2e as site
from tests_e2e.fakes import start_ai, start_linkedin
from tests_e2e.harness import ARTIFACTS, OWNER, PageWatch, Server, launch_browser

PAGES = ["dashboard", "jobs", "tracker", "contacts", "questions", "resumes", "profile", "setup", "settings", "community", "help",
         "admin"]
# Wording for features that no longer exist: none of it may appear anywhere on the site.
OUTDATED = ["LinkedIn logged you out", "Open login window", "li_at", "Browser window", "Wait for your answer",
            "as a banner while the bot runs", "Start applying", "this computer", "this PC "]


RESUME_TEXT = "\n".join([
    "Demo User", "demo.user@example.com | +91 98765 43210 | linkedin.com/in/demo-user", "Data Analyst",
    "Built a sales dashboard in Excel for the regional sales team", "Cleaned customer data with SQL every week for reports",
    "Improved report accuracy by 30% by automating data checks", "Presented monthly findings to the sales manager and team",
    "B.Tech Mechanical Engineering, Pune University, 2025", "Skills: SQL, Excel, Python, communication, data cleaning, reporting"])


def docx(text: str) -> bytes:
    """A small Word file with the given lines."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("[Content_Types].xml", '<?xml version="1.0"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" '
                   'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", '<?xml version="1.0"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
                   'Target="word/document.xml"/></Relationships>')
        body = "".join(f"<w:p><w:r><w:t>{line}</w:t></w:r></w:p>" for line in text.splitlines())
        z.writestr("word/document.xml", '<?xml version="1.0"?><w:document xmlns:w="http://schemas.openxmlformats.org/'
                   f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>')
    return buf.getvalue()


class UserFlow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ai, cls.linkedin = start_ai(), start_linkedin()
        env = {"LLM_PROVIDER": "ollama", "OLLAMA_URL": f"http://127.0.0.1:{cls.ai.server_port}",
               "JOBBOT_LINKEDIN_BASE": f"http://127.0.0.1:{cls.linkedin.server_port}"}
        saved = {k: os.environ.get(k) for k in env}
        os.environ.update(env)
        try:
            cls.server = Server()
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        site.server = cls.server
        cls.pw = sync_playwright().start()
        cls.browser = launch_browser(cls.pw)
        cls.page = cls.browser.new_page(viewport={"width": 1366, "height": 860})
        cls.watch = PageWatch(cls.page, cls.server.base)

    @classmethod
    def tearDownClass(cls):
        for close in (cls.browser.close, cls.pw.stop, cls.server.stop, cls.ai.shutdown, cls.linkedin.shutdown):
            try:
                close()
            except Exception:
                pass

    def api(self, path):
        return self.page.request.get(self.server.base + path).json()

    def field(self, label):
        return self.page.locator("label.field", has_text=label).locator("input, select").first

    def wait_until(self, check, seconds=120):
        for _ in range(seconds * 2):
            if check():
                return
            self.page.wait_for_timeout(500)
        self.fail("timed out")

    def test_new_user_from_sign_up_to_recruiter(self):
        page = self.page
        site.sign_up(page, OWNER, "Demo Owner")
        expect(page.locator("#checklist-card")).to_be_visible()
        expect(page.locator("#hourly-notice")).to_be_hidden()      # said once the account can search

        # Resumes: the AI reads the resume and suggests titles; switch it on; jobs from the last week by default.
        site.go(page, "resumes")
        page.set_input_files("#files", {"name": "Resume_Analyst.docx", "buffer": docx(RESUME_TEXT),
                                        "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"})
        expect(page.locator("#roles")).to_contain_text("Data Analyst resume", timeout=30000)
        expect(page.locator("#def-hours")).to_have_value("168")
        page.locator("label.toggle", has_text="Apply with this resume").click()
        page.locator("#save:visible").click()
        expect(page.locator("#toast")).to_contain_text("Saved")

        # Profile: notice period and pay are required; an empty box stays empty and a typed 0 stays 0.
        site.go(page, "profile")
        missing = page.locator("#profile-missing")
        for label in ("Notice period", "Current salary", "Expected salary"):
            expect(missing).to_contain_text(label)
        self.field("Notice period").fill("30")
        self.field("Expected CTC from").fill("6")
        self.field("Current salary").fill("0")
        self.field("Earliest start date").fill("2026-12-01")
        self.field("Willing to relocate").select_option("Yes")
        self.field("Authorized to work in India").select_option("Yes")
        page.locator("#save:visible").click()
        expect(page.locator("#toast")).to_contain_text("Profile saved. Add your profile photo too.")
        self.assertEqual(self.api("/api/profile/meta")["missing"], ["Profile photo"])
        # The profile photo (required; forms that ask for one get it)
        photo = b"\xff\xd8\xff\xe0" + b"0" * 1000
        page.set_input_files("#photo-card input[type=file]", {"name": "me.jpg", "mimeType": "image/jpeg", "buffer": photo})
        expect(page.locator("#toast")).to_contain_text("Photo saved")
        expect(page.locator("#photo-card")).to_contain_text("Replace photo")
        self.assertEqual(self.api("/api/profile/meta")["missing"], [])
        wp = self.api("/api/profile")["work_preferences"]
        self.assertEqual((wp["notice_period_days"], wp["current_pay_per_month"]), (30, 0))

        # Search only, against the stand-in LinkedIn.
        site.go(page, "dashboard")
        page.click("#btn-discover")
        self.wait_until(lambda: "AutoApply run finished" in " ".join(self.api("/api/state")["log"]))
        log = " ".join(self.api("/api/state")["log"])
        self.assertIn("with Easy Apply", log)
        self.assertIn("asks for 2+ years", log)  # "Business Analyst (2-4 Years)": years in the title count

        # Resume check: compared with the jobs just found; a skill already in the resume is left out; the score shows
        # on the card afterwards.
        site.go(page, "resumes")
        page.locator("[data-act=review]").click()
        page.click("#rv-start")
        expect(page.locator(".rv-hero")).to_be_visible(timeout=60000)
        panel = page.locator(".rv-body")
        expect(panel).to_contain_text("compared with 3 matching jobs")
        expect(panel.locator(".rv-skill")).to_have_count(1)        # Power BI; Excel is in the resume, Tableau in no job
        expect(panel.locator(".rv-skill")).to_contain_text("Power BI")
        expect(panel.locator(".rv-before")).to_contain_text("Built a sales dashboard")
        page.screenshot(path=str(ARTIFACTS / "flow_resume_check.png"))
        page.click("#rv-close")
        score = self.api("/api/resumes/Resume_Analyst.docx/review")["review"]["score"]
        expect(page.locator("[data-act=review] b")).to_have_text(str(score))

        # Jobs: Easy Apply in the order the extension applies (best score first), Apply yourself, Applied.
        site.go(page, "jobs")
        page.click("[data-tab=easy]")
        expect(page.locator("#rows tr")).to_have_count(2)
        expect(page.locator("#rows tr").first).to_contain_text("Business Analyst")      # 93
        expect(page.locator("#rows tr").nth(1)).to_contain_text("Data Analyst")         # 88
        expect(page.locator("#rows")).not_to_contain_text("2-4 Years")
        page.click("[data-tab=applied]")
        expect(page.locator("#rows")).to_contain_text("Nothing applied yet")
        page.click("[data-tab=site]")
        expect(page.locator("#rows tr")).to_have_count(1)
        expect(page.locator("#rows")).to_contain_text("Reporting Analyst")

        # Find recruiter: the company website is found, info@ is skipped, careers@ is chosen; the result shows and
        # the button comes back.
        find = page.locator('[data-find="4003"]')
        find.click()
        expect(find).to_have_text("Searching…")
        expect(page.locator("#toast")).to_contain_text("careers@acme.example", timeout=120000)
        expect(page.locator("#toast")).to_contain_text("Gmail cannot send yet")
        expect(page.locator('[data-find="4003"]')).to_have_text("Find recruiter", timeout=10000)
        site.go(page, "contacts")
        hr = page.locator("#page")
        expect(hr).to_contain_text("careers@acme.example")
        expect(hr).not_to_contain_text("info@acme.example")
        row = page.locator(".ct-company", has_text="careers@acme.example").first   # one row per company
        expect(row).to_contain_text("Acme")                   # the company, and where the job stands
        expect(row).to_contain_text("to apply yourself")
        page.screenshot(path=str(ARTIFACTS / "flow_contacts.png"))

        # Every page: current wording only, and no console errors.
        for pid in PAGES:
            site.go(page, pid)
            page.evaluate("document.querySelectorAll('details').forEach((d) => { d.open = true; })")
            text = page.locator("#page").inner_text()
            for phrase in OUTDATED:
                self.assertNotIn(phrase, text, f"outdated text on {pid}")
        self.assertEqual(self.watch.take(), [], "browser console errors")

        # Phones: no page scrolls sideways.
        page.set_viewport_size({"width": 375, "height": 812})
        for pid in PAGES:
            site.go(page, pid)
            wide = page.evaluate("document.documentElement.scrollWidth - window.innerWidth")
            self.assertLessEqual(wide, 1, f"{pid} scrolls sideways on a phone")
            page.screenshot(path=str(ARTIFACTS / f"flow-mobile-{pid}.png"))

        # Home says the hourly check is on; Turn off switches it off in Settings and puts the message away for good.
        page.set_viewport_size({"width": 1366, "height": 860})
        site.go(page, "dashboard")
        notice = page.locator("#hourly-notice")
        expect(notice).to_be_visible()
        page.screenshot(path=str(ARTIFACTS / "flow_hourly_offer.png"))
        box, btn = notice.bounding_box(), page.locator("#hourly-ok").bounding_box()
        self.assertLessEqual(btn["x"] + btn["width"], box["x"] + box["width"], "the button sticks out of the box")
        self.assertAlmostEqual(btn["y"], page.locator("#hourly-off").bounding_box()["y"], delta=2)    # side by side
        self.assertIs(self.api("/api/settings")["hourly_check"], True)      # on by default
        expect(page.locator("#run-when")).to_contain_text("every hour")
        page.click("#hourly-off")
        expect(page.locator("#toast")).to_contain_text("Hourly checks are off")
        expect(notice).to_be_hidden()
        self.assertIs(self.api("/api/settings")["hourly_check"], False)
        site.go(page, "settings")
        expect(page.locator("#s-hourly")).not_to_be_checked()
        page.reload()
        site.go(page, "dashboard")
        page.wait_for_timeout(1500)
        expect(notice).to_be_hidden()
        page.goto(self.server.base + "/docs")
        page.locator("h3", has_text="soon after they are posted").evaluate("(h) => h.scrollIntoView()")
        page.wait_for_timeout(800)
        page.screenshot(path=str(ARTIFACTS / "docs_hourly.png"))


if __name__ == "__main__":
    unittest.main()
