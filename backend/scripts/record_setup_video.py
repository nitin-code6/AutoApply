"""Records the setup guide video (frontend/media/setup-guide.mp4) on the current site, start to finish, in a real browser.

A throwaway AutoApply runs on this PC with stand-ins for LinkedIn, company websites and the AI (tests_e2e/fakes.py), so
every step really works and nothing reaches the internet. The account and everything in it are made up (Riya Sharma).
A pointer and a caption are drawn on the page so the video reads without sound.

Run (from backend/):   ..\\.venv\\Scripts\\python.exe scripts\\record_setup_video.py
Needs: Playwright with Chrome or Chromium, and imageio-ffmpeg (both in requirements-dev).
"""
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import zlib
from datetime import datetime, timedelta
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))

import imageio_ffmpeg  # noqa: E402
from playwright.sync_api import expect, sync_playwright  # noqa: E402

import tests_e2e.harness as harness  # noqa: E402

DEMO_EMAIL, DEMO_NAME, DEMO_PASS = "riya.sharma@example.com", "Riya Sharma", "Riya2026demo"
harness.OWNER = DEMO_EMAIL  # the demo person runs their own AutoApply (so the Admin page shows too)
from tests_e2e.fakes import start_ai, start_linkedin  # noqa: E402
from tests_e2e.test_user_flow_e2e import docx  # noqa: E402

OUT = BACKEND.parent / "frontend" / "media"
W, H = 1280, 720  # the page and the recording; scaled to 1920x1080 when encoded

RESUME = "\n".join([
    "Riya Sharma", "riya.sharma@example.com | +91 98765 43210 | linkedin.com/in/riya-sharma-demo", "Data Analyst",
    "Built a sales dashboard in Excel for the regional sales team", "Cleaned customer data with SQL every week for reports",
    "Improved report accuracy by 30% by automating data checks", "Presented monthly findings to the sales manager and team",
    "B.Tech Mechanical Engineering, Pune University, 2025", "Skills: SQL, Excel, Python, communication, data cleaning, reporting"])

# The pointer and the caption, drawn on every page (they come back after each page load).
OVERLAY = r"""
(() => {
  if (window.__rec) return; window.__rec = true;
  const css = `#rec-cur{position:fixed;left:0;top:0;width:22px;height:22px;z-index:2147483647;pointer-events:none;transition:transform .05s linear;
      filter:drop-shadow(0 1px 2px rgba(0,0,0,.35))}
    #rec-ring{position:fixed;width:34px;height:34px;margin:-17px 0 0 -17px;border-radius:50%;border:2px solid #3b5bdb;z-index:2147483646;
      pointer-events:none;opacity:0;transform:scale(.4);transition:opacity .35s, transform .35s}
    #rec-ring.on{opacity:.9;transform:scale(1)}
    #rec-cap{position:fixed;left:50%;bottom:22px;transform:translateX(-50%);max-width:820px;width:calc(100% - 64px);z-index:2147483645;
      pointer-events:none;background:rgba(17,19,24,.94);color:#f3f4f7;border-radius:12px;padding:12px 18px 13px;
      font:500 15.5px/1.5 Inter,"Segoe UI",system-ui,sans-serif;box-shadow:0 16px 40px -12px rgba(0,0,0,.5);transition:opacity .25s}
    #rec-cap b{display:block;font-size:11.5px;letter-spacing:.09em;text-transform:uppercase;color:#9fb3ff;margin-bottom:3px;font-weight:600}
    #rec-cap[hidden]{display:block;opacity:0}`;
  const add = () => {
    const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
    const cur = document.createElement('div'); cur.id = 'rec-cur';
    cur.innerHTML = '<svg viewBox="0 0 24 24" width="22" height="22"><path d="M4 2.5 19 12l-6.6 1.4L16.6 21l-3 1.4-4.1-7.7L4 19z" fill="#fff" stroke="#111" stroke-width="1.3" stroke-linejoin="round"/></svg>';
    const ring = document.createElement('div'); ring.id = 'rec-ring';
    const cap = document.createElement('div'); cap.id = 'rec-cap'; cap.hidden = true;
    document.body.append(cur, ring, cap);
    const pos = JSON.parse(sessionStorage.getItem('rec-pos') || '[640,360]');
    cur.style.transform = `translate(${pos[0] - 4}px, ${pos[1] - 2}px)`;
    addEventListener('mousemove', (e) => { cur.style.transform = `translate(${e.clientX - 4}px, ${e.clientY - 2}px)`;
      sessionStorage.setItem('rec-pos', JSON.stringify([e.clientX, e.clientY])); }, true);
    addEventListener('mousedown', (e) => { ring.style.left = e.clientX + 'px'; ring.style.top = e.clientY + 'px'; ring.classList.add('on');
      setTimeout(() => ring.classList.remove('on'), 380); }, true);
    window.__cap = (kicker, text) => {
      if (!text) { cap.hidden = true; sessionStorage.removeItem('rec-cap'); return; }
      cap.innerHTML = (kicker ? `<b>${kicker}</b>` : '') + text; cap.hidden = false;
      sessionStorage.setItem('rec-cap', JSON.stringify([kicker, text]));
    };
    const saved = sessionStorage.getItem('rec-cap');
    if (saved) { const [k, t] = JSON.parse(saved); window.__cap(k, t); }
  };
  if (document.body) add(); else document.addEventListener('DOMContentLoaded', add);
})();
"""

