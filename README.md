<div align="center">

# 🚀 AutoApply

### *AI-Powered Job Search, Resume Scoring, Chrome MV3 Easy Apply Automation, Recruiter Outreach & Gmail Reply-Tracked Kanban*

[![Python 3.11](https://img.shields.io/badge/Python-3.11-3776AB?style=for-the-badge&logo=python&logoColor=white)](https://www.python.org/downloads/)
[![FastAPI](https://img.shields.io/badge/FastAPI-0.110%2B-009688?style=for-the-badge&logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com/)
[![Playwright](https://img.shields.io/badge/Playwright-Chrome-2EAD33?style=for-the-badge&logo=playwright&logoColor=white)](https://playwright.dev/)
[![Chrome Extension](https://img.shields.io/badge/Chrome_Extension-MV3-4285F4?style=for-the-badge&logo=googlechrome&logoColor=white)](./extension)
[![Gemini AI](https://img.shields.io/badge/Gemini-Free_Tier-8E75B2?style=for-the-badge&logo=googlegemini&logoColor=white)](https://aistudio.google.com/)
[![Tests](https://github.com/nitin-code6/AutoApply/actions/workflows/tests.yml/badge.svg)](https://github.com/nitin-code6/AutoApply/actions/workflows/tests.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-22C55E?style=for-the-badge)](./LICENSE)

<br/>

<p align="center">
  <strong>AutoApply</strong> is an end-to-end automated job search and application platform built with <strong>FastAPI</strong>, <strong>Playwright</strong>, <strong>Vanilla ES Modules</strong>, and a <strong>Chrome Manifest V3 Extension</strong>. It discovers LinkedIn roles across every domain, scores jobs <code>0–100</code> against uploaded resumes, automates Easy Apply forms directly in your own Chrome browser, finds recruiter emails for personalized Gmail outreach, generates interview prep briefs, and updates your Kanban tracker automatically via reply detection.
</p>

<p align="center">
  <a href="#-highlights">Highlights</a> •
  <a href="#-system-architecture">Architecture</a> •
  <a href="#-how-it-works">How It Works</a> •
  <a href="#-quick-start">Quick Start</a> •
  <a href="#-configuration">Configuration</a> •
  <a href="#-development--testing">Testing</a> •
  <a href="#-privacy--security">Privacy</a>
</p>

</div>

---

## 📊 At a Glance

<table align="center">
  <tr>
    <td align="center" width="25%"><h3>0–100 AI Scoring</h3>Filters senior/unpaid/closed roles &amp; picks your best resume</td>
    <td align="center" width="25%"><h3>Chrome MV3 Runner</h3>Applies using your local Chrome session — zero LinkedIn credentials stored</td>
    <td align="center" width="25%"><h3>Smart Outreach</h3>Extracts recruiter emails, drafts Gmail notes &amp; tracks replies</td>
    <td align="center" width="25%"><h3>Self-Healing DB</h3>Startup integrity checks with automated 7-day rolling backups</td>
  </tr>
</table>

---

## ✨ Highlights

- **Multi-Resume Search & AI Scoring (`0–100`)**: Scans public LinkedIn listings (no LinkedIn sign-in needed on the server) per resume role/location; filters out senior roles, unpaid listings, duplicates, and weak matches, explaining every score and letting you override with **Apply anyway**.
- **Chrome Extension Easy Apply**: Runs inside your own Chrome browser via the bundled Manifest V3 extension (`extension/`) using your existing LinkedIn session — AutoApply never stores LinkedIn passwords.
- **Interactive Question Memory & Telegram Prompts**: Unseen application form questions are asked once (in the app UI or via Telegram bot) and reused automatically across differently worded future forms.
- **Apply-Yourself Queue**: High-scoring external company portal roles get a dedicated tab with tailored resume recommendations and pre-generated answers without consuming the bot's daily limit.
- **Recruiter Contact Discovery & Gmail Outreach**: Identifies recruiter emails across job posts, hiring teams, company sites, and Hunter.io (skipping generic inboxes), then dispatches personalized resume emails via Gmail and prepares WhatsApp notes for verified phone numbers.
- **AI Resume Review, Fit Analysis & Interview Prep**: Scores resumes (`0–100`) for content/keywords/format, highlights per-job skill gaps, and creates full **Interview Prep** briefs (company overview, likely rounds, 8–10 tailored Q&As) once a card reaches *Interview*.
- **Kanban Tracker with Automatic Reply Detection**: 30-day application velocity chart and Kanban board (*Applied → Replied → Interview → Offer → Rejected*) with optional Gmail reply scanning.
- **Multi-User Auth, Community & Owner Admin**: Email OTP / Google OAuth sign-in, encrypted per-account API keys (`Fernet`), shared Community board, and Admin usage/rate-limit dashboards.

---

## 🏗 System Architecture

```mermaid
flowchart LR
    subgraph Scheduler["FastAPI Server & Scheduler (backend/)"]
        PublicSearch["Public LinkedIn Scraper\n(No Login Required)"]
        FilterScore["Rules Filter & Gemini Scorer\n(0-100 Best Resume Fit)"]
        FormAI["Form Answer & Interview Prep Engine"]
        Outreach["Gmail OAuth + Hunter.io Outreach"]
        DB[("Per-User SQLite & SafeKeep Backups\n+ Accounts DB (SQLite/Postgres)")]
    end

    subgraph Browser["User Chrome + Extension (extension/)"]
        ExtBG["MV3 Background Worker\nPolls /api/ext/next"]
        DOM["Snapshotter & Easy Apply Form Runner"]
    end

    subgraph WebApp["AutoApply Web Console (frontend/)"]
        UI["Dashboard · Jobs · Tracker · Resumes · Setup · Community · Admin"]
    end

    PublicSearch --> FilterScore --> DB
    DB <--> UI
    DB --> ExtBG <--> DOM
    DOM <-->|"Unknown Questions / Steps"| FormAI
    ExtBG -->|"Hiring Team Pages"| Outreach
    Outreach --> DB
```

---

## 🧩 Repository Layout

| Component | Path | Purpose |
| :--- | :--- | :--- |
| **Backend Server** | `backend/` | Python 3.11 + FastAPI API, JWT auth middleware, scheduler, AI scoring, Playwright automation & SafeKeep backups |
| **Web Frontend** | `frontend/` | Plain HTML5, CSS design tokens (Light/Dark), and modular ES6 SPA — zero build step required |
| **Chrome Extension** | `extension/` | Manifest V3 extension bridging your local LinkedIn session to the AutoApply queue |
| **Deployment** | `deploy/`, `Dockerfile`, `docker-compose.yml` | Production Docker + Caddy HTTPS reverse proxy setup & Ubuntu install script |
| **Documentation** | `docs/`, `learn/PROJECT_MAP.md` | [Setup Guide](./docs/SETUP.md), [Architecture Design](./docs/DESIGN.md), [Deploy Runbook](./docs/DEPLOY.md) & complete code map |

---

## 🚀 Quick Start

### Prerequisites
- **Windows 10/11** (or Linux/Docker)
- **Python 3.11**
- **Google Chrome** or **Microsoft Edge**
- Free **[Gemini API Key](https://aistudio.google.com/apikey)** (optional Groq backup)

### Windows One-Click Setup

```bash
git clone https://github.com/nitin-code6/AutoApply.git
cd AutoApply
start.bat
```

`start.bat` creates `.venv`, installs dependencies, and launches **http://127.0.0.1:8000**.

<details>
<summary>Manual Setup (PowerShell / Bash)</summary>

```bash
git clone https://github.com/nitin-code6/AutoApply.git
cd AutoApply
python -m venv .venv
# Windows:
.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
copy .env.example .env
cd backend
..\.venv\Scripts\python.exe app.py
```
</details>

### Connect Services on the Setup Page
1. Open **http://127.0.0.1:8000**, create an account, and open **Setup**.
2. Add your free **Gemini API key**, connect **Gmail** (for recruiter outreach / reply detection), and load `extension/` via `chrome://extensions` with your connection code.
3. Upload resumes under **Resumes & roles**, complete **Profile**, and click **Start**.

---

## ⚙️ Configuration

App-wide environment variables live in `.env` (see [`.env.example`](./.env.example)), while per-user API keys are encrypted with `Fernet` inside each account workspace:

| Variable | Purpose |
| :--- | :--- |
| `OWNER_EMAIL` | Grants owner workspace and Admin analytics/limit controls |
| `PUBLIC_URL` | External origin URL (`https://` enables secure cookies) |
| `DATABASE_URL` | Optional PostgreSQL URL for accounts (defaults to SQLite `storage/app/accounts.db`) |
| `JWT_SECRET`, `SECRET_KEY` | Token signing & encryption keys (auto-generated locally if unset) |
| `RESEND_API_KEY`, `RESEND_FROM` | Optional transactional email sender for OTP signup codes |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Enables *"Continue with Google"* OAuth login |
| `JOBBOT_WEB_ONLY` | Set `1` to run the hosted web console & accounts only |

---

## 💻 CLI Usage

```bash
cd backend
..\.venv\Scripts\python.exe -m jobbot check          # Inspect configuration & missing keys
..\.venv\Scripts\python.exe -m jobbot discover       # Search and score LinkedIn listings
..\.venv\Scripts\python.exe -m jobbot run --limit 5  # Search and apply to up to 5 jobs
```

---

## 🧪 Development & Testing

AutoApply includes an extensive unit test suite (`backend/tests/`) and Playwright browser E2E suite (`backend/tests_e2e/`), executed automatically on every push via [`.github/workflows/tests.yml`](./.github/workflows/tests.yml):

```bash
cd backend
..\.venv\Scripts\python.exe scripts\test_all.py            # Run unit + Playwright browser E2E tests
..\.venv\Scripts\python.exe scripts\test_all.py --docker   # Also verify production Docker image
```

---

## 🔐 Privacy & Security

- **Zero LinkedIn Credential Storage**: Easy Apply executes inside your own Chrome browser via the MV3 extension; the server only scrapes public job pages.
- **Per-Account Key Isolation**: Passwords use `bcrypt`, sessions use signed `HttpOnly` JWT cookies (`X-JobBot` CSRF header guard), and user AI/Hunter keys are encrypted at rest with `Fernet`.
- **Database Self-Healing**: Databases run integrity checks on startup and every 24 hours, auto-restoring corrupted headers from a 7-day rolling backup (`storage/app/backups/`).

---

## 👨‍💻 Author & Support

<div align="center">

Built by **Nitin Kumar**

[![GitHub](https://img.shields.io/badge/GitHub-nitin--code6-181717?style=for-the-badge&logo=github)](https://github.com/nitin-code6)
[![LinkedIn](https://img.shields.io/badge/LinkedIn-nitbit07-0A66C2?style=for-the-badge&logo=linkedin)](https://linkedin.com/in/nitbit07)
[![Portfolio](https://img.shields.io/badge/Portfolio-nitincode.vercel.app-2b5797?style=for-the-badge)](https://nitincode.vercel.app/)
[![Email](https://img.shields.io/badge/Email-nitbit710%40gmail.com-EA4335?style=for-the-badge&logo=gmail&logoColor=white)](mailto:nitbit710@gmail.com)

</div>

---

## 📄 License

Licensed under the [MIT License](./LICENSE). Use responsibly within platform terms of service.
