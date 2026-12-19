"""End-to-end test of the Chrome extension: a real AutoApply server, a real Chrome with the extension loaded, a
stand-in LinkedIn Easy Apply form (served in place of www.linkedin.com), and a stand-in AI that answers like the
real one (JSON actions for the numbered page elements). Nothing reaches LinkedIn or an AI service.

Run:  ..\\.venv\\Scripts\\python.exe -m unittest tests_e2e.test_extension_e2e -v      (from backend/)
"""
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from tests_e2e.fakes import start_ai
from tests_e2e.harness import ARTIFACTS, OWNER, PASSWORD, Server, launch_browser

EXTENSION = Path(__file__).resolve().parents[2] / "extension"
JOB_ID = "4242"
RESUME = b"PK\x03\x04 a pretend resume file"

PROFILE = """<!doctype html><html><body><main><h1>Priya Sharma</h1><p>Senior Technical Recruiter at Acme</p>
<div role="dialog"><h2>Contact info</h2><p>Email</p><p>priya.sharma@acme.example</p></div></main></body></html>"""
COMPANY = """<!doctype html><html><body><main><h1>Acme</h1><dl><dt>Website</dt>
<dd><a href="https://acme.example/">https://acme.example</a></dd></dl></main></body></html>"""

# A LinkedIn job page with an Easy Apply form of three pages, which checks its own fields like LinkedIn does.
LINKEDIN = """<!doctype html><html><head><title>Data Scientist | Acme | LinkedIn</title></head><body>
<img src="PHOTO_URL" alt="">
<nav id="global-nav"><a href="/mynetwork/">My Network</a></nav>
<h1>Data Scientist</h1><p><a href="https://www.linkedin.com/company/acme/">Acme</a> · Bengaluru</p>
<section><h2>Meet the hiring team</h2>
  <a href="https://www.linkedin.com/in/priya-sharma/">Priya Sharma
Senior Technical Recruiter at Acme Corporation</a></section>
<button aria-label="Easy Apply to Data Scientist at Acme" id="easy">Easy Apply</button>
<div role="dialog" aria-modal="true" id="dlg" hidden>
  <section data-page="1"><h2>Contact info</h2>
    <label for="phone">Mobile phone number</label><input id="phone" type="tel" required>
    <label for="mail">Email address</label><select id="mail"><option>Select an option</option><option>me@example.com</option></select>
    <p class="error" role="alert" hidden id="e1">Enter a valid phone number</p>
    <button id="n1">Next</button></section>
  <section data-page="2" hidden><h2>Resume</h2>
    <label>Upload resume<input id="file" type="file" accept=".pdf,.docx" style="opacity:0;width:1px;height:1px"></label>
    <p id="chosen"></p><button id="n2">Review</button></section>
  <section data-page="3" hidden><h2>Additional questions</h2>
    <fieldset><legend>Are you legally authorized to work in India?</legend>
      <label><input type="radio" name="auth" value="Yes"> Yes</label><label><input type="radio" name="auth" value="No"> No</label></fieldset>
    <button id="n3">Submit application</button></section>
  <section data-page="4" hidden><h2>Your application was sent to Acme</h2><button id="done">Done</button></section>
</div>
<script>
  const show = (n) => document.querySelectorAll('#dlg section').forEach((s) => { s.hidden = s.dataset.page !== String(n); });
  document.getElementById('easy').onclick = () => {
    window.open('https://www.linkedin.com/company/acme/', '_blank');  // like LinkedIn opening a tab of its own
    document.getElementById('dlg').hidden = false; show(1);
  };
  document.getElementById('n1').onclick = () => {
    const ok = /^\\d{10}$/.test(document.getElementById('phone').value) && document.getElementById('mail').selectedIndex > 0;
    document.getElementById('e1').hidden = ok; if (ok) show(2);
  };
  document.getElementById('file').onchange = (e) => { document.getElementById('chosen').textContent = e.target.files[0].name; };
  document.getElementById('n2').onclick = () => { if (document.getElementById('file').files.length) show(3); };
  document.getElementById('n3').onclick = async () => {
    const f = document.getElementById('file').files[0];
    window.__submitted = { phone: document.getElementById('phone').value, email: document.getElementById('mail').value,
      file: f.name, size: f.size, authorized: (document.querySelector('input[name=auth]:checked') || {}).value };
    await fetch('/__submitted', { method: 'POST', body: JSON.stringify(window.__submitted) });
    show(4);
  };
</script></body></html>"""


