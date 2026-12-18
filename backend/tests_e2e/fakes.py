"""Stand-ins for the outside world in the end-to-end tests: an AI that answers like the real one (Ollama's API), and a
small LinkedIn (public search, job pages, a company page) with a company website. Nothing reaches the internet."""
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse


# ---------- the AI ----------

def fake_ai_reply(prompt: str) -> dict:
    """An Easy Apply step: what the agent's AI would answer, from the numbered elements in the prompt."""
    page = prompt.split("PAGE NOW:", 1)[-1]
    if "your application was sent" in page.lower():
        return {"thought": "CONFIRMATION", "actions": [{"type": "done", "summary": "sent"}]}
    elements = []
    for line in page.split("Interactive elements:", 1)[-1].split("\n\nVisible text", 1)[0].splitlines():
        m = re.match(r"\[(\d+)\] (\w+) (\{.*\})$", line.strip())
        if m:
            elements.append({"i": int(m.group(1)), "tag": m.group(2), **json.loads(m.group(3))})
    actions = []
    for el in elements:
        label = (el.get("label") or "").lower()
        if el["tag"] == "input" and "phone" in label and not el.get("value"):
            actions.append({"type": "fill", "i": el["i"], "value": "9876543210"})
        elif el["tag"] == "select" and "email" in label and el.get("value") == "Select an option":
            actions.append({"type": "select", "i": el["i"], "value": "me@example.com"})
        elif el.get("type") == "file":
            actions.append({"type": "upload", "i": el["i"], "file": "resume"})
        elif el.get("type") == "radio" and "authorized" in (el.get("group") or "").lower() and label == "yes" \
                and not el.get("checked"):
            actions.append({"type": "check", "i": el["i"]})
    for name in ("Submit application", "Review", "Next"):
        button = next((el for el in elements if el["tag"] == "button" and el.get("text") == name), None)
        if button:
            actions.append({"type": "click", "i": button["i"]})
            break
    return {"thought": "FORM", "memo": "", "actions": actions}


def ai_answer(system: str, user: str) -> dict:
    """Any request AutoApply sends to its AI, answered by kind."""
    if "You read resumes" in system:
        return {"role": "Data Analyst", "summary": "I analyse data with SQL, Excel and Power BI.",
                "skills": ["SQL", "Excel", "Power BI"], "keywords": ["data analyst"],
                "suggested_titles": ["Data Analyst", "Business Analyst"], "years_experience": 0,
                "highlights": ["Built a sales dashboard used by 40 people"],
                "profile": {"first_name": "Demo", "last_name": "User", "phone_country_code": "+91",
                            "phone": "9876543210", "email": "demo.user@example.com",
                            "linkedin": "https://www.linkedin.com/in/demo-user", "city": "Pune", "country": "India",
                            "education": [{"school": "Pune University", "degree": "B.Tech", "field": "Mechanical",
                                           "end": "2025"}]}}
    if "You screen job postings" in system:
        names = re.findall(r"- (\S+\.docx):", user) or ["Resume.docx"]
        scores = {"4001": 88, "4002": 93, "4003": 80}  # job ids are numbers, as on LinkedIn
        return {"results": [{"job_id": j, "required_years": 0, "match_score": scores.get(j, 75),
                             "best_resume": names[0], "reason": "Skills match the role."}
                            for j in re.findall(r"job_id:\s*(\S+)", user)]}
    if "reviewing one resume" in system:
        first = next((l for l in user.split("RESUME:", 1)[-1].splitlines() if len(l.split()) >= 5 and "@" not in l), "")
        return {"verdict": "A clear analyst resume; add numbers to show your impact.",
                "scores": {"content": 64, "keywords": 58, "format": 80},
                "strengths": ["Clear SQL and Excel skills", "Relevant degree for analyst roles"],
                "fixes": [{"title": "Add numbers to your results", "why": "Recruiters look for impact first.",
                           "example": "Built a sales dashboard used by [number] people"},
                          {"title": "Add Power BI if you have used it", "why": "Most of your jobs ask for it.", "example": ""}],
                "rewrites": [{"before": first, "after": first + ", saving the team [number] hours a week"}] if first else [],
                "missing_skills": ["Power BI", "Excel", "Tableau"]}
    if "short, genuine note" in system:
        return {"subject": "Application", "body": "Hello, I applied for this role and would love to talk."}
    if "PAGE NOW:" in user:
        return fake_ai_reply(user)
    return {"why_company": "Good fit.", "cover_note": "Cover note.", "key_points": ["SQL"], "watch_out": []}