CARD = """<!doctype html><html><head><meta charset="utf-8"><style>
html,body{margin:0;height:100%;background:#0f1115;color:#f3f4f7;font-family:Inter,"Segoe UI",system-ui,sans-serif}
.w{height:100%;display:flex;flex-direction:column;align-items:center;justify-content:center;text-align:center;gap:14px}
.m{width:56px;height:56px;border-radius:14px;background:#3b5bdb;display:grid;place-items:center}
h1{margin:6px 0 0;font-size:40px;letter-spacing:-.02em} p{margin:0;color:#b4bac6;font-size:17px;max-width:620px;line-height:1.55}
ol{margin:10px 0 0;padding:0;list-style:none;color:#d6d9e0;font-size:16px;text-align:left;display:flex;flex-direction:column;gap:9px}
ol li span{display:inline-grid;place-items:center;width:24px;height:24px;border-radius:50%;background:#262a33;color:#9fb3ff;font-size:12.5px;
font-weight:700;margin-right:10px}
</style></head><body><div class="w"><div class="m"><svg viewBox="0 0 24 24" width="30" height="30" fill="none" stroke="#fff" stroke-width="2.2"
stroke-linecap="round" stroke-linejoin="round"><path d="M3.5 11.2 20 4l-7.2 16.5-2.3-7z"/><path d="M10.5 13.5 20 4"/></svg></div>{BODY}</div></body></html>"""


def png_avatar(size=240) -> bytes:
    """A plain head-and-shoulders placeholder picture (no real person)."""
    rows = []
    for y in range(size):
        row = bytearray([0])
        for x in range(size):
            dx, dy = x - size / 2, y - size * 0.38
            head = dx * dx + dy * dy < (size * 0.17) ** 2
            body = y > size * 0.62 and (x - size / 2) ** 2 + (y - size * 1.05) ** 2 < (size * 0.42) ** 2
            row += bytes((96, 110, 140) if head or body else (226, 230, 238))
        rows.append(bytes(row))
    raw = zlib.compress(b"".join(rows), 9)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xffffffff)
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 2, 0, 0, 0)) + chunk(b"IDAT", raw)
            + chunk(b"IEND", b""))