class ExtensionEndToEnd(unittest.TestCase):
    def setUp(self):
        self.ai = start_ai()
        saved = {k: os.environ.get(k) for k in ("LLM_PROVIDER", "OLLAMA_URL")}
        os.environ.update({"LLM_PROVIDER": "ollama", "OLLAMA_URL": f"http://127.0.0.1:{self.ai.server_port}"})
        try:
            self.server = Server()
        finally:
            for k, v in saved.items():
                os.environ.pop(k, None) if v is None else os.environ.__setitem__(k, v)
        self.pw = sync_playwright().start()
        # Chrome no longer loads extensions from the command line; it does through the DevTools protocol.
        try:
            self.ctx = self.pw.chromium.launch_persistent_context(tempfile.mkdtemp(), channel="chrome", headless=True,
                                                                  # the real LinkedIn is never reached: a page load
                                                                  # that starts before the stand-in is attached fails
                                                                  # and is loaded again, instead of hitting linkedin.com
                                                                  args=["--enable-unsafe-extension-debugging",
                                                                        "--host-resolver-rules=MAP *.linkedin.com ~NOTFOUND"],
                                                                  ignore_default_args=["--disable-extensions"])
            cdp = self.ctx.browser.new_browser_cdp_session()
            self.ext_id = cdp.send("Extensions.loadUnpacked", {"path": str(EXTENSION)})["id"]
        except Exception as e:
            self.tearDown()
            self.skipTest(f"Chrome with extensions is not available: {e}")
        self.submitted = []
        # Pictures come from a server of their own, as LinkedIn's do; it counts what the extension's tab fetches.
        test = self

        class Photos(BaseHTTPRequestHandler):
            def do_GET(self):
                test.photos += 1
                self.send_response(404)
                self.end_headers()

            def log_message(self, *a):
                pass
        self.photos = self.job_loads = 0
        self.photo_server = ThreadingHTTPServer(("127.0.0.1", 0), Photos)
        threading.Thread(target=self.photo_server.serve_forever, daemon=True).start()
        photo_url = f"http://127.0.0.1:{self.photo_server.server_port}/photo.png"

        def linkedin(route):
            if route.request.url.endswith("/__submitted"):  # what the form sent, as LinkedIn would receive it
                self.submitted.append(json.loads(route.request.post_data))
                return route.fulfill(status=204)
            url = route.request.url
            if f"/jobs/view/{JOB_ID}" in url:
                self.job_loads += 1
                if self.job_loads == 1:  # the first time LinkedIn's button does nothing: the extension loads the page again
                    return route.fulfill(status=200, content_type="text/html", body=LINKEDIN.replace("PHOTO_URL", photo_url)
                                         .replace("document.getElementById('dlg').hidden = false; show(1);", ""))
            body = PROFILE if "/in/priya-sharma" in url else COMPANY if "/company/acme" in url else LINKEDIN.replace("PHOTO_URL", photo_url)
            route.fulfill(status=200, content_type="text/html", body=body)
        self.ctx.route("https://www.linkedin.com/**", linkedin)

    def tearDown(self):
        for close in (lambda: self.ctx.close(), lambda: self.pw.stop(), lambda: self.server.stop(), lambda: self.photo_server.shutdown(),
                      lambda: self.ai.shutdown()):
            try:
                close()
            except Exception:
                pass

    def test_extension_applies_to_a_queued_job(self):
        from tests_e2e.test_e2e import sign_up
        import tests_e2e.test_e2e as site
        site.server = self.server
        page = self.ctx.new_page()
        sign_up(page, OWNER)
        key = page.request.post(self.server.base + "/api/ext/connect", headers={"X-JobBot": "1"}).json()["key"]

        ws = self.server.workspace(None)
        (ws / "resumes").mkdir(parents=True, exist_ok=True)
        (ws / "resumes" / "Resume.docx").write_bytes(RESUME)
        from jobbot.core import config, db
        with config.using_workspace(ws):
            settings = config.load_settings()
            settings["delay_between_applications_seconds"] = [1, 2]
            settings["outreach"] = {**settings.get("outreach", {}), "enabled": True, "company_website": False,
                                    "hunter": False, "post_search": True}  # no outside websites in a test
            config.save_json("settings.json", settings)
            roles = json.loads((config.CONFIG_DIR / "roles.json").read_text(encoding="utf-8"))
            roles["roles"] = [{"name": "ds", "enabled": True, "resume": "Resume.docx", "titles": ["Data Scientist"]}]
            config.save_json("roles.json", roles)                   # the resume is switched on, as on a real account
            conn = db.connect()
            db.insert(conn, job_id=JOB_ID, url=f"https://www.linkedin.com/jobs/view/{JOB_ID}/", title="Data Scientist",
                      company="Acme", location="Bengaluru", resume="Resume.docx", apply_type="easy", status="scored",
                      score=92, description="Python, SQL and machine learning.")
            conn.close()

        toolbar = self.ctx.new_page()  # the toolbar popup opens a full tab to connect in
        with self.ctx.expect_page() as opened:
            try:
                toolbar.goto(f"chrome-extension://{self.ext_id}/popup.html")
            except Exception as e:  # the popup opens its full tab and closes itself, sometimes before the load ends
                if "closed" not in str(e):
                    raise
        popup = opened.value
        popup.wait_for_load_state()
        self.assertIn("popup.html?tab=1", popup.url)
        popup.fill("#code", f"{self.server.base}#{key}")   # the code Setup shows
        popup.reload()                                       # the popup closing keeps what was pasted
        expect(popup.locator("#code")).to_have_value(f"{self.server.base}#{key}")
        popup.click("#btn-connect")
        expect(popup.locator("#who")).to_have_text(OWNER, timeout=10000)
        expect(popup.locator("#queued")).to_have_text("1")
        popup.check("#show")
        expect(popup.locator("#btn-stop")).to_be_disabled()  # the popup only shows status; Start is on the site
        # "Let the bot apply next" on the Jobs page starts the extension (it hears it at its next check-in,
        # and opening the popup checks in at once).
        r = page.request.post(f"{self.server.base}/api/jobs/{JOB_ID}/apply-next", headers={"X-JobBot": "1"})
        self.assertTrue(r.json()["extension"])
        popup.reload()

        for _ in range(240):  # wait for the extension to open the job and submit the form
            if self.submitted:
                break
            popup.wait_for_timeout(500)
        if not self.submitted:  # what the extension itself did, to see where it stopped
            ext_log = popup.evaluate("new Promise((r) => chrome.runtime.sendMessage({cmd: 'state'}, (s) => r((s || {}).log)))")
        self.assertTrue(self.submitted, "nothing was submitted: " + popup.locator("#status").text_content()
                        + f" | extension log: {ext_log if not self.submitted else ''} | server log: " + self.server.log()[-2500:])
        self.assertGreaterEqual(self.job_loads, 2)
        self.assertEqual(self.photos, 0, "the extension's LinkedIn tab loaded pictures")  # kept light on the laptop
        self.assertEqual(self.submitted[0], {"phone": "9876543210", "email": "me@example.com", "file": "Resume.docx",
                                             "size": len(RESUME), "authorized": "Yes"})

        for _ in range(40):  # the server records the result after the confirmation is seen
            jobs = page.request.get(self.server.base + "/api/jobs?status=applied").json()
            if jobs:
                break
            page.wait_for_timeout(500)
        self.assertEqual([(j["job_id"], j["applied_by"]) for j in jobs], [(JOB_ID, "bot")])
        # After applying, the extension read the hiring team in this Chrome and AutoApply found the recruiter.
        found = []
        for _ in range(60):
            with config.using_workspace(ws):
                conn = db.connect()
                found = [(r["kind"], r["value"], r["source"]) for r in
                         conn.execute("SELECT kind, value, source FROM contacts WHERE job_id=?", (JOB_ID,))]
                conn.close()
            if any(k == "email" for k, _, _ in found):
                break
            popup.wait_for_timeout(500)
        self.assertIn(("email", "priya.sharma@acme.example", "poster's contact info"), found, self.server.log()[-3000:])
        self.assertIn(("linkedin", "https://www.linkedin.com/in/priya-sharma", "job poster"), found)
        self.assertIn("from your Chrome: 1 person(s) in the hiring team", self.server.log())
        expect(popup.locator("#status")).to_contain_text("No Easy Apply jobs are waiting", timeout=15000)
        expect(popup.locator("#recent")).to_contain_text("Data Scientist · Acme")       # applied today, in the popup
        page.goto(self.server.base + "/app#jobs")                                       # and in the app, under Applied
        page.click("[data-tab=applied]")
        expect(page.locator("#rows")).to_contain_text("Data Scientist", timeout=10000)
        expect(page.locator("#rows")).to_contain_text("Applied by the bot")
        expect(page.locator("#side-ext")).to_contain_text("Chrome extension", timeout=10000)
        page.screenshot(path=str(ARTIFACTS / "extension_dashboard.png"))

        # The HR contacts page shows the recruiter found for this company.
        hr = page.request.get(self.server.base + "/api/contacts").json()
        acme = next(j for j in hr["jobs"] if j["job_id"] == JOB_ID)
        self.assertEqual(acme["company"], "Acme")
        self.assertIn("priya.sharma@acme.example", [c["value"] for c in acme["contacts"]])

        # Find recruiter on the Jobs page (Applied): progress on the button, then a clear result, then the button is back.
        for _ in range(60):  # the automatic look-up after applying must finish first
            if not page.request.get(self.server.base + "/api/state").json().get("task"):
                break
            page.wait_for_timeout(500)
        page.goto(self.server.base + "/app#jobs")
        page.click("[data-tab=applied]")
        find = page.locator(f'#rows [data-find="{JOB_ID}"]')
        expect(find).to_be_visible(timeout=10000)
        find.click()
        expect(find).to_have_text("Searching…")
        expect(page.locator("#toast")).to_contain_text("priya.sharma@acme.example", timeout=90000)  # found; Gmail
        expect(page.locator("#toast")).to_contain_text("Gmail cannot send yet")                     # is not set up here
        expect(page.locator(f'#rows [data-find="{JOB_ID}"]')).to_have_text("Find recruiter", timeout=10000)
        page.screenshot(path=str(ARTIFACTS / "extension_find_recruiter.png"))
        expect(popup.locator("#applied")).to_have_text("1/10")      # the numbers follow what happened
        expect(popup.locator("#queued")).to_have_text("0")
        popup.screenshot(path=str(ARTIFACTS / "extension_popup.png"))
        self.assertIn("[Chrome] Data Scientist @ Acme", self.server.log())
        self.assertNotIn(PASSWORD, self.server.log())

        # One window, one tab: when the queue is done the extension's LinkedIn tab is closed; and after Chrome stops
        # the idle background worker (it does after ~30 s), the next job still reuses a single tab.
        linkedin_tabs = lambda: [t for t in self.ctx.pages if "linkedin.com" in (t.url or "")]  # noqa: E731
        for _ in range(20):
            if not linkedin_tabs():
                break
            page.wait_for_timeout(500)
        self.assertEqual(linkedin_tabs(), [], "the LinkedIn tab stayed open after the queue finished")
        cdp = self.ctx.new_cdp_session(popup)
        cdp.send("ServiceWorker.enable")
        cdp.send("ServiceWorker.stopAllWorkers")                     # what Chrome does to an idle extension
        with config.using_workspace(ws):
            conn = db.connect()
            db.insert(conn, job_id="9002", url="https://www.linkedin.com/jobs/view/9002/", title="Data Analyst",
                      company="Acme", location="Pune", resume="Resume.docx", apply_type="easy", status="scored",
                      score=90, description="SQL and Excel.")
            conn.close()
        page.request.post(f"{self.server.base}/api/jobs/9002/apply-next", headers={"X-JobBot": "1"})
        popup.reload()                                                # wakes the worker; it checks in and starts
        most = 0
        for _ in range(120):
            most = max(most, len(linkedin_tabs()))
            if len(self.submitted) >= 2:
                break
            popup.wait_for_timeout(500)
        self.assertEqual(len(self.submitted), 2, f"the second job was not applied to. Server log:\n{self.server.log()[-2500:]}")
        self.assertLessEqual(most, 1, f"{most} LinkedIn tabs were open at once")