class _AI(BaseHTTPRequestHandler):
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        msgs = body["messages"]
        raw = json.dumps({"message": {"content": json.dumps(ai_answer(msgs[0]["content"], msgs[-1]["content"]))}}).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


# ---------- LinkedIn's public pages and a company website ----------

# job id -> (title, company, Easy Apply?, description)
JOBS = {
    "4001": ("Data Analyst", "Acme", True, "Analyse sales data with SQL and Power BI. Freshers welcome."),
    "4002": ("Business Analyst", "Globex", True, "Work with SQL and Excel on reporting. Entry level."),
    "4003": ("Reporting Analyst", "Acme", False, "Build reports in Excel. Graduates welcome."),
    "4004": ("Business Analyst (2-4 Years)", "Initech", True, "Business analysis for our clients."),
}


def _card(job_id):
    title, company, _, _ = JOBS[job_id]
    return (f'<li><div class="base-card job-search-card" data-entity-urn="urn:li:jobPosting:{job_id}">'
            f'<h3 class="base-search-card__title">{title}</h3><h4 class="base-search-card__subtitle">'
            f'<a href="#">{company}</a></h4><span class="job-search-card__location">Pune, India</span></div></li>')


class _LinkedIn(BaseHTTPRequestHandler):
    def do_GET(self):
        url = urlparse(self.path)
        q = parse_qs(url.query)
        base = f"http://127.0.0.1:{self.server.server_port}"
        if url.path.endswith("/seeMoreJobPostings/search"):
            first_page = q.get("start", ["0"])[0] == "0"
            ids = [j for j, v in JOBS.items() if v[2] or "f_AL" not in q] if first_page else []
            body = "".join(_card(j) for j in ids)
        elif "/jobPosting/" in url.path:
            title, company, easy, text = JOBS[url.path.rsplit("/", 1)[-1]]
            control = "public_jobs_apply-link-onsite" if easy else "public_jobs_apply-link-offsite_sign-in"
            body = (f'<h2 class="top-card-layout__title">{title}</h2>'
                    f'<a class="topcard__org-name-link" href="{base}/company/{company.lower()}">{company}</a>'
                    f'<span class="topcard__flavor topcard__flavor--bullet">Pune, India</span>'
                    f'<a data-tracking-control-name="{control}" href="#">Apply</a>'
                    f'<div class="show-more-less-html__markup">{text}</div>')
        elif url.path.startswith("/company/"):
            name = url.path.split("/")[2]
            body = f'<a data-tracking-control-name="about_website" href="{base}/site/{name}/">{name}.example</a>'
        elif url.path.startswith("/site/") and url.path.endswith("/careers"):
            name = url.path.split("/")[2]
            body = f"<main><h1>Careers</h1><p>Send your CV to careers@{name}.example</p></main>"
        elif url.path.startswith("/site/"):
            name = url.path.split("/")[2]
            body = (f'<main><h1>{name}</h1><p>Questions? info@{name}.example</p>'
                    f'<a href="{base}/site/{name}/careers">Careers</a></main>')
        else:
            self.send_response(404)
            self.end_headers()
            return
        raw = body.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def log_message(self, *args):
        pass


def start(handler) -> ThreadingHTTPServer:
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def start_ai() -> ThreadingHTTPServer:
    return start(_AI)


def start_linkedin() -> ThreadingHTTPServer:
    return start(_LinkedIn)