def seed(workspace: Path):
    """A few weeks of applications (for the Tracker, Home and its chart) and a question waiting for an answer."""
    from jobbot.core import config, db
    (workspace / "data").mkdir(parents=True, exist_ok=True)
    with config.using_workspace(workspace):
        conn = db.connect()
        now = datetime.now()
        done = [("Data Analyst", "Infosys", "replied"), ("Business Analyst", "Wipro", "interview"), ("Reporting Analyst", "HCLTech", None),
                ("Junior Data Analyst", "Zomato", None), ("MIS Executive", "Bajaj Finserv", "rejected"), ("Data Analyst Trainee", "Accenture", None),
                ("Analyst, Sales Operations", "Flipkart", None), ("Business Intelligence Analyst", "Swiggy", "replied"),
                ("Operations Analyst", "Deloitte", None), ("Associate Analyst", "Genpact", None), ("Data Analyst", "Myntra", None),
                ("Graduate Analyst", "KPMG", None)]
        for i, (title, company, stage) in enumerate(done):
            jid = f"demo{i}"
            when = (now - timedelta(days=1 + (i * 13) % 24, hours=i)).isoformat(timespec="seconds")
            db.insert(conn, job_id=jid, title=title, company=company, location="Pune, Maharashtra, India", url=f"https://www.linkedin.com/jobs/view/{jid}",
                      apply_type="easy", status="applied", applied_by="bot", applied_at=when, score=78 + i % 15,
                      resume="Resume_Riya_Sharma.docx", reason="SQL, Excel and reporting match; open to freshers.", created_at=when)
            if stage:
                db.set_stage(conn, jid, stage)
        conn.execute("INSERT INTO questions (question, question_norm, options, job_id, company, status, created_at) VALUES "
                     "('How many years of experience do you have with Power BI?', 'years experience power bi', '[\"0\",\"1\",\"2\",\"3+\"]', 'demo3', "
                     "'Zomato', 'open', ?)", (now.isoformat(timespec="seconds"),))
        conn.commit()
        conn.close()


class Director:
    """Moves the pointer like a person, types at a readable speed, and shows the captions."""

    def __init__(self, page):
        self.p = page

    def cap(self, kicker, text, secs=0.0):
        self.p.evaluate("([k, t]) => window.__cap && window.__cap(k, t)", [kicker, text])
        self.wait(secs)

    def wait(self, secs):
        if secs:
            self.p.wait_for_timeout(int(secs * 1000))

    def move(self, target, steps=28):
        loc = self.p.locator(target) if isinstance(target, str) else target
        loc.first.scroll_into_view_if_needed()
        box = loc.first.bounding_box()
        self.p.mouse.move(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, steps=steps)
        self.wait(0.25)
        return loc.first

    def click(self, target, after=0.8):
        el = self.move(target)
        el.click()
        self.wait(after)

    def type(self, target, text, after=0.5):
        self.click(target, 0.2)
        self.p.keyboard.type(text, delay=55)
        self.wait(after)

    def scroll(self, dy, steps=8, pause=0.08):
        for _ in range(steps):
            self.p.mouse.wheel(0, dy / steps)
            self.wait(pause)

    def nav(self, page_id, after=1.2):
        self.click(f".nav-item[data-page={page_id}]", after)