class JobPageStateTest(unittest.TestCase):
    """Seen on the server: jobs whose page loaded but showed no Apply button were given up. In LinkedIn's two-pane view
    the list of other jobs filled the 8,000 characters that were read, so "No longer accepting applications" further
    down was never seen. The job's own panel is read now, and another job's "Applied" in the list does not count."""

    LIST = "".join(f"<li>Engineer {i} at Company {i} Pune, Maharashtra, India Promoted Easy Apply {i} days ago</li>"
                   for i in range(120)) + "<li>Analyst at Acme Applied 2 days ago</li>"

    def state(self, panel):
        html = (f"<html><head><title>Civil Engineer | Tanuja | LinkedIn</title></head><body>"
                f"<nav id='global-nav'><a href='/mynetwork/'>My Network</a></nav><main><ul>{self.LIST}</ul>"
                f"<div class='jobs-search__job-details--container'>{panel}</div></main></body></html>")
        with sync_playwright() as pw:
            browser = launch_browser(pw)
            page = browser.new_page()
            page.set_content(html)
            page.add_script_tag(content=(EXTENSION / "page.js").read_text(encoding="utf-8"))
            result = page.evaluate("JOBBOT_PAGE_STATE()")
            browser.close()
        return result

    def test_closed_job_below_a_long_list(self):
        about = "About the job " + "We build roads and bridges across India. " * 20
        s = self.state(f"<h1>Civil Engineer</h1><p>Tanuja Infratech</p><p>No longer accepting applications</p><p>{about}</p>")
        self.assertTrue(s["closed"])
        self.assertFalse(s["applied"])                  # "Applied 2 days ago" belongs to another job in the list

    def test_linkedins_newer_closed_wording(self):
        """Seen in December 2026: closed jobs say "Not currently accepting applications", and were given up."""
        s = self.state("<h1>Junior Developer</h1><p>Zoneix</p><p>Gurugram, Haryana, India · 13 minutes ago · 31 applicants</p>"
                       "<p>Hybrid Full-time</p><p>Not currently accepting applications</p>" + "<p>About the job ...</p>" * 20)
        self.assertTrue(s["closed"])

    def test_says_what_the_panel_shows(self):
        about = "About the job " + "Site work and drawings. " * 20
        s = self.state(f"<h1>Civil Engineer</h1><p>Tanuja Infratech</p><button>Save</button><p>{about}</p>")
        self.assertFalse(s["easy"] or s["closed"] or s["applied"])
        self.assertTrue(s["seen"].startswith("Civil Engineer Tanuja Infratech Save About the job"))


if __name__ == "__main__":
    unittest.main()