def record():
    ai, li = start_ai(), start_linkedin()
    os.environ.update({"LLM_PROVIDER": "ollama", "OLLAMA_URL": f"http://127.0.0.1:{ai.server_port}",
                       "JOBBOT_LINKEDIN_BASE": f"http://127.0.0.1:{li.server_port}"})
    server = harness.Server()
    tmp = Path(tempfile.mkdtemp(prefix="jobbot-video-"))
    try:
        with sync_playwright() as pw:
            browser = harness.launch_browser(pw)
            ctx = browser.new_context(viewport={"width": W, "height": H}, record_video_dir=str(tmp),
                                      record_video_size={"width": W, "height": H})
            ctx.add_init_script(OVERLAY)
            p = ctx.new_page()
            p.on("dialog", lambda d: d.accept())
            d = Director(p)
            base = server.base

            # ---------- opening card ----------
            p.set_content(CARD.replace("{BODY}", "<h1>AutoApply: setup guide and tour</h1><p>Set it up once in about 15 minutes. After that it searches, "
                                  "applies and contacts recruiters for you every day.</p><ol><li><span>1</span>Create your account</li>"
                                  "<li><span>2</span>Connect the AI, Gmail and the Chrome extension</li><li><span>3</span>Add your resume and profile</li>"
                                  "<li><span>4</span>Run it and follow every application</li></ol>"))
            d.wait(6)

            # ---------- the site and sign-up ----------
            p.goto(base + "/")
            d.cap("AutoApply", "AutoApply searches LinkedIn every day, scores each job against your resumes, applies in your own Chrome, "
                  "and emails the recruiter a short note.", 4)
            d.scroll(520, 10); d.wait(2.5); d.scroll(700, 12); d.wait(2); d.scroll(-1220, 8)
            d.cap("Step 1 · Create your account", "Press Get started free. Sign up with Google, or with your name and email.", 1.5)
            d.click("#cta-top", 1.5)
            d.type("#su-name", DEMO_NAME)
            d.type("#su-email", DEMO_EMAIL)
            d.click("#f-signup button[type=submit]", 1.2)
            expect(p.locator("#f-verify")).to_be_visible()
            d.cap("Step 1 · Create your account", "We email you a 6-digit code. Type it in, then choose a password: "
                  "the rule under the box turns green once it is strong enough.", 1)
            d.type("#v-code", server.code_for(DEMO_EMAIL), 0.6)
            d.type("#v-pass", DEMO_PASS, 1.2)
            d.click("#f-verify button[type=submit]", 0.5)
            p.wait_for_url("**/app**")
            seed(server.workspace(None))
            p.reload(); p.wait_for_timeout(1500)
            d.cap("Home", "This is Home. The Get started guide shows what is left to set up, one step at a time.", 4.5)

            # ---------- Setup ----------
            d.nav("setup", 1.5)
            d.cap("Step 2 · AI key", "Setup has three steps. First, a free Google AI key: it reads jobs, picks your best resume "
                  "and fills in forms. Open How to set it up for the exact clicks.", 1.5)
            d.click("#sec-ai .guide-steps > summary", 2.5)
            p.select_option("#env-LLM_PROVIDER", "gemini")
            d.type("#env-GEMINI_API_KEY", "AIzaSyD-demo-key-not-real-0000", 0.8)
            d.cap("Step 2 · AI key", "Paste the key, press Save, then Test. Keys are encrypted and never shown again.", 3)
            d.move("#sec-ai #save-keys", 20); d.wait(1)
            p.select_option("#env-LLM_PROVIDER", "ollama")  # this demo keeps its stand-in AI
            d.cap("Step 3 · Gmail", "Gmail sends recruiters a short note with your resume, from your own address. "
                  "Type your Gmail, Save, then Connect Gmail and allow sending.", 1)
            d.type("#env-APPLY_EMAIL", "riya.sharma.jobs@gmail.com", 0.5)
            d.click("#save-email", 2)
            d.cap("Step 4 · Chrome extension", "The extension applies to Easy Apply jobs in your own Chrome, with the LinkedIn login you "
                  "already use. Download it, load it in chrome://extensions, then create a connection code and paste it in.", 1)
            d.move("#sec-extension a[download]"); d.wait(1.5)
            d.click("#ext-key", 3.5)
            d.cap("Optional", "Hunter finds more recruiter emails, Telegram lets you answer questions from your phone, and a Groq key "
                  "takes over when Gemini is busy. All optional.", 1)
            d.move(".opt-card .opt-row >> nth=0"); d.wait(1); d.move(".opt-card .opt-row >> nth=1"); d.wait(1)
            d.move(".opt-card .opt-row >> nth=2"); d.wait(1.5)

            # ---------- Resumes ----------
            d.nav("resumes", 1.2)
            d.cap("Step 5 · Your resume", "Upload your resume, Word or PDF. The AI reads it and suggests job titles; "
                  "add more resumes for different kinds of roles.", 1)
            with p.expect_file_chooser() as fc:
                d.click("#upload-top", 0.3)
            fc.value.set_files({"name": "Resume_Riya_Sharma.docx", "buffer": docx(RESUME),
                                "mimeType": "application/vnd.openxmlformats-officedocument.wordprocessingml.document"})
            expect(p.locator("#roles")).to_contain_text("resume", timeout=40000)
            p.wait_for_timeout(1200)
            d.cap("Step 5 · Your resume", "Check the job titles, job type, experience and places it searches. Switch on "
                  "Apply with this resume, then Save.", 1)
            d.click(p.locator("label.toggle", has_text="Apply with this resume"), 1)
            d.scroll(380, 8); d.wait(2); d.scroll(-380, 6)
            d.click("#save:visible", 2)
            d.cap("Step 5 · Your resume", "View opens the resume right here, without downloading it.", 0.5)
            d.click("[data-view-resume]", 3.5)
            p.keyboard.press("Escape"); d.wait(1)

            # ---------- Profile ----------
            d.nav("profile", 1.2)
            d.cap("Step 6 · Profile", "Fill the required fields once: forms use them for every application. The ring on the left "
                  "shows how much is done.", 2)
            field = lambda label: p.locator("label.field", has_text=label).locator("input, select").first  # noqa: E731
            d.type(field("Notice period"), "30")
            d.type(field("Expected CTC from"), "6")
            d.type(field("Current salary"), "0")
            d.click(field("Earliest start date"), 0.2); field("Earliest start date").fill("2026-12-01"); d.wait(0.4)
            d.move(field("Willing to relocate")); field("Willing to relocate").select_option("Yes"); d.wait(0.5)
            d.move(field("Authorized to work in India")); field("Authorized to work in India").select_option("Yes"); d.wait(0.5)
            p.evaluate("scrollTo({top: 0, behavior: 'smooth'})"); d.wait(0.8)
            d.cap("Step 6 · Profile", "Add a clear, recent photo for forms that ask for one, then Save profile.", 0.5)
            d.move("#photo-card label.btn")
            p.set_input_files("#photo-card input[type=file]", {"name": "photo.png", "mimeType": "image/png", "buffer": png_avatar()})
            d.wait(2)
            d.click("#save-top", 2.5)

            # ---------- Settings ----------
            d.nav("settings", 1.2)
            d.cap("Settings", "Choose how many jobs to apply to each day and the lowest match score. Turn on Run every day to search "
                  "at your times, even with this site closed.", 1)
            d.click("[data-stepper=s-cap] [data-step='1']", 0.4); d.click("[data-stepper=s-cap] [data-step='1']", 0.6)
            d.click(p.locator("label.toggle", has=p.locator("#s-sched")), 1)
            d.cap("Settings", "Changes wait in the bar at the bottom: Save, or Discard to go back.", 1.5)
            d.click("#save:visible", 2)
            d.scroll(900, 10); d.wait(2.5)
            d.cap("Settings", "The Danger zone at the end removes waiting jobs, or deletes your account and everything in it.", 3)

            # ---------- a first search ----------
            d.nav("dashboard", 1.5)
            d.cap("Step 7 · Run it", "Press Start to search and apply. Search only finds and scores jobs without applying. "
                  "Today's run shows each step as it happens.", 1)
            d.click("#btn-discover", 1)
            for _ in range(120):
                log = " ".join(p.evaluate("fetch('/api/state').then(r => r.json()).then(s => s.log || [])"))
                if "AutoApply run finished" in log:
                    break
                p.wait_for_timeout(500)
            p.wait_for_timeout(1500)
            d.cap("Home", "Home: today's run, your numbers with their trend, applications over 30 days, what needs you, the next jobs "
                  "for the bot and the latest activity.", 3)
            d.scroll(560, 10); d.wait(3); d.scroll(560, 10); d.wait(3); d.scroll(-1120, 8)

            # ---------- Jobs ----------
            d.nav("jobs", 1.5)
            d.cap("Jobs", "Every job the bot kept, with its match score and why it matched. Easy Apply jobs are applied by the "
                  "extension in this order.", 2.5)
            d.click("#rows a[data-details] >> nth=0", 3)
            d.cap("Jobs", "A job's details: the score, why it fits, the recruiter, and interview help.", 2.5)
            p.keyboard.press("Escape"); d.wait(0.8)
            d.click("[data-tab=site]", 1.5)
            d.cap("Jobs", "Apply yourself lists good jobs on company websites. Find recruiter looks up who to email.", 1)
            d.click("[data-find]", 0.5)
            expect(p.locator("#toast")).to_contain_text("@", timeout=120000)
            d.wait(3)
            d.click("[data-tab=easy]", 1)
            d.cap("Jobs", "Tick jobs to act on many at once: remove the ones you don't want, then Undo if you change your mind.", 0.5)
            d.click("#rows .pick >> nth=0", 0.5); d.click("#rows .pick >> nth=1", 1.5)
            d.click("#pick-clear", 1)

            # ---------- Resume check ----------
            d.nav("resumes", 1.2)
            d.cap("Resume check", "Resume check compares your resume with the jobs you found: a score, the top fixes, stronger lines "
                  "and missing skills.", 0.5)
            d.click(".rc-strip", 1)
            d.click("#rv-start", 0.5)
            expect(p.locator(".rv-hero")).to_be_visible(timeout=60000)
            d.wait(3)
            p.locator(".rv-body").first.hover(); d.scroll(500, 8); d.wait(2.5)
            d.click("#rv-close", 1)

            # ---------- HR contacts, Questions, Tracker, Activity ----------
            d.nav("contacts", 1.5)
            d.cap("HR contacts", "Recruiters found for your jobs. The best email of each job gets a short note with your resume, once. "
                  "Addresses are never guessed.", 4)
            d.nav("questions", 1.2)
            d.cap("Questions", "When a form asks something new, it waits here. Answer once: the bot reuses it on every form.", 1)
            d.click(".q-opt >> nth=1", 0.8)
            d.click("[data-save]", 2.5)
            d.nav("tracker", 1.5)
            d.cap("Tracker", "Every application by stage. Drag a card when you hear back; with reply detection on, replies in Gmail "
                  "move cards for you.", 2)
            card = p.locator("[data-stage-col=applied] .track-card").first
            d.move(card); card.drag_to(p.locator("[data-stage-col=interview] .track-list")); d.wait(2)
            d.scroll(700, 10); d.wait(3); d.scroll(-700, 8)
            d.nav("activity", 1.5)
            d.cap("Activity log", "Everything the bot did, in plain words. Filter it, search it, or download it.", 1)
            d.click("[data-f=search]", 1.2); d.click("[data-f=all]", 1)

            # ---------- Community, Help, search and dark mode ----------
            d.nav("community", 1.2)
            d.cap("Community", "Share a result or an idea, or report a problem (private to you and the site owner).", 1)
            d.click("#cm-new", 1)
            d.click("[data-kind=suggestion]", 0.5)
            d.type("#cm-text", "A weekly email summary of my applications would be great.", 0.5)
            d.click("#cm-post", 2)
            d.nav("help", 1.2)
            d.cap("Help", "Help has guides, common questions and how to reach us.", 0.5)
            d.type("#faq-q", "Gemini", 2.5)
            p.keyboard.press("Control+k"); d.wait(0.6)
            d.cap("Search", "Press Ctrl+K anywhere to jump to a page or a job.", 0.3)
            p.keyboard.type("track", delay=90); d.wait(1); p.keyboard.press("Enter"); d.wait(1.5)
            d.cap("Dark mode", "The moon switches to dark mode.", 0.3)
            d.click("#theme", 2.5); d.click("#theme", 1)
            d.cap(None, None)

            # ---------- closing card ----------
            p.set_content(CARD.replace("{BODY}", "<h1>You're set</h1><p>AutoApply now searches, applies and contacts recruiters every day. "
                                  "Check Home and Questions now and then.</p><p>Every step, in words: the documentation on the site.</p>"))
            d.wait(5)
            video = p.video.path()
            ctx.close()
            browser.close()
        return Path(video), tmp
    finally:
        server.stop()


def encode(webm: Path):
    ff = imageio_ffmpeg.get_ffmpeg_exe()
    mp4, poster = OUT / "setup-guide.mp4", OUT / "setup-guide-poster.jpg"
    subprocess.run([ff, "-y", "-loglevel", "error", "-i", str(webm), "-c:v", "libx264", "-preset", "slow", "-crf", "24",
                    "-vf", "scale=1920:1080:flags=lanczos", "-pix_fmt", "yuv420p", "-r", "30", "-movflags", "+faststart", "-an",
                    str(mp4)], check=True)
    subprocess.run([ff, "-y", "-loglevel", "error", "-ss", "3", "-i", str(mp4), "-frames:v", "1", "-vf", "scale=1280:-2",
                    "-q:v", "4", str(poster)], check=True)
    return mp4, poster


if __name__ == "__main__":
    webm, tmp = record()
    mp4, poster = encode(webm)
    shutil.rmtree(tmp, ignore_errors=True)
    print("video:", mp4, round(mp4.stat().st_size / 1e6, 1), "MB")
    print("poster:", poster)
