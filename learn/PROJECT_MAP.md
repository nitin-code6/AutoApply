# AutoApply — Project Map

**One file to answer two questions:**

1. *"How did you build this, starting from the very first file?"* → [Part 1](#part-1--how-it-was-built-file-by-file-in-the-real-order)
2. *"Something is broken — which file, which function?"* → [Part 2](#part-2--the-bug-finder) (symptom → file → function), and
   [Part 4](#part-4--every-file-and-every-function) (every file, every function, with line numbers and what it does).

The file order in Part 1 is not reconstructed from memory: it is read from the record of the build sessions
(the moment each file was first written), 24 Oct → 4 Nov 2026. Line numbers in Part 4 are from the code as of 4 Nov 2026,
after the company search and sort and the cleanup that removed the old server-side form agent. If you edit a file, line
numbers below it shift, but function names stay the same, so search for the name (`Ctrl+Shift+F` in VS Code, or `Ctrl+P`
then `@name` to jump to a function in the open file).

---

## Contents

- [Part 1 — How it was built, file by file, in the real order](#part-1--how-it-was-built-file-by-file-in-the-real-order)
- [Part 2 — The bug finder](#part-2--the-bug-finder) (and the [bugs found and fixed](#bugs-found-while-writing-this-guide-all-fixed-on-4-nov-2026))
- [Part 3 — How to debug anything in this project](#part-3--how-to-debug-anything-in-this-project)
- [Part 4 — Every file and every function](#part-4--every-file-and-every-function)
- [Part 5 — Files that are not code](#part-5--files-that-are-not-code)

---

## Part 1 — How it was built, file by file, in the real order

### The idea behind the order: build from the bottom up

Every file depends on files "below" it. You can't score a job before you can call the AI, and you can't call the AI
before you can read the API key from settings. So the first version was written **foundation first**:

```
            main.py  (run everything)
               │
            agent.py  (fill a form)          ← needs everything below
         ┌─────┼──────────┐
   browser.py  snapshot.py  linkedin.py      ← drive Chrome, read pages
         │
   scorer.py   resume_parser.py              ← use the AI
         │
   db.py   notify.py   vault.py   email_otp.py   ← store data, alert, secrets, read codes (vault and code reading: removed 4 Nov)
         │
       llm.py                                ← talk to Gemini
         │
      config.py                              ← read settings and keys
         │
   requirements.txt  .env.example  config/*.json   ← what to install, which keys, starting settings
```

When you explain the project, use this exact story: *"I started with configuration, then the AI client, then storage,
then the logic that uses them, then the browser automation, then the program that ties them together, then the web UI on
top."* It shows you think in layers.

### Phase 1 — The first script version (24 Oct, 11:38 → 11:50), all in one folder `C:\auto_job_apply`

| Time | File (first name) | Why it came at this point | Where it lives today |
|---|---|---|---|
| 11:38 | `requirements.txt` | **The very first file.** Lists the libraries to install (Playwright, Gemini, Gmail API, cryptography, pypdf, dotenv). Nothing runs without them. | `backend/requirements.txt` |
| 11:38 | `.env.example` | Which secret keys the program needs (Gemini key, Telegram token...), with empty values. The real `.env` is never committed. | `.env.example` |
| 11:38 | `.gitignore` | Tells git never to upload `.env`, resumes, databases, the browser profile. Written *before* any secret exists. | `.gitignore` |
| 11:39 | `config/roles.json` | Which job titles, places, job types and experience to search for, **per resume**. | `backend/jobbot/templates/roles.json` |
| 11:39 | `config/settings.json` | Numbers that control the bot: min score, daily cap, AI model names and limits. | `backend/jobbot/templates/settings.json` |
| 11:39 | `config/profile.json` | Your facts for forms: contact, education, work, salary, notice period. | `backend/jobbot/templates/profile.json` |
| 11:39 | `tools/convert_resumes.ps1` | A helper to convert resumes (later dropped). | removed |
| 11:40 | **`config.py`** | **The first Python file.** Loads the three JSON files and `.env`, checks them, and gives every other file one place to read settings from (`load_settings()`, `load_roles()`, `secret()`). | `backend/jobbot/core/config.py` |
| 11:44 | `llm.py` | The one function every AI feature calls: `ask_json(system, user)`, with rate limits. | `backend/jobbot/ai/llm.py` |
| 11:45 | `vault.py` | Stores passwords for career-site accounts (encrypted). | removed 4 Nov (applying is Easy Apply only) |
| 11:45 | `notify.py` | Sends alerts (Telegram) and waits for your answer. | `backend/jobbot/integrations/notify.py` |
| 11:45 | `email_otp.py` | Reads verification codes from Gmail (for career sites). | became `backend/jobbot/integrations/gmail.py` |
| 11:45 | `db.py` | The SQLite tables: jobs, answers, questions, LLM usage. | `backend/jobbot/core/db.py` |
| 11:46 | `resume_parser.py` | Reads each resume and asks the AI for role, summary, skills. | `backend/jobbot/ai/resume_parser.py` |
| 11:46 | `scorer.py` | Rule filters + AI scoring of jobs against resumes. | `backend/jobbot/ai/scorer.py` |
| 11:47 | `browser.py` | Starts Chrome with Playwright using a saved profile (your LinkedIn login at that time). | `backend/jobbot/automation/browser.py` (now only for company websites) |
| 11:48 | `linkedin.py` | Builds LinkedIn search URLs and checks for the login page. | `backend/jobbot/automation/linkedin.py` (now search filters and job links only) |
| 11:48 | `snapshot.py` | Turns a web page into a numbered list of fields the AI can read. | `backend/jobbot/automation/snapshot.py` (+ copy in `extension/snapshot.js`) |
| 11:49 | `agent.py` | The AI agent loop: snapshot → ask AI → do actions → repeat. | the loop moved to `remote_agent.py` (driven by the extension); `agent.py` now keeps only the form rules and message-building |
| 11:50 | `main.py` | Ties it together: search → score → apply. | became `backend/jobbot/pipeline.py` + `cli.py` |
| 11:50 | `tools/first_login.py`, `tools/telegram_chat_id.py`, `tools/gmail_auth.py` | One-time helpers: log in to LinkedIn, find your Telegram chat id, connect Gmail. | `backend/scripts/` (first_login removed later) |
| 11:50 | `blocklist.txt`, `run_daily.bat`, `SETUP.md` | Companies to skip, a Windows scheduled run, setup instructions. | `backend/scripts/run_daily.bat`, `docs/SETUP.md` |

At this point it was a **command-line program**: you ran `python main.py` and watched the terminal.

### Phase 2 — The first web UI (24 Oct, 12:03 → 12:24)

You asked for "a frontend where users can upload resumes, give their Gmail and API keys, and press start".

| Time | File | Why |
|---|---|---|
| 12:03 | `runtime.py` | Captures everything the bot prints so the web page can show it as a live log; adds Stop. → `core/runtime.py` |
| 12:07 | `web/server.py`, `app.py`, `start.bat` | A FastAPI server and a double-click launcher. |
| 12:08–12:09 | `web/static/index.html`, `style.css`, `app.js` | The first page (one file each). |
| 12:24 | `install.ps1` | Creates the virtual environment and installs everything. → `backend/scripts/install.ps1` |

### Phase 3 — First reorganisation into a real package (24 Oct, 12:38 → 12:48)

The single folder was getting crowded, so the files were **moved into a Python package** with one folder per kind of
work. This is the structure you still have:

```
mkdir jobbot/core jobbot/ai jobbot/integrations jobbot/automation jobbot/web/routes ...
mv config.py db.py runtime.py           jobbot/core/
mv llm.py resume_parser.py scorer.py    jobbot/ai/
mv email_otp.py                         jobbot/integrations/gmail.py
mv notify.py vault.py                   jobbot/integrations/
mv browser.py snapshot.py linkedin.py agent.py   jobbot/automation/
```

Then, in about ten minutes, the web part was rewritten properly, split into many small files:

| Time | Files | What they are |
|---|---|---|
| 12:39 | `jobbot/cli.py`, `__main__.py`, `__init__.py` | `python -m jobbot run` works from the command line |
| 12:40 | `web/state.py`, `web/scheduler.py` | the bot's run state; daily runs |
| 12:40–12:41 | `web/routes/status.py, setup.py, resumes.py, preferences.py, run.py, questions.py, jobs.py`, `web/app.py` | the API, one file per area |
| 12:41–12:42 | `static/index.html`, `css/tokens.css, layout.css, components.css` | the page shell and the design system |
| 12:43 | `js/lib/dom.js, api.js, store.js`, `js/components/icons.js, controls.js, Sidebar.js, Notifier.js, PromptBanner.js` | shared JS helpers and small UI pieces (Notifier and PromptBanner removed 4 Nov) |
| 12:44–12:47 | `js/pages/DashboardPage.js, ResumesPage.js, ProfilePage.js, QuestionsPage.js, JobsPage.js, SetupPage.js, SettingsPage.js`, `components/RoleCard.js, FormField.js`, `profileSchema.js`, `main.js` | one JS module per page; `main.js` switches between them |
| 12:47 | `tests/__init__.py, helpers.py, test_answers.py, test_filters.py, test_llm_limits.py` | **the first tests**: saved answers, title filters, AI limits |
| 12:48 | `README.md` | |

### Phase 4 — Easy Apply only + recruiter outreach (24 Oct, 14:55 → 16:08)

| Time | File | Why |
|---|---|---|
| 14:55 | `automation/sites.py` | notes the bot learns about each career site (from the "apply on any site" attempt) |
| 15:25 | `ai/resume_parser.py` (rewritten) | resumes as Word files |
| 15:27 | `ai/prepare.py` | ready answers for jobs you apply to yourself |
| 15:31 | `automation/linkedin_resumes.py` | managed resumes stored on LinkedIn (removed later with the LinkedIn login) |
| 15:32 | `automation/outreach.py` | write and send the recruiter email |
| 15:36 | `automation/contacts.py` | find recruiter emails and numbers |
| 15:39–15:40 | `tests/test_contacts.py`, `web/routes/contacts.py`, `pages/ContactsPage.js` | test, API and page for contacts |
| 16:08 | `integrations/hunter.py` | Hunter.io email finder |

### Phase 5 — Many users (24 Oct, 17:02 → 17:11)

| Time | File | Why |
|---|---|---|
| 17:02 | `core/accounts.py`, `web/security.py` | users, passwords, sign-in codes; JWT sessions and the auth middleware |
| 17:03 | `integrations/mailer.py`, `web/routes/auth.py` | send sign-up codes; sign-up/sign-in routes |
| 17:04 | `core/runtime.py` (rewritten) | one log and one Stop switch **per user** |
| 17:05 | `tests/test_auth.py` | |
| 17:08–17:11 | `lib/theme.js, site.js`, `css/site.css`, `auth.html`, `js/auth.js`, `app.html` (index.html renamed), `pages/HelpPage.js`, `components/Guide.js` | public pages, sign-in page, light/dark theme |

### Phase 6 — Second reorganisation: `backend/` and `frontend/` (24 Oct, 17:13)

```
mkdir backend frontend storage/app storage/users/owner/data
mv jobbot tests scripts requirements.txt app.py backend/
mv backend/jobbot/web backend/jobbot/api          ← "web" renamed to "api"
mv backend/jobbot/api/static/*  frontend/          ← the website gets its own top folder
mv credentials.json vault.key ... storage/app/     ← app-wide secrets
```

From here the paths are the ones you know.

### Phase 7 — Admin, tracker, reply detection, docs, first deploy (24 Oct, 17:17 → 21:54)

| Time | File | Why |
|---|---|---|
| 17:17 | `docs/SETUP.md` | |
| 17:23–17:24 | `api/routes/admin.py`, `pages/AdminPage.js`, `tests/test_admin.py` | owner's admin page |
| 17:36–17:39 | `tests/test_profile.py`, `pages/TrackerPage.js` | tracker board |
| 17:43–17:45 | `api/scheduler.py` (rewritten), `api/routes/system.py`, `backend/app.py`, `tests/test_schedule.py` | per-user schedule |
| 17:49–17:52 | `ai/replies.py`, `docs.html`, `css/docs.css`, `tests/test_replies.py` | reply detection; user docs |
| 18:00 | `docs/DESIGN.md`, `docs/DEPLOY.md`, `LICENSE`, `render.yaml` | ready for GitHub (Render later removed) |
| 18:04–18:09 | `integrations/digest.py`, `tests/test_digest.py`, `tests/test_counts.py` | a daily summary email (removed next day) |
| 21:00–21:01 | `api/routes/browser_view.py`, `components/BrowserView.js` | watch the server's Chrome from the site |
| 21:05 | `Dockerfile`, `docker-compose.yml`, `deploy/entrypoint.sh, Caddyfile, install.sh`, `tests/test_server.py` | **the server version** |
| 21:40–21:54 | `tests_e2e/__init__.py, harness.py, test_e2e.py, test_docker.py`, `scripts/test_all.py`, `.github/workflows/tests.yml` | **end-to-end tests and CI** |

### Phase 8 — The extension era (25 Oct)

| Time | File | Why |
|---|---|---|
| 06:11–06:38 | `tests/test_daily.py, test_sessions.py, test_security.py`, `api/readiness.py`, `tests/test_readiness.py`, `core/profile_sync.py`, `tests/test_profile_sync.py` | security fixes; "Start only when ready"; answers fill profile fields |
| 07:04–07:06 | `integrations/linkedin_check.py`, `tests/test_linkedin_search.py` | checking the LinkedIn session (removed when the login was dropped) |
| 08:19 | `automation/remote_agent.py` | the agent, driven step by step over HTTP |
| 08:20 | `api/routes/extension.py` | `/api/ext/*` routes |
| 08:21–08:22 | `extension/manifest.json, page.js, background.js, popup.html, popup.css, popup.js` | **the Chrome extension** |
| 08:24–08:26 | `tests/test_extension.py`, `tests_e2e/test_extension_e2e.py` | |
| 10:26 | `integrations/telegram_questions.py` | answer new questions from Telegram |
| 12:08–12:09 | `tests_e2e/fakes.py, test_user_flow_e2e.py` | fake LinkedIn + fake AI; start-to-finish test |
| 18:51–18:54 | `ai/resume_review.py`, `components/ResumeReview.js`, `tests/test_resume_review.py` | Resume check |
| 19:02–19:05 | `core/community.py`, `pages/CommunityPage.js`, `tests/test_community.py` | Community |

`linkedin_public.py` (search without login), `state.py`'s per-account runs and many edits happened by **editing** existing
files rather than creating new ones, so they don't appear as "new file" here.

### Phase 9 — Later features (26 Oct → 2 Nov)

| Date | File | Why |
|---|---|---|
| 26 Oct | `components/TimePicker.js`, `JobDetails.js`, `ActivityChart.js`; `tests/test_job_details.py, test_badges.py, test_parallel_runs.py, test_upload_names.py` | time picker, job panel, 30-day chart; tests for counts, parallel runs, file names |
| 26 Oct | `core/places.py`, `tests/test_places.py` | queue follows your place settings |
| 26 Oct | `ai/answers.py`, `components/PlaceInput.js` | same question in other words; location suggestions |
| 27 Oct | `tests/test_outreach_job_ref.py, test_contact_sources.py` | job ID in every note; where contacts came from |
| 27 Oct | `core/safekeep.py`, `tests/test_safekeep.py` | **after the crash**: database repair and backups |
| 29 Oct | `tests/test_gmail_client.py` | one Gmail connection per thread |
| 31 Oct | `frontend/404.html`, `robots.txt` | |
| 31 Oct | `ai/prepare.py` (rewritten), `core/limits.py`, `tests/test_job_ai_help.py, test_limits.py` | resume fit, interview prep, per-account limits |
| 2 Nov | `tests/test_snapshot_fields.py, test_review_fixes.py` | number-field loop fix; security review fixes |

### Phase 10 — Documenting, fixing and cleaning up (2–4 Nov)

| Date | Change | Why |
|---|---|---|
| 4 Nov | 7 small bugs fixed (Dashboard step count, 72-byte password limit, end-of-run counts, candidate note sent to the scorer, test runner placement, two out-of-date comments) | Found while writing this map; see Part 2, "Bugs found while writing this guide" |
| 4 Nov | Jobs page: company search and a sort menu (Bot order / Newest, Top score, Low score, Company A-Z) on every tab | `api/routes/jobs.py` (`q`, `sort`, `SORTS`), `pages/JobsPage.js`, `css/components.css` |
| 4 Nov | **Cleanup: the old server-side form agent removed** — `vault.py`, `sites.py`, `api/routes/browser_view.py`, `components/BrowserView.js`, `PromptBanner.js`, `Notifier.js`, the `apply-url` command, the "waiting for you" prompts, Gmail code reading, screenshots, screen sharing (`x11vnc`), and most of `agent.py` | Applying has been Easy Apply only (through the extension) since 25 Oct; this code was only reachable from a developer command. The Easy Apply agent keeps the form rules (`agent.py` → `FILLING_RULES`) |

**Total:** 186 files were created along the way; some were deleted or merged, leaving the 191 tracked files you have now
(including images, icons and the video).

---

## Part 2 — The bug finder

Find your symptom, open the first file/function, and work down the list. `→` means "then look at".

### Searching and the job list

| Symptom | Look here first | Then |
|---|---|---|
| A run finds **0 jobs** for every search | `automation/linkedin_public.py` → `search()`, `_get()` (LinkedIn may have answered 429/999, or changed its HTML so `parse_cards()` finds nothing) | `automation/linkedin.py` → `search_params()` (wrong filters); the role's titles/places in `roles.json` |
| Jobs found but the title/company is empty | `linkedin_public.py` → `parse_cards()` / `parse_job()` / `_first()` (CSS class names changed on LinkedIn) | `pipeline.py` → `discover()` (falls back to the card's title) |
| Easy Apply jobs land on "Apply yourself" | `linkedin_public.py` → `parse_job()` (`apply-link-onsite` text) | `pipeline.py` → `discover()` (`easy_ids`), `status_after_scoring()` |
| Good jobs are all "Not a match" | `ai/scorer.py` → `prefilter()`, `years_filter()`, `min_years_mentioned()` (the `reason` column says which) | `SCORE_PROMPT` and `settings.json` → `min_match_score` |
| Jobs never get a score (stay "new") | `ai/scorer.py` → `score_jobs()` (batch failed, see log `[scorer]`) | `ai/llm.py` → `ask_json()`; the Gemini key on Setup |
| Waiting jobs suddenly disappear from the queue | `pipeline.py` → `drop_outside_places()` | `core/places.py` → `fits()`, `learn()` |
| The same job appears twice | `core/db.py` → `is_duplicate()`, `normalize_title()` | |
| Company search finds nothing / wrong jobs | `api/routes/jobs.py` → `jobs()` (the `q` part: `LIKE` on the company name) | `frontend/js/pages/JobsPage.js` → `load()` (sends `q`) |
| The sort menu has no effect | `api/routes/jobs.py` → `SORTS`, `jobs()` | `JobsPage.js` → `setTab()` (fills the menu), `load()` (sends `sort`) |
| A tab shows only 200 of your jobs | `JobsPage.js` → `load()` (the API returns at most 200 by default); search or sort to reach the rest | `api/routes/jobs.py` → `jobs()` (`limit`) |
| Too few/too many company-site jobs | `core/db.py` → `list_site_jobs()` | `settings.json` → `site_jobs_per_easy` |

### The AI

| Symptom | Look here first | Then |
|---|---|---|
| "daily free quota used up" | `ai/llm.py` → `_acquire()`, `model_for()`, `ask_json()` | `llm_usage` table in `jobs.db`; `settings.json` → `llm.limits` |
| "limit of N AI requests ... set by the site owner" | `core/limits.py` → `current()` | Admin page → Usage and limits |
| Everything is slow / waits 60 s | `ai/llm.py` → `_acquire()` (per-minute window full) | `limits_for()` (`rpm`) |
| "Gemini API key is not set" / 400 errors | `ai/llm.py` → `_gemini()` | `core/config.py` → `secret()`; Setup page key |
| The AI's reply "was not valid JSON" | `ai/llm.py` → `_parse_json()`, `_call()` | the prompt in the calling file |
| A resume shows wrong skills/role | `ai/resume_parser.py` → `resume_text()` / `build_index()` | `resumes/index.json` in the workspace |
| Resume check numbers look wrong | `ai/resume_review.py` → `checks()`, `review()` | `resumes/reviews.json` |

### Applying (extension + agent)

| Symptom | Look here first | Then |
|---|---|---|
| Extension says "not connected" / 401 | `api/security.py` → `extension_from_scope()`, `extension_token()` | `extension/popup.js` (saved site and key); make a new code on Setup |
| Dashboard Start does nothing in Chrome | `api/routes/extension.py` → `heartbeat()`, `request_start()` | `extension/background.js` → `checkIn()`, `runQueue()`; is Chrome open? |
| Extension says no jobs waiting | `api/routes/extension.py` → `next_job()` (daily cap, resume switched off, file missing) | `core/db.py` → `to_apply()`; `pipeline.py` → `pick_jobs()` |
| "no Easy Apply button on the job page" | `extension/page.js` → `JOBBOT_PAGE_STATE()`, `JOBBOT_CLICK_EASY_APPLY()` | `background.js` → `readJobPage()` |
| A form field is filled wrongly | the job's log file `storage/users/<id>/data/logs/<job_id>_<time>.json` (every step, what the AI saw and did) | `automation/agent.py` → `FILLING_RULES`; `remote_agent.py` → `EASY_APPLY_PROMPT`; your profile |
| A field is not seen at all | `extension/snapshot.js` (`JOBBOT_SNAPSHOT`: visibility, labels) | must stay identical to `automation/snapshot.py` (a test checks) |
| An action "did nothing" | `extension/page.js` → `JOBBOT_ACT()` | the `results` sent back in the next `/api/ext/step` |
| The bot goes in circles / "went in circles" | `automation/remote_agent.py` → `_step()` (loop signatures), `_plan()` | the job's log file |
| "done rejected" / application not recorded | `remote_agent.py` → `_plan()`, `finish()`; `agent.py` → `CONFIRM_WORDS` | |
| The same question is asked again | `core/db.py` → `find_answer()`, `same_question()`, `normalize_question()` | `ai/answers.py` → `find()` |
| A question never releases its jobs | `core/db.py` → `save_answer()`, `dismiss_question()` | `api/routes/questions.py` |
| Salary is shared although it is 0 | `core/config.py` → `pay_facts()` | the form rules in `agent.py` |
| Applications beyond the daily limit | `core/config.py` → `daily_cap()`; `core/db.py` → `applied_today()` | `api/routes/extension.py` → `next_job()` |
| Extension opens many tabs / freezes | `extension/background.js` → `workTab()`, `openJob()`, the `tabs.onCreated` listener, `run()` (`RUN_LIMIT`) | |
| Job marked failed when the server restarted | `extension/background.js` → `applyOne()` catch block, `unreachable()`, `waitForJobBot()` | |
| "Chrome is not signed in to LinkedIn" notice | `api/routes/extension.py` → `finish()` (`signed_out`); `core/linkedin_notice.py` | sign in to linkedin.com in Chrome |

### Recruiter emails and contacts

| Symptom | Look here first | Then |
|---|---|---|
| No email found for a company | `automation/contacts.py` → `find()` (tries each source in order) | `_hunter()`, Hunter key/quota; `extension/background.js` → `readRecruiter()` |
| Wrong or general address used (info@, a job board) | `automation/contacts.py` → `is_job_contact()` and the domain rules | the `contacts` table's `source_url` column shows where it came from |
| Email not sent | `automation/outreach.py` → `after_apply()`, `send_email()` (daily limit, already contacted, no resume) | `integrations/gmail.py` → `can_send()`, `send_email()`; Gmail connected? |
| Email text is wrong | `automation/outreach.py` → `draft()`, `email_subject()`, `greet()`, `signature()` | |
| Follow-up sent as a new email / not sent | `automation/outreach.py` → `follow_ups_due()`, `send_follow_ups()`, `earlier_email()` | `integrations/gmail.py` → `find_sent()`; reply detection must be on |
| Find recruiter button never finishes | `api/routes/contacts.py` → `find_contacts()`, `find_progress()` | `api/state.py` → `browser_task_when_free()` |

### Tracker, Gmail, Telegram

| Symptom | Look here first | Then |
|---|---|---|
| Cards don't move after a reply | `ai/replies.py` → `scan()`, `candidates()`, `_classify()` | `integrations/gmail.py` → `search()`, `can_read()`; `api/scheduler.py` → `_maybe_check_replies()` |
| Reply check stuck | `api/routes/tracker.py` → `check_now()` | `gmail.py` → `_execute()` (waits on Google's per-minute limit) |
| Gmail "Connect" fails | `api/routes/setup.py` → `gmail_web_start()`, `gmail_web_callback()` | `integrations/gmail.py` → `web_ready()`, `web_finish()` |
| Telegram questions not arriving / answers ignored | `integrations/telegram_questions.py` → `send()`, `collect()` | `api/scheduler.py` → `_collect_telegram_answers()` |

### Accounts and security

| Symptom | Look here first | Then |
|---|---|---|
| Sign-up code email never arrives | `integrations/mailer.py` → `send_code()`, `_resend()` (`NotConfigured`) | `core/accounts.py` → `issue_code()` (cool-down); server log for the owner's first code |
| "Wrong code" although it's right | `core/accounts.py` → `check_code()` (expiry, attempts) | |
| Signed out all the time | `api/security.py` → `session_from_scope()`, `needs_renewal()`, cookie flags in `session_cookie_header()` | `PUBLIC_URL` must start with `https://` only on https |
| "Request blocked (missing app header)" | `api/security.py` → `AuthMiddleware` (CSRF check) | `frontend/js/lib/api.js` → `api()` adds `X-JobBot` |
| "Too many attempts" | `api/security.py` → `too_many_failures()`, `record_failure()` | |
| Long password refused on sign-up | `core/accounts.py` → `password_problem()` (limit is 72 bytes, because `hash_password()`'s bcrypt refuses more) | |
| One user sees another user's data | `api/security.py` → `AuthMiddleware` (sets the workspace); `core/config.py` → `_workspace`, `set_workspace()` | `api/state.py` → `spawn()` (copies context into threads) |
| A user can read a file they shouldn't | `core/config.py` → `load_roles()` (resume must be a file name in the resumes folder); `api/routes/extension.py` → `resume()` | |

### Runs, schedule, Stop

| Symptom | Look here first | Then |
|---|---|---|
| Start says not ready | `api/readiness.py` → `first_problem()` | the Dashboard checklist |
| Daily run never starts | `api/scheduler.py` → `_check_user()`, `due_slots()` | `data/schedule_state.json` (already done?); the settings `schedule` block; server time zone (`TZ`) |
| Daily run started twice | `api/scheduler.py` → `_mark_done()`, `_done_slots()` | |
| Stop doesn't stop | `core/runtime.py` → `check_stop()`, `wait()`, `stop_for()` | a loop that uses `time.sleep` instead of `runtime.wait()` |
| "already running" | `api/state.py` → `start_run()`, `state_for()` | |
| Activity log empty | `core/runtime.py` → `Tee`, `log_for()`, `current_owner` | `api/routes/status.py` → `state()` |

### Website (frontend)

| Symptom | Look here first | Then |
|---|---|---|
| Page blank / button does nothing | browser console (F12) for the error, then the page's file in `frontend/js/pages/` | `frontend/js/main.js` → `navigate()` |
| Numbers on the Dashboard don't update | `frontend/js/lib/store.js` → `refresh()`, `startPolling()` | `api/routes/status.py` → `state()` |
| Menu counts wrong | `api/routes/status.py` → `state()` (badge counts) | `components/Sidebar.js` |
| "Now applying" card never shows the step number | `frontend/js/pages/DashboardPage.js` → `nowCard()` (the `/step \d+:/` regex) | `remote_agent.py` → `_step()` prints the `step N:` lines it counts |
| Dark/light theme wrong | `frontend/js/lib/theme.js`, `css/tokens.css` | |
| Layout broken on phones | `css/layout.css` / `components.css` `@media` rules | |

### Server and data

| Symptom | Look here first | Then |
|---|---|---|
| Site down after an update | `sudo docker compose logs app` on the server | `deploy/entrypoint.sh`, `Dockerfile` |
| Database "malformed" / can't sign in | `core/safekeep.py` → `check_all()`, `repair()` (runs on start; damaged copy kept next to the file) | `storage/app/backups/` |
| Every page 500 for a new account | `core/config.py` → `create_workspace()`; `api/security.py` → `AuthMiddleware` (creates missing files) | |
| Disk full | `automation/browser.py` (page cache size) | Docker images: `docker system df` |
| Times are 5½ hours off | `Dockerfile` → `TZ=Asia/Kolkata` | |

### Bugs found while writing this guide (all fixed on 4 Nov 2026)

Good story for an interview: "while documenting the code I found and fixed these". Each was small and real; all 7
are fixed, and the full test suite passes (a new test, `PasswordLengthTest` in `tests/test_auth.py`, covers #2).

| # | Where | What was wrong | How it was fixed |
|---|---|---|---|
| 1 | `frontend/js/pages/DashboardPage.js:284` (`nowCard()`) | The regex `/step \d+:/` has an invisible backspace byte (0x08) where `\b` was meant, so it never matches: the card always says "Opening the job", never "Filling the form, step N" | Retype it as `/\bstep \d+:/` |
| 2 | `backend/jobbot/core/accounts.py:149` (`password_problem()`) | Allows up to 128 characters, but bcrypt 5 (`hash_password()`) refuses passwords over 72 bytes, so a 73–128 character password passes the check and then errors on sign-up/reset | Limit is now 72 bytes: `len(password.encode()) > 72` |
| 3 | `backend/jobbot/pipeline.py` (`_run()`) | `summary` starts as `{}` and is never filled, so the end-of-run alert always shows 0 for Applied / Needs you / Failed / Skipped | The alert now shows real counts from the database (`db.counts`) |
| 4 | `backend/tests/test_contacts.py:122` | The `if __name__ == "__main__": unittest.main()` block sits above `class StricterFilterTest`, so those 5 tests don't run when the file is run on its own (they do run in the full suite) | Moved the block to the end of the file |
| 5 | `backend/jobbot/ai/scorer.py:97` (`score_jobs()`) | Takes `candidate_note` (your experience in one line) but never puts it in the prompt | It is now the first line of the message to the AI |
| 6 | `backend/jobbot/integrations/notify.py` (`ask_user()`) | Accepts `on_tick` but doesn't pass it to `_wait()`, so "Show browser" does nothing while a question waits (server-browser mode only) | `on_tick` was passed through (and on 4 Nov the whole prompt system was removed with the old agent) |
| 7 | `backend/jobbot/api/state.py` (`start_run()`) | The docstring says it returns False "if the browser is busy"; it really returns False when this account's run is already going | Docstring (and the matching scheduler comment) corrected |

---

## Part 3 — How to debug anything in this project

Follow these steps in order. Most bugs are found by step 3.

1. **Read the Activity log** on the Dashboard. Every `print()` in the backend lands there for your account
   (`core/runtime.py` → `Tee`). Lines start with a tag that names the file: `[llm]` → `ai/llm.py`, `[scorer]` →
   `ai/scorer.py`, `[outreach]` → `automation/outreach.py`, `[Chrome]` → the extension (via `routes/extension.py`),
   `[schedule]` → `api/scheduler.py`, `[replies]` → `ai/replies.py`, `[telegram]` → `integrations/telegram_questions.py`.
2. **Read the server log.** Locally: the terminal window `start.bat` opened. On the server:
   ```bash
   sudo docker compose logs --tail 200 app
   ```
   A Python error shows as a **traceback**: read it **from the bottom up**. The last line is the error; the lines above
   it show `File "...", line N, in function_name` — the bottom-most one inside `backend/jobbot/` is usually where to look.
3. **Read the application log of that job:** `storage/users/<id>/data/logs/<job_id>_<date>.json`. It has every step:
   what the extension sent, what the AI decided, what happened.
4. **Look at the data.** Open `storage/users/<id>/data/jobs.db` in *DB Browser for SQLite*: the `jobs` row has
   `status`, `reason`, `error`, `attempts`, `score`. The `questions`, `answers`, `contacts`, `outreach`, `llm_usage`
   tables explain most "why didn't it ...?" questions.
5. **Browser side:** press F12 → Console (red errors) and Network (which `/api/...` call failed, and its response).
6. **Extension side:** `chrome://extensions` → AutoApply → "service worker" link → Console. That is
   `extension/background.js`'s own log.
7. **Reproduce it in a test.** Copy the closest test in `backend/tests/` (the file names match the feature), change the
   input to the one that breaks, run
   ```bash
   cd backend
   ..\.venv\Scripts\python.exe -m unittest tests.test_filters -v
   ```
   Fix the code until it passes, then run everything with `..\.venv\Scripts\python.exe scripts\test_all.py`.
8. **Find who changed it.** `git log -L :function_name:path/to/file.py` shows every commit that touched one function.

---

## Part 4 — Every file and every function

How to read each entry:

- **What it does** — the file's job in plain words.
- **Used by / uses** — its neighbours, so you can follow a bug from one file to the next.
- **If something breaks here, you'd see** — the symptoms that point to this file.
- **The table** — every function and class, with its line number. Click the file name to open it, then `Ctrl+G` and type
  the line number.

Test files are listed at the end of this part with one line each (their function names say what they test).


### `backend/app.py`
**What it does:** The start button for the whole web app. It checks whether AutoApply is already running on the port (8000 by default); if so it just opens the browser tab. Otherwise it builds the FastAPI app, starts the uvicorn web server, and opens http://127.0.0.1:8000 in your browser after 1.5 seconds. HOST and PORT can be changed with environment variables (HOST=0.0.0.0 on a server).
**Used by / uses:** Run directly (`python app.py`, the Windows start-up shortcut uses `--no-browser`). Uses `jobbot/core/config.py`, `jobbot/core/runtime.py`, `jobbot/api/app.py`.
**If something breaks here, you'd see:** Double-clicking the app does nothing or the browser opens on "site can't be reached"; a second copy starts and fails with "address already in use"; when started hidden, no output appears anywhere (it should go to `server.log` in the app-data folder).

| Line | Function / class | What it does |
|---|---|---|
| 23 | `already_running()` | Tries to connect to 127.0.0.1 on PORT with a half-second timeout. Returns True if something is already listening there (another copy of AutoApply). |
| 29 | `main()` | Entry point. If already running, just opens the browser (unless `--no-browser`) and exits. If started without a console (pythonw), sends all output to `server.log`. Sets `runtime.server_mode = True`, wraps stdout in `runtime.Tee` so printed lines reach each user's log in the UI, creates the app with `create_app()`, schedules the browser to open, and runs uvicorn (with proxy headers trusted, for running behind a reverse proxy). |

### `backend/jobbot/__init__.py`
**What it does:** Marks `jobbot` as a Python package and holds the app's version number (`__version__ = "1.0.0"`). Nothing else runs here.
**Used by / uses:** Imported implicitly whenever any `jobbot.*` module is imported. Uses nothing.
**If something breaks here, you'd see:** Every import of `jobbot` fails with a syntax/import error, so neither the app nor the CLI starts.

| Line | Function / class | What it does |
|---|---|---|
| 2 | `__version__` (constant) | The version string of the app. |

### `backend/jobbot/__main__.py`
**What it does:** Lets you run the command-line tool with `python -m jobbot`. It just imports `main` from `cli.py` and calls it.
**Used by / uses:** Run by Python when you type `python -m jobbot ...`. Uses `jobbot/cli.py`.
**If something breaks here, you'd see:** `python -m jobbot report` (or other CLI commands) fails immediately; the web app is not affected.

| Line | Function / class | What it does |
|---|---|---|
| 1-3 | (module code) | Imports `cli.main` and runs it. |

### `backend/jobbot/ai/__init__.py`
**What it does:** Empty file that marks `jobbot/ai` as a package (the AI helpers: LLM calls, scoring, resume parsing, reply detection).
**Used by / uses:** Imported implicitly by `from jobbot.ai import ...`. Uses nothing.
**If something breaks here, you'd see:** Only if deleted or broken: every `from jobbot.ai import ...` fails.

| Line | Function / class | What it does |
|---|---|---|
| - | (empty) | No code. |

### `backend/jobbot/ai/answers.py`
**What it does:** Finds your saved answer to an application question even when a form words it a little differently. It first tries the strict database match; if that finds nothing, it asks the AI once whether the new question is exactly the same as one of your saved ones. If the AI says yes, the new wording is saved too, so next time no AI call is needed.
**Used by / uses:** Used by `automation/agent.py` and `automation/remote_agent.py` (form filling). Uses `ai/llm.py` and `core/db.py`.
**If something breaks here, you'd see:** The bot keeps asking you the same question again (on the Questions page) even though you already answered it in other words; or, in the opposite failure, a wrong saved answer is reused for a question that only looks similar.

| Line | Function / class | What it does |
|---|---|---|
| 10 | `MATCH_PROMPT` (constant) | The AI instructions: a match only counts if the saved question asks for exactly the same fact (different country, number, skill, etc. is not a match). Reply is `{"match": n or null}`. |
| 16 | `find()` | Takes a DB connection and a question. Returns the saved answer row from `db.find_answer` if there is a strict match. Otherwise sends up to 80 saved questions plus the new one to the AI (`purpose="form"`); if the AI names a valid number, saves the answer under the new wording, prints a log line, and returns the new row. Returns None if nothing is saved, the AI fails, or there is no match. |

### `backend/jobbot/ai/llm.py`
**What it does:** The single place every AI call goes through. It supports three providers: Gemini (default), Groq, and local Ollama. It enforces per-model limits (requests per minute and per day from settings), the site owner's daily AI limit per account, retries on errors or bad JSON, and switches to the next Gemini model (or to Groq) when one model's free daily quota runs out. It always returns the AI's reply parsed as JSON.
**Used by / uses:** Used by almost everything AI-related: `ai/answers.py`, `ai/prepare.py`, `ai/replies.py`, `ai/resume_parser.py`, `ai/resume_review.py`, `ai/scorer.py`, `pipeline.py`, `automation/agent.py`, `automation/remote_agent.py`, `automation/sites.py`, `automation/outreach.py`, and API routes (`run`, `setup`, `status`, `jobs`, `resumes`, `extension`, `readiness`). Uses `core/config.py`, `core/db.py`, `core/limits.py`, `core/runtime.py`.
**If something breaks here, you'd see:** Jobs never get a score, forms are not filled, and the log shows "[llm] ... rate limited" or "daily free quota used up"; "Gemini API key is not set (Setup page)"; the bot stops with "today's limit of N AI requests for this account is reached"; the AI usage numbers on the Dashboard are wrong.

| Line | Function / class | What it does |
|---|---|---|
| 31 | `LLMError` | General error for any AI call failure (missing key, unknown provider, too many failed attempts). |
| 35 | `QuotaExhausted` | Subclass of `LLMError`: the free daily quota of a model (or of all models) is used up. |
| 39 | `LimitReached` | Subclass of `QuotaExhausted`: the account's daily AI limit set by the site owner on the Admin page is used up. Never triggers a switch to another model. |
| 43 | `_RateLimited` | Internal exception raised when a provider answers "too many requests" (HTTP 429). |
| 44 | `_RateLimited.__init__()` | Stores the message, how many seconds to wait (`retry_after`, if the provider said) and whether it is a per-day limit (`daily`). |
| 50 | `provider()` | Returns the chosen provider name from the user's secrets (`LLM_PROVIDER`), lower-cased, default `"gemini"`. |
| 54 | `_llm_settings()` | Returns the `llm` section of settings.json, or an empty dict if settings cannot be loaded. |
| 61 | `models_for()` | Returns the ordered list of models to try for a purpose. Gemini: for `"form"` the fast scoring models first then the stronger agent models; otherwise `scoring_model`/`agent_model` (or env `GEMINI_MODEL`, default `gemini-flash-latest`) followed by the rest of `scoring_models`/`agent_models`. Groq and Ollama: one model each from env vars (`GROQ_MODEL`, `OLLAMA_MODEL`). |
| 79 | `model_for()` | Returns the first model in that list that is not marked exhausted and has not reached its daily request count today (read from the DB). Falls back to the last model. |
| 93 | `limits_for()` | Returns `{"rpm", "rpd"}` for a model: built-in default (8 per minute, 200 per day), overridden by `llm.default_limits`, then by `llm.limits[model]` in settings. |
| 98 | `_acquire()` | Called before every AI request (skipped for local Ollama). Raises `LimitReached` if the account hit the owner's daily AI limit, raises `QuotaExhausted` if this model hit its daily limit, then waits (in up to 3-second steps, checking the Stop button) until a slot in the per-minute window is free. Records the call in the DB. |
| 128 | `_retry_after()` | Pulls a "retry in N s" number out of a provider error message. Returns seconds or None. |
| 133 | `_parse_json()` | Turns the AI's text into JSON: strips ```json fences, and if parsing fails, tries again on the part from the first `{`/`[` to the last `}`/`]`. Raises `JSONDecodeError` if still not valid. |
| 148 | `_gemini()` | Calls Google Gemini with a system prompt, user text and an optional image (JPEG/PNG). Reuses one client per API key, asks for JSON output at temperature 0.2, and sets the "thinking level" from settings (default low). On 429 raises `_RateLimited`; if a model rejects the thinking setting, remembers that and retries without it. Raises `LLMError` if no key is set. Returns the reply text. |
| 180 | `_groq()` | Calls Groq's OpenAI-style chat endpoint (JSON mode, 120 s timeout) with the `GROQ_API_KEY`. Images are not sent. Raises `_RateLimited` on 429. Returns the reply text. |
| 202 | `_ollama()` | Calls a local Ollama server (`OLLAMA_URL`, default localhost:11434) in JSON mode with a 600 s timeout. Returns the reply text. |
| 218 | `_PROVIDERS` (constant) | Maps provider name to the function above. |
| 221 | `_call()` | Makes one AI request with up to 5 attempts. Each attempt calls `_acquire` first. Bad JSON: asks again with "Reply with JSON only". Rate limited per day: marks the model exhausted in the DB and raises `QuotaExhausted`. Rate limited per minute: waits and retries. Network errors: wait 10 s. Server errors (500-504, overloaded): wait 15 s. Stop button and `LLMError` pass straight through. Raises `LLMError` after 5 failures. |
| 258 | `ask_json()` | The public function everyone calls. Takes system prompt, user text, optional image, `purpose` (`"agent"` strong model, `"scoring"` cheap model, `"form"` fast first) and optional forced provider. Starts at the first model with quota left and walks down the chain on `QuotaExhausted` (but not on `LimitReached`). If all Gemini models are used up and a Groq key exists, switches to Groq. Otherwise raises `QuotaExhausted`. Returns parsed JSON. |
| 282 | `usage_summary()` | Returns today's AI usage per model for the UI: model, calls, daily and per-minute limits, and whether it is exhausted. |

### `backend/jobbot/ai/prepare.py`
**What it does:** Produces three kinds of AI help for one job, from the job description, the resume chosen for it, and your profile: (1) "prepare" - ready-to-paste "why this company" text, a short cover note, key points and possible gaps (for jobs you apply to on the company site), (2) "fit" - how well your resume matches, what is missing and keywords to add, (3) "interview" - company brief, likely questions with answer hints, and topics to revise. It also cleans the AI's reply into a fixed shape.
**Used by / uses:** Used by `api/routes/jobs.py` (the job details AI help buttons). Uses `ai/llm.py`, `ai/resume_parser.py`, `core/config.py`, `core/db.py`.
**If something breaks here, you'd see:** The "Prepare answers", "Resume fit" or "Interview prep" sections on a job's page stay empty or show an error; the text mentions facts from the wrong resume; interview questions are missing while other fields appear.

| Line | Function / class | What it does |
|---|---|---|
| 8 | `PREPARE_PROMPT` (constant) | AI instructions for why_company, cover_note (120-180 words), key_points and watch_out; only facts from resume/profile, saved answers may be used. |
| 18 | `FIT_PROMPT` (constant) | AI instructions for summary, matched, missing, keywords (ATS terms) and resume_tips; never suggest claiming experience you don't have. |
| 29 | `INTERVIEW_PROMPT` (constant) | AI instructions for company_brief, focus, 8-10 questions with answer hints, ask_them and brush_up. |
| 43 | `SHAPES` (constant) | For each kind of help, which fields are text and which are lists. |
| 48 | `clean()` | Takes the kind (`"prepare"`, `"fit"`, `"interview"`) and the raw AI reply. Returns a dict with exactly the expected fields: text fields trimmed (non-text becomes ""), list fields as lists of non-empty strings. For interview, also keeps only questions that are dicts with a question text. |
| 61 | `_context()` | Builds the text sent to the AI: job title/company/location and up to 5000 chars of description, up to 5000 chars of the job's resume text (from the resume index), and the profile as JSON (up to 3000 chars, fields starting with `_` left out). With `saved=True` it also adds up to 40 of your saved question answers from the DB. |
| 79 | `prepare()` | Asks the AI (strong "agent" model) for ready-to-paste application text for this job, including saved answers in the context. Returns the raw JSON reply. |
| 83 | `fit()` | Asks the AI for the resume-fit analysis of this job. Returns the raw JSON reply. |
| 87 | `interview()` | Asks the AI for interview preparation for this job. Returns the raw JSON reply. |

### `backend/jobbot/ai/replies.py`
**What it does:** Optional reply detection for the Tracker page (needs Gmail read access). It searches your Gmail only for emails that could be about your applications from the last 60 days (LinkedIn application updates, and mail from or naming a company you applied to), matches each email to your applications, asks the AI whether it is a reply, interview, offer, rejection or nothing, and moves the tracker card forward. Cards never move backwards, and every email is looked at only once.
**Used by / uses:** Used by `api/routes/tracker.py` (the "Check replies" button and status) and `api/scheduler.py` (the automatic daily check). Uses `ai/llm.py`, `core/config.py`, `core/db.py`, `integrations/gmail.py`, `integrations/notify.py`.
**If something breaks here, you'd see:** Tracker cards never move even though a company replied; a card jumps to the wrong job or wrong stage; the Tracker page shows "Reply detection needs Gmail read access"; the "last checked" time on the Tracker never updates.

| Line | Function / class | What it does |
|---|---|---|
| 17 | `LINKEDIN_SENDERS`, `ORDER`, `LOOKBACK_DAYS`, `GENERIC_DOMAINS` (constants) | LinkedIn's notification addresses; the stage order applied < replied < interview < rejected < offer; how far back to look (60 days); free-mail domains that never identify a company. |
| 24 | `PROMPT` (constant) | AI instructions: return `job_id` (one of the candidates or null), `stage` and a 15-word summary; automatic receipts and job alerts count as `none`. |
| 39 | `_domain()` | Returns the lower-case domain of an email address (with a leading `mail.` removed), or "". |
| 44 | `_norm()` | Normalises a company name for matching: lower-case, drops words like "pvt", "ltd", "technologies", "india", and punctuation. |
| 50 | `applications()` | Returns jobs you applied to in the last 60 days (from `db.tracked`), each with `domains` (company email domains known from saved contacts and sent outreach, free-mail domains excluded) and `key` (normalised company name). |
| 63 | `queries()` | Builds the Gmail search strings: one for LinkedIn senders, one per 15 company domains, and one per 10 quoted company names (excluding promotions/social), all limited to the last N days and excluding sent mail and chats. |
| 78 | `candidates()` | For one email, returns up to 6 applications it could be about: sender domain matches a company domain, or the normalised company name appears in the sender/subject/first 3000 chars of text. |
| 87 | `should_move()` | Returns True only if the new stage is a real stage (not "applied") and comes later in `ORDER` than the current one. |
| 94 | `_classify()` | Sends one email (sender, subject, date, first 1800 chars) and its candidate jobs to the AI with the cheap "scoring" model. Returns the reply dict (or {}). |
| 103 | `scan()` | Main entry. Raises `RuntimeError` if Gmail read access is missing. Collects the applications, runs the Gmail queries (skipping emails already scanned), sorts emails oldest first and handles up to `max_emails` (40). For each: if no candidate, records it as skipped; else classifies with the AI, records the result in the `reply_scans` table, and if `should_move` says so, sets the new stage with a dated note (source "email") and sends a notification. Calls `progress(done, total)` as it goes. Saves the "last checked" state and returns `{checked, moved, skipped}`. |
| 161 | `_state_file()` | Path to `reply_state.json` in the current user's data folder. |
| 165 | `mark_checked()` | Writes the last-checked time, how many cards moved and any error (max 200 chars) to the state file. |
| 171 | `_save_state()` | Calls `mark_checked` with the number of moved cards from a scan result. |
| 175 | `last_state()` | Reads the state file; returns {} if missing or broken. Shown on the Tracker page. |

### `backend/jobbot/ai/resume_parser.py`
**What it does:** Reads every resume (.docx, or .pdf) in the user's resumes folder, asks the AI for a short summary of each (target role, skills, keywords, suggested job titles, years of experience, highlights), and saves this in `resumes/index.json`, which scoring and form filling use. Contact details, education and experience found in a resume fill profile fields that are still empty (never overwriting). A new resume not yet in roles.json gets a disabled role with suggested titles, and you are alerted to review it.
**Used by / uses:** Used by `pipeline.py`, `ai/prepare.py`, `ai/resume_review.py`, `automation/outreach.py`, `cli.py`, and routes `resumes.py`, `contacts.py`, `extension.py`. Uses `core/config.py`, `ai/llm.py`, `integrations/notify.py`.
**If something breaks here, you'd see:** A newly uploaded resume never appears as a role on the Resumes page; jobs are scored against an empty or stale resume summary; the profile is not pre-filled from the resume; the log shows "could not summarise <file> yet".

| Line | Function / class | What it does |
|---|---|---|
| 17 | `index_path()` | Path of `index.json` inside the current user's resume folder. |
| 20 | `PARSE_PROMPT` (constant) | AI instructions for the resume summary JSON, including a `profile` block (name, phone, email, links, address, education, experience) copied only from what the resume states. |
| 40 | `PROFILE_FIELDS` (constant) | Maps resume fields to profile sections/keys (e.g. `email` goes to `personal.personal_email`, `city` to `address.city`). |
| 49 | `_blank()` | True if a profile value is None, empty, or still contains "TODO". |
| 53 | `_usable()` | True if a value from the AI is a real non-empty string and not a placeholder copied from the prompt ("e.g.", "full url", "yyyy"). |
| 57 | `merge_into_profile()` | Copies usable resume details into the profile fields that are blank. Education/experience lists are replaced only if every existing entry is blank, keeping the template's keys. Changes the profile dict in place; returns the list of fields filled. |
| 77 | `fill_profile_from()` | Takes a resume name and its parsed result; loads the profile, merges, and if anything was filled tidies and saves `profile.json` and prints what was filled. Does nothing if there is no profile block or the profile cannot be loaded. |
| 93 | `resume_text()` | Returns the plain text of a resume: for .docx it unzips `word/document.xml`, turns paragraph ends into new lines and strips XML tags; otherwise reads the PDF with pypdf. |
| 105 | `load_index()` | Returns the contents of `index.json`, or {} if it does not exist. |
| 111 | `build_index()` | For each resume file whose modified time changed (or all, with `force`), reads its text, asks the AI (cheap "scoring" model, first 12000 chars) for the summary, stores the time and first 6000 chars of text, fills the profile, and drops the profile block from the index. On AI failure, stores the error instead. Removes entries for deleted files, writes `index.json` if changed, registers new resumes, and returns the index. |
| 142 | `_register_new_resumes()` | For every resume no role uses yet, appends a disabled role (name from the file name, titles from the AI suggestions or role) to `roles.json` and sends an alert to review it on the Resumes page. |
| 165 | `print_index()` | Rebuilds the index from scratch and prints each resume's role, years, summary, skills and suggested titles. Used by the CLI and when the file is run directly. |

### `backend/jobbot/ai/resume_review.py`
**What it does:** The "Resume check" feature. It gives one resume an overall score (plus content, keywords and format scores), strengths, up to 5 fixes, rewrites of weak lines, and skills that your own best-matching jobs ask for but the resume does not mention. The AI judges the writing, while countable facts (contact details, length, lines with numbers, how many jobs mention a skill) are counted in Python. Rewrites are kept only if the original line really exists in the resume. Results are saved in `resumes/reviews.json` and reused until the resume file changes; the resume file itself is never edited.
**Used by / uses:** Used by `api/routes/resumes.py` (the Resumes page). Uses `ai/llm.py`, `ai/resume_parser.py`, `core/config.py`, `core/db.py`.
**If something breaks here, you'd see:** The Resumes page's check never finishes or shows "Too little text could be read from this resume"; the score stays the same after editing the resume (stale cache); "missing skills" lists skills the resume already has, or rewrites quote lines that are not in the resume.

| Line | Function / class | What it does |
|---|---|---|
| 16 | `REVIEW_PROMPT` (constant) | AI instructions: verdict, three 0-100 scores, strengths, up to 5 fixes, 3-4 rewrites copied exactly from the resume, and missing skills; never invent facts, use `[number]` as a placeholder. |
| 32 | `MAX_JOBS` (constant) | At most 30 matching jobs are compared. |
| 35 | `reviews_path()` | Path of `reviews.json` in the current user's resume folder. |
| 39 | `load_reviews()` | Returns all saved reviews, or {} if the file is missing or broken. |
| 46 | `saved()` | Returns the saved review of a resume only if the file still exists and its modified time matches the review; otherwise None (so a changed resume is reviewed again). |
| 55 | `_norm()` | Lower-cases text and replaces everything except letters, digits and `% + # .` with spaces. |
| 59 | `mentions()` | True if a skill name appears in a text as a whole word or phrase, ignoring case and punctuation. |
| 65 | `matching_jobs()` | Reads from the DB up to 30 scored jobs (with a description) that were matched to this resume, best score first. |
| 76 | `target_titles()` | Returns the job titles set for this resume's role in `roles.json`, or [] if none or unreadable. |
| 84 | `checks()` | Returns a list of pass/fail checks with labels: email, phone, LinkedIn link, length 250-900 words, at least 25% of lines contain a number; for PDFs also whether at least 100 words could be read. |
| 105 | `_find_line()` | Given a line the AI quoted, returns the matching original line from the resume (trimmed of bullets), skipping contact lines. Returns None for short lines or if the AI made the line up. |
| 118 | `review()` | Main entry. Raises `FileNotFoundError` if the resume is missing and `ValueError` if fewer than 40 words can be read. Sends target titles, the best 12 matching jobs (700 chars each) and the resume text (9000 chars) to the strong AI model. Keeps only verified rewrites, keeps missing skills that the resume really lacks and that matching jobs mention (with a job count, sorted), clamps scores to 0-100, blends the format score 50/50 with the checks, computes overall = 45% content + 35% keywords + 20% format. Saves to `reviews.json`, prints the score, returns the result. |
| 172 | `forget()` | Deletes the saved review of a resume (used when the resume is deleted or replaced). |

### `backend/jobbot/ai/scorer.py`
**What it does:** Decides which jobs are worth applying to. First it drops jobs cheaply in Python (unwanted title words, blocklisted companies, too many years of experience asked), then it sends the rest to the AI in batches of 5, which returns a 0-100 match score, the years required, the best resume to send and a one-line reason.
**Used by / uses:** Used by `pipeline.py` (search, and rescore). Uses `ai/llm.py`, `core/runtime.py`.
**If something breaks here, you'd see:** Jobs never get a score (stay waiting); every job uses the first resume; good jobs are dropped with "title contains ..." or "asks for N+ years"; senior jobs slip through for a fresher role; the log shows "[scorer] batch failed" or "[scorer] stopping: daily free quota used up".

| Line | Function / class | What it does |
|---|---|---|
| 7 | `BATCH_SIZE` (constant) | 5 jobs per AI call. |
| 9 | `SCORE_PROMPT` (constant) | AI scoring rules: how to read required years, score below 50 if more years than the candidate has or a wrong degree branch, fields of work are judged equally, pick exactly one resume. |
| 34 | `_YEARS`, `_YEARS_AFTER` (constants) | Regular expressions that find "3+ years of experience" and "Experience: 3 to 5 yrs" styles. |
| 46 | `min_years_mentioned()` | Returns the smallest years-of-experience number (under 25) found in a description, or None. |
| 54 | `load_blocklist()` | Reads the company blocklist file: lower-cased lines, skipping blanks and `#` comments. Returns [] if the file does not exist. |
| 63 | `SENIORITY_WORDS` (constant) | Words that mark senior titles ("senior", "lead", "manager", "ii", ...). |
| 67 | `prefilter()` | Takes title, company, role and blocklist. Returns a reason string if the title contains one of the role's excluded words (seniority words are ignored when the role allows 3+ years) or the company contains a blocklisted name; else None. No AI call. |
| 83 | `_YEARS_TITLE` (constant) | Regex for a years number in a job title ("5+ yrs"). |
| 86 | `years_filter()` | Finds the smallest years number from the title and description. Returns "asks for N+ years" if it is more than the role's `max_years`, else None. |
| 97 | `score_jobs()` | Takes the jobs, the resume index and the allowed resume file names. Builds a short summary of each allowed resume, then for each batch of 5 (checking the Stop button) sends the postings (4500 chars each) to the cheap "scoring" model. Stops all scoring on `QuotaExhausted`, skips a batch on other AI errors. If the AI picks a resume not allowed, uses the first allowed one. Returns `{job_id: result}`. `candidate_note` (your experience in one line) is the first line of each message, so the AI can judge seniority. |

### `backend/jobbot/cli.py`
**What it does:** The command-line version of the bot, run as `python -m jobbot <command>`: `check` (config status), `parse-resumes` (rebuild the resume index), `discover` (search and score without applying), `report [N]` (top N scored jobs), `rescore`, and `run` (the daily search and score). Applying is not done here: the Chrome extension does it.
**Used by / uses:** Run through `jobbot/__main__.py`. Uses `pipeline.py`, `core/config.py`, `core/db.py`, `ai/resume_parser.py`.
**If something breaks here, you'd see:** A CLI command fails with an argparse error or traceback; the web app is not affected.

| Line | Function / class | What it does |
|---|---|---|
| 16 | `cmd_report()` | Prints the status counts and the top N jobs (score, status, title, company, resume, URL, and the reason) from the DB. |
| 25 | `main()` | Parses the command-line arguments and runs the matching command: `config.print_report`, `resume_parser.print_index`, `pipeline.run(True, False, None)` for discover, `pipeline.rescore`, `cmd_report`, `pipeline.run(True, True)` for run, or `cmd_apply_url`. |

### `backend/jobbot/core/__init__.py`
**What it does:** Empty file that marks `jobbot/core` as a package (the basic building blocks: config, database, accounts, limits, runtime state).
**Used by / uses:** Imported implicitly by `from jobbot.core import ...`. Uses nothing.
**If something breaks here, you'd see:** Only if deleted or broken: every `from jobbot.core import ...` fails and nothing starts.

| Line | Function / class | What it does |
|---|---|---|
| - | (empty) | No code. |

### `backend/jobbot/core/accounts.py`
**What it does:** Stores user accounts and the 6-digit email codes used for sign-up and password reset. It uses SQLAlchemy with a local SQLite file (`accounts.db` in the app-data folder) or Postgres when `DATABASE_URL` is set (e.g. on Render). Passwords are hashed with bcrypt, codes are stored only as HMAC hashes and are rate limited. Each account gets its own workspace folder; the owner's account uses the original folders and cannot be deleted. It also holds `current_user`, the signed-in user for the current request.
**Used by / uses:** Used by `api/security.py` (sign-in sessions), `api/state.py`, `api/scheduler.py`, `core/community.py`, `integrations/mailer.py`, and routes `auth`, `admin`, `community`, `contacts`, `extension`, `jobs`, `questions`, `resumes`, `run`, `setup`, `status`, `tracker`; also `pipeline.py`. Uses `core/config.py`.
**If something breaks here, you'd see:** Nobody can sign in or sign up; "This code has expired" or "That code is not correct" for a code just received; "A code was just sent. Wait a minute"; a new user sees someone else's data or an empty workspace; the app crashes at start with a database error (e.g. bad `DATABASE_URL`).

| Line | Function / class | What it does |
|---|---|---|
| 22 | `CODE_TTL`, `CODE_MAX_ATTEMPTS`, `CODE_RESEND_AFTER`, `CODES_PER_HOUR` (constants) | Codes last 10 minutes, allow 5 wrong tries, can be re-sent after 60 seconds, at most 5 per hour per email. |
| 28 | `_now()` | Current time in UTC. |
| 32 | `_aware()` | Adds the UTC time zone to a datetime that has none (SQLite returns them without one). |
| 37 | `Base` | The SQLAlchemy base class every table here and in `community.py` builds on. |
| 41 | `User` | The `users` table: id, email (unique), name, password hash, Google account id, `is_owner`, `disabled` (set on the Admin page), `sessions_after` (sessions issued before this time are invalid, used for "sign out everywhere"), created and last-login times. |
| 54 | `User.workspace()` | Returns the user's data folder: the owner's workspace for the owner, `storage/users/<id>` for everyone else. |
| 58 | `User.public()` | Returns safe-to-show fields for the browser: id, email, name, is_owner, whether a password / Google is set, disabled. Never the hash. |
| 64 | `EmailCode` | The `email_codes` table: email, purpose (signup or reset), code hash, wrong attempts, used flag, created and expiry times. |
| 76 | `_database_url()` | Returns `DATABASE_URL` rewritten for the psycopg 3 driver (`postgres://` and `postgresql://` become `postgresql+psycopg://`), or a SQLite path to `accounts.db` in the app-data folder. |
| 92 | `engine()` | Creates the database engine once (thread-safe), creates missing tables, runs `_migrate`, and returns it. |
| 106 | `_migrate()` | Adds the `disabled` and `sessions_after` columns to `users` if an older database lacks them. |
| 115 | `session()` | Returns a new database session (objects stay usable after commit). |
| 121 | `current_user` (context variable) | The signed-in user of the current request, set by the auth middleware. |
| 124 | `owner_email()` | Returns the owner's email (lower-case): `OWNER_EMAIL` env var, else `APPLY_EMAIL` from the original root settings. |
| 132 | `normalize_email()` | Trims and lower-cases an email. |
| 136 | `hash_password()` | Returns a bcrypt hash (12 rounds) of a password. |
| 140 | `check_password()` | True if the password matches the stored hash; False for no hash or a broken hash. |
| 149 | `password_problem()` | Returns a message if the password is shorter than 8, longer than 72 bytes (bcrypt's limit; measured with `password.encode()`), or only digits / only letters; else None. |
| 159 | `get_user()` | Returns the user with this id, or None. |
| 164 | `find_by_email()` | Returns the user with this email (normalised), or None. |
| 169 | `create_user()` | Creates a user (marked owner if the email is the owner's), hashes the password if given, creates the workspace folder from templates (never overwriting files), and for non-owners saves the email as `APPLY_EMAIL` in their encrypted settings. Returns the user. |
| 186 | `update_user()` | Sets the given fields on a user, saves, and returns the updated user. |
| 196 | `all_users()` | Returns all users ordered by id (Admin page). |
| 201 | `delete_user()` | Deletes a user, their email codes and their workspace folder (only if it really is under the users folder). Raises `ValueError` for the owner. Does nothing if the user does not exist. |
| 219 | `_hash_code()` | Returns an HMAC-SHA256 of "email:code" using the secret key, so plain codes are never stored. |
| 223 | `_code_secret()` | Returns the 32-byte secret from `code.key` in the app-data folder, creating it the first time. |
| 231 | `CodeError` | Error with a user-facing message about a code (expired, wrong, too many). |
| 235 | `issue_code()` | Creates a random 6-digit code for an email and purpose. Raises `CodeError` if one of the same kind was sent under 60 s ago or 5 codes were sent in the last hour. Marks older codes of the same kind as used, stores the hash with a 10-minute expiry, and returns the plain code for emailing. |
| 255 | `check_code()` | Checks the newest unused code of that kind. Raises `CodeError` if expired/missing, after 5 wrong attempts, or if wrong (and counts the attempt). On success marks it used and returns True, so a code works only once. |

### `backend/jobbot/core/community.py`
**What it does:** The Community page's data: star ratings of the app, posts (achievement, experience, suggestion, issue), public replies, and "Helpful" votes. Unlike jobs and resumes, this is shared by all users, so it is stored in the accounts database. Authors are shown as first name plus last initial, never by email. The owner can hide posts or replies and mark issues/suggestions as planned or fixed; hidden posts are visible only to the owner and the author. There are daily limits (10 posts, 50 replies) for non-owners.
**Used by / uses:** Used by `api/routes/community.py`. Uses `core/accounts.py` (its database, `Base` and `User`).
**If something breaks here, you'd see:** The Community page is empty or errors; "You can add up to 10 posts a day"; an author's email appears instead of "Riya S."; hidden posts are still visible to others; the average rating is wrong.

| Line | Function / class | What it does |
|---|---|---|
| 16 | `KINDS`, `STATUSES`, `POST_MAX`, `REPLY_MAX`, `POSTS_PER_DAY`, `REPLIES_PER_DAY` (constants) | Allowed post kinds, allowed statuses ("", planned, fixed), max lengths (2000 / 1000 chars) and daily limits (10 / 50). |
| 22 | `_now()` | Current UTC time. |
| 26 | `Rating` | Table `community_ratings`: one star rating (1-5) per user, with the update time. |
| 33 | `Post` | Table `community_posts`: author, kind, body, status, hidden flag, created and edited times. |
| 45 | `Reply` | Table `community_replies`: the post it belongs to, author, body, hidden flag, created time. |
| 55 | `Vote` | Table `community_votes`: one row per (post, user) who marked it Helpful. |
| 61 | `CommunityError` | Error with a user-facing message (too short, too long, daily limit, etc.). |
| 68 | `_session()` | Creates the four community tables on first use, then returns an accounts database session. |
| 76 | `display_name()` | Returns "Riya S." style names: first name plus last initial, skipping any word that looks like an email, phone number or link. "Former user" for a deleted account, "AutoApply user" if no usable name. |
| 89 | `_clean()` | Trims a text and raises `CommunityError` if it is under 3 characters or over the limit. Returns the text. |
| 98 | `_iso()` | Returns a datetime as an ISO string in UTC, or None. |
| 102 | `_today_count()` | Counts how many posts or replies a user created in the last 24 hours. |
| 109 | `rate()` | Saves or updates a user's 1-5 star rating; raises `CommunityError` otherwise. |
| 121 | `rating_summary()` | Returns the average (1 decimal), count, the user's own rating and how many ratings each star value has. |
| 131 | `add_post()` | Checks the kind and text, enforces 10 posts a day (not for the owner), saves the post and returns its id. |
| 144 | `_own_post()` | Loads a post the user may change. Raises `LookupError` if missing or hidden from this user, `PermissionError` if the user is not the author (the owner is allowed when `owner_ok`). |
| 153 | `edit_post()` | Author only: replaces the post body and records the edit time. |
| 161 | `delete_post()` | Author or owner: deletes the post with all its votes and replies. |
| 170 | `add_reply()` | Adds a reply to a visible post, enforcing 50 replies a day (not for the owner). Returns the reply id. |
| 184 | `delete_reply()` | Deletes a reply if the user is its author or the owner; else `PermissionError`. |
| 195 | `toggle_vote()` | Adds or removes the user's Helpful vote on a post (not on their own post, not on hidden posts). Returns True if the vote is now on. |
| 214 | `set_status()` | Owner control: sets "", planned or fixed on an issue or suggestion post. |
| 227 | `set_hidden()` | Owner control: hides or unhides a post or reply (the model class is passed in). |
| 238 | `feed()` | Returns up to 300 posts, newest first (or by Helpful count with `sort="helpful"`), optionally of one kind. Non-owners see only visible posts and replies plus their own. Each post includes its helpful count, whether this user voted, the author's star rating, display name, a "team" flag for the owner, a "mine" flag, and its replies in time order. |

### `backend/jobbot/core/config.py`
**What it does:** The central place for folders and settings. Every user has a workspace folder (`storage/users/owner` for the owner, `storage/users/<id>` for others) holding `config/` (settings.json, roles.json, profile.json), `resumes/`, `data/` (job database) and logins. Code reads paths through this module (`config.CONFIG_DIR`, `RESUME_DIR`, `DATA_DIR`), which point at the workspace of whoever the current request or bot run belongs to. It also stores each user's API keys encrypted (`secrets.enc`), loads and checks roles, tidies the profile, and converts pay and notice period into every unit a form may ask for.
**Used by / uses:** Used by almost every backend file (app.py, all routes, pipeline, AI modules, automation, integrations, other core modules). Uses `core/db.py` (in `tidy_profile`) and `core/limits.py` (in `daily_cap`), the templates folder, and the `.env` file.
**If something breaks here, you'd see:** One user sees another user's resumes or jobs (wrong workspace); "missing .../settings.json" or "is not valid JSON" errors on many pages; "role X: resume Y not found" when starting a run; API keys saved on the Setup page are "not set" (e.g. after `SECRET_KEY` or `master.key` changes, the encrypted keys can no longer be read); forms get a wrong salary or notice period.

| Line | Function / class | What it does |
|---|---|---|
| 17 | `PROJECT`, `BACKEND`, `FRONTEND`, `STORAGE`, `APP_DATA`, `USERS_DIR`, `OWNER_WORKSPACE`, `ROOT`, `TEMPLATES` (constants) | Fixed folder paths. `STORAGE` can be moved with `JOBBOT_STORAGE` (a server's persistent disk). `APP_DATA` holds app-wide files (accounts DB, keys, Gmail app credentials). `ROOT` is the default workspace (the owner's) for the CLI and scheduled tasks. |
| 27 | `JOB_TYPES`, `WORK_TYPES` (constants) | Maps job types (internship, full_time, ...) and work types (onsite, remote, hybrid) to LinkedIn's filter codes. |
| 30 | `ENV_FILE` and `load_dotenv` | Loads app-wide settings and the owner's original keys from `.env` (path changeable with `JOBBOT_ENV_FILE`). |
| 40 | `WEB_ONLY`, `SERVER_MODE` (constants) | `JOBBOT_WEB_ONLY`: a hosted copy that serves the website and accounts only and never starts the bot. `JOBBOT_SERVER`: the Linux server version, where Chrome runs on a virtual screen shown in the site. |
| 46 | `_workspace` (context variable) | Which workspace the current request or bot thread uses; default `ROOT`. |
| 49 | `workspace()` | Returns the current workspace folder. |
| 53 | `set_workspace()` | Switches the current request/thread to a user's workspace; returns a token to undo it. |
| 59 | `using_workspace()` | A `with` block that switches to a workspace and switches back afterwards. |
| 67 | `__getattr__()` | Makes `config.CONFIG_DIR`, `config.RESUME_DIR` and `config.DATA_DIR` return the `config`, `resumes` and `data` folders of the current workspace. Any other unknown name raises `AttributeError`. |
| 79 | `_config_dir()` | The current workspace's `config` folder. |
| 83 | `_resume_dir()` | The current workspace's `resumes` folder. |
| 87 | `create_workspace()` | Creates `config`, `resumes` and `data` in a new workspace and copies profile.json, roles.json and settings.json from the templates, never overwriting existing files. |
| 99 | `USER_KEYS` (constant) | The per-user keys: APPLY_EMAIL, LLM_PROVIDER, GEMINI_API_KEY, GROQ_API_KEY, HUNTER_API_KEY, TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID. |
| 103 | `_fernet()` | Returns the encryption object. The key comes from `SECRET_KEY` (any passphrase is turned into a valid key), or from `master.key` in the app-data folder (created the first time). |
| 119 | `_secrets_file()` | Path of `secrets.enc` in the current workspace. |
| 123 | `_load_secrets()` | Decrypts and returns the current user's saved keys, or {} if there is no file. |
| 130 | `secret()` | Returns one key or setting for the current user. If not saved, the owner's workspace (and app-wide names not in `USER_KEYS`) fall back to the environment / `.env`; other users get the default. |
| 140 | `read_env()` | Returns all `USER_KEYS` values for the current user (for the Setup page on the server; never sent to the browser). |
| 145 | `set_env()` | Merges new values into the user's saved keys and writes them back encrypted. |
| 154 | `save_json()` | Writes a JSON file (e.g. profile.json) into the current user's config folder, pretty-printed. |
| 158 | `ConfigError` | Error for missing or invalid config files and roles. |
| 163 | `Location` | A search location: place name and allowed work types. |
| 169 | `Role` | One search role: name, resume file, job titles, job types, min/max years, locations, how recent postings must be (hours), title words to exclude, and an optional per-resume daily limit (0 = only the overall cap). |
| 182 | `Role.resume_path` | The full path of the role's resume in the current user's resumes folder. |
| 185 | `Role.linkedin_experience_codes()` | Turns job types and years into LinkedIn's experience filter codes: 1 internship, 2 entry level (min years 1 or less), 3 associate, 4 mid-senior (max years 5+). |
| 199 | `Role.linkedin_job_type_codes()` | Turns job types into LinkedIn's job type letters (I, F, C, P). |
| 203 | `_read_json()` | Reads a JSON file from the config folder. Raises `ConfigError` "missing ..." or "... is not valid JSON". |
| 213 | `load_settings()` | Returns settings.json. |
| 217 | `daily_cap()` | Returns how many applications the bot may send today: your own `daily_application_cap`, or the site owner's limit for your account if that is lower (0 there means no limit). |
| 228 | `PROFILE_REQUIRED` (constant) | The profile fields every application needs (name, phone, email, LinkedIn, city, country, main education, start date, relocation, work authorisation in India, notice period, current and expected salary), with labels. |
| 252 | `RETIRED_FIELDS` (constant) | Old profile fields (LeetCode count, ethnicity, veteran) that are now turned into saved answers. |
| 260 | `WORK_NUMBERS`, `PAY_CONFIRM_MARK` (constants) | Number-only pay and notice fields with defaults ("" means not filled yet, 0 is a real answer); the marker file that records the one-time "confirm these" step. |
| 272 | `_number()` | Returns the first number in a text (commas removed), or None. |
| 277 | `_old_pay_to_numbers()` | Converts old free-text fields (notice period, expected salary, stipend, current salary) into the numeric `WORK_NUMBERS`, fills missing ones with defaults, and once (using the marker file) clears old default zeros so the user confirms them. Returns True if anything changed. |
| 333 | `pay_facts()` | From the profile, returns pay and joining facts in every unit forms may ask: notice period in days/weeks/months, expected CTC in LPA/per year/per month (or "undisclosed" if the user entered 0), stipend per month/year, current pay per month/year/LPA (or a "no current salary" note), currency, negotiable, and days until the earliest start date. Only figures the user entered are included. |
| 374 | `_path_value()` | Reads a value from the profile by a path like `education[0].school`; returns None if any part is missing. |
| 387 | `profile_missing()` | Returns the labels of required profile fields that are empty or contain TODO. |
| 398 | `tidy_profile()` | Moves retired fields and old `skill_years` into saved answers in the DB (only if not already saved), converts old pay fields, and keeps `full_name` equal to first + middle + last name. Returns True if the profile changed. |
| 437 | `load_profile()` | Reads profile.json, tidies it, saves it back if it changed, and returns it. |
| 444 | `load_roles()` | Reads roles.json, merges each role with the `defaults` block, validates it, and returns `Role` objects (only enabled ones by default). Raises `ConfigError` for bad job/work types, no location, empty titles, min years > max years, or a resume that is not a plain file name in the resumes folder. Defaults: 0-1 years, posted within 168 hours. |
| 493 | `RESUME_EXTS` (constant) | Allowed resume extensions: .docx and .pdf. |
| 496 | `resume_files()` | Returns resumes in the resumes folder (creating it if needed), ignoring Word lock files (`~$...`); a PDF is included only when there is no .docx with the same name. |
| 504 | `unassigned_resumes()` | Returns resume files that no role in roles.json uses yet. |
| 511 | `profile_todos()` | Walks the whole profile and returns the paths of fields still containing "TODO" (keys starting with `_` skipped). |
| 528 | `missing_env()` | Returns which keys are still missing: APPLY_EMAIL, Telegram token and chat id, the key for the chosen AI provider, and the Gmail API `credentials.json` file. |
| 541 | `print_report()` | Prints the settings, each role (resume, titles, job types, years, locations, LinkedIn filter codes), resumes with no role, TODO profile fields, and missing keys/files. Used by `python -m jobbot check`. |

### `backend/jobbot/core/db.py`
**What it does:** Each user's own SQLite job database (`data/jobs.db` in their workspace). It defines the tables (jobs, saved answers, open questions, recruiter contacts, outreach messages, reply scans, notes about career sites, AI usage per model per day), adds newer columns to old databases, and provides small functions for everything the app reads or writes: job status and stage, daily application counts, the "Apply yourself" list, matching saved answers to questions, contacts and outreach, and AI call counts.
**Used by / uses:** Used by nearly every backend file: `pipeline.py`, `cli.py`, all AI modules, automation (`agent`, `remote_agent`, `sites`, `outreach`), `integrations/telegram_questions.py`, `core/config.py`, and routes (`contacts`, `extension`, `jobs`, `preferences`, `questions`, `resumes`, `status`, `tracker`). Uses `core/config.py` (for the current user's data folder).
**If something breaks here, you'd see:** Jobs, counts or badges on the Dashboard/Jobs page are wrong or empty; "database is locked" or "no such column" errors; the bot applies more than the daily limit or stops too early; the same question is asked again after you answered it; jobs stuck in "needs answer" after answering; the "Apply yourself" list is empty or too long; AI usage counts never reset.

| Line | Function / class | What it does |
|---|---|---|
| 9 | `db_path()` | Path of `jobs.db` in the current user's data folder. |
| 13 | `SCHEMA` (constant) | The CREATE TABLE statements: `jobs` (one row per job: url, title, company, score, resume, status, attempts, error, dates...), `answers`, `questions`, `contacts`, `outreach`, `reply_scans`, `llm_usage`. Job statuses: new, scored, filtered, duplicate, closed, applied, failed, needs_human, needs_answer, skipped (plus manual and reserve). |
| 109 | `connect()` | Creates the data folder if needed, opens the database (waits up to 30 s if locked), makes rows readable by column name, creates missing tables, runs `_migrate`, and returns the connection. |
| 118 | `_migrate()` | Adds newer columns to `jobs` (prepared, stage, stage_at, notes, stage_source, applied_by, listed_at, priority, found_in, fit, interview), `contacts` (auto_send, source_url) and `outreach` (gmail_thread, message_id, follow_up_of). Back-fills `listed_at` and `applied_by` for old rows, and once (user_version 1) moves Easy Apply jobs wrongly placed on "Apply yourself" back to the bot's list. |
| 148 | `_add_column()` | Runs ALTER TABLE ADD COLUMN, ignoring "duplicate column" when another request added it at the same moment. |
| 157 | `_now()` | Current local time as an ISO string (seconds). |
| 161 | `exists()` | True if a job with this id is already in the database. |
| 165 | `insert()` | Inserts a job with the given fields (sets created/updated times); does nothing if the id already exists. |
| 174 | `update()` | Updates fields of a job and the updated time. Setting status "applied" also sets `applied_at` now and `applied_by` to "bot" unless given. |
| 184 | `get()` | Returns one job row, or None. |
| 188 | `normalize_title()` | Lower-cases a title, drops bracketed parts, punctuation and words like remote/hybrid/india/intern/fresher, for duplicate checks. |
| 194 | `is_duplicate()` | True if another job (not filtered or closed) from the same company has the same normalised title (e.g. the same job posted in many cities). |
| 205 | `_by()` | Returns the SQL filter for who applied: "bot", "you", or none. |
| 209 | `applied_today()` | Counts applications made today; `by="bot"` counts only the bot's (what the daily limit uses), `by="you"` only yours. |
| 218 | `applied_total()` | Counts all applications ever (optionally by bot or you). |
| 222 | `applied_today_by_resume()` | Returns `{resume file: applications today}` (for per-resume daily limits). |
| 229 | `applied_by_resume()` | Returns `{resume file: applications ever}`. |
| 235 | `STAGES`, `RESPONDED` (constants) | Tracker stages (applied, replied, interview, offer, rejected) and which of them count as a response. |
| 239 | `set_stage()` | Moves a job to a tracker stage (stored as NULL for "applied"), records the time and the source ("you" from the Tracker page or "email" from reply detection), and optionally notes (max 2000 chars). Raises `ValueError` for an unknown stage. |
| 249 | `tracked()` | Returns every applied job, newest first, with its stage, notes, who applied, and whether a recruiter email was sent. |
| 258 | `reply_scanned()` | True if this Gmail message was already looked at. |
| 262 | `save_reply_scan()` | Records the result of looking at one email (ignored if already recorded). |
| 269 | `recent_replies()` | Returns the latest emails (default 20) that meant something (stage not "none"), with job title and company. |
| 276 | `list_site_jobs()` | Moves the best waiting company-site jobs onto the "Apply yourself" list (status "manual", `listed_at` now), at most `per_easy x daily_cap` per day (no limit when `per_easy` is 0). The rest become "reserve" (More matches). Returns counts listed today, added, reserve, and the target. |
| 297 | `resume_stats()` | From `tracked()` rows, returns per-resume totals (applied, responses, interviews, offers, rejected, emailed) and reply and interview rates in %, most-used resume first. |
| 315 | `to_apply()` | Returns the jobs the bot should apply to next: scored or failed jobs with score at least `min_score` and fewer than `max_attempts` attempts, or jobs marked "Apply now" (priority 1); Easy Apply only by default; never applied/closed/skipped/manual/reserve/needs_answer. Ordered: Apply now first, failed jobs behind fresh ones, then by score and newest. |
| 326 | `top()` | Returns the best-scored jobs (optionally of one status), up to `limit`. |
| 334 | `counts()` | Returns `{status: number of jobs}`. |
| 340 | `normalize_question()` | Lower-cases a question, removes `* : ? ( ) [ ]` and words like required/optional/please/kindly, and squeezes spaces. |
| 346 | `save_answer()` | Saves (or updates) your answer to a question. Also closes every open question that is the same in any wording and puts the jobs that stopped on it (status needs_answer) back to "scored" so they are tried again. |
| 368 | `_STOP` (constant) | Filler words ignored when comparing questions. |
| 373 | `_content_words()` | Returns the meaningful words of a normalised question. |
| 377 | `same_question()` | True when two questions ask the same thing: same meaningful words, or the same number of differing words where each differs only by spelling (80% similar) and none is a number. Strict on purpose. |
| 395 | `find_answer()` | Returns the saved answer row for a question: exact normalised match first, else the first `same_question` match (most-used first); None if not found. |
| 409 | `mark_answer_used()` | Adds 1 to a saved answer's use count. |
| 414 | `all_answers()` | Returns all saved answers, most used and most recent first. |
| 418 | `delete_answer()` | Deletes a saved answer by id. |
| 423 | `dismiss_question()` | You chose not to answer: closes the question in every wording (status dismissed), saves nothing, and sets the jobs waiting on it to "skipped". Returns how many jobs were skipped. |
| 446 | `open_question()` | Records a new question the bot could not answer (with options, job and company) unless the same wording is already open. Returns the question id. |
| 459 | `open_questions()` | Returns the questions still waiting for an answer, oldest first. Closes any that now have a saved answer; with `distinct`, lists the same question only once (Questions page and its badge). |
| 477 | `TO_APPLY` (constant) | Statuses counted by the Jobs badge: scored, manual, needs_answer, needs_human, failed. |
| 480 | `to_apply_count()` | Counts jobs in those statuses. |
| 487 | `save_contact()` | Saves a recruiter/HR contact found for a job (ignored if the same job, kind and value already exist). |
| 495 | `contacts_for()` | Returns the contacts found for one job. |
| 499 | `jobs_with_contacts()` | Returns jobs that have at least one contact, most recent first (up to 200). |
| 508 | `log_outreach()` | Records a message sent (or failed/skipped/ready) to a recruiter. Returns its id. |
| 517 | `outreach_sent_today()` | Counts outreach messages sent today. |
| 522 | `already_contacted()` | True if this recipient was already emailed for this job, or a WhatsApp message is ready for them. |
| 528 | `all_outreach()` | Returns the latest outreach records (up to 200). |
| 534 | `llm_calls_today()` | Returns `(calls today, exhausted?)` for one AI model. |
| 540 | `llm_record()` | Adds one call for a model today, or (with `exhausted=True`) marks the model used up for today. |
| 551 | `llm_calls_total_today()` | Total AI calls this account made today across all models (checked against the owner's limit). |
| 556 | `llm_usage_today()` | Returns today's usage rows for all models (for the UI). |

### `backend/jobbot/core/limits.py`
**What it does:** Stores the daily limits the site owner sets on the Admin page: how many AI calls and how many applications each account may make per day (0 means no limit). There is one default for everyone, and an account can have its own value instead. The file (`limits.json`) lives in the app-wide data folder, not in a user's workspace, so no user can change their own limit. The owner's account is never limited.
**Used by / uses:** Used by `api/routes/admin.py` (set and show limits), `ai/llm.py` (AI call limit), `core/config.py` (`daily_cap`), `api/routes/extension.py`. Uses `core/config.py`.
**If something breaks here, you'd see:** A user hits "today's limit of N AI requests ... (set by the site owner)" unexpectedly or never hits it; the bot applies more or fewer jobs than the Admin page shows; limits set on the Admin page do not stick (a broken `limits.json` silently means no limits).

| Line | Function / class | What it does |
|---|---|---|
| 11 | `KINDS` (constant) | The two kinds of limit: `ai_calls` and `applications`. |
| 15 | `_file()` | Path of `limits.json` in the app-data folder. |
| 19 | `load()` | Reads the file and returns `{"default": {kind: n}, "users": {"<id>": {kind: n}}}` with values cleaned to non-negative integers. A missing or damaged file returns all zeros (no limits). |
| 31 | `_save()` | Writes the data safely: to a `.tmp` file first, then renames it over the real file. |
| 39 | `set_default()` | Updates the default limits for the kinds given (thread-safe) and saves. |
| 46 | `set_user()` | Sets an account's own limits; a value of None removes it so the account goes back to the default. Removes the account entry when nothing is left. |
| 62 | `for_user()` | Returns the limits in force for one account: the default overridden by its own values. |
| 68 | `current()` | Returns the limits for the account whose workspace is in use. The owner's workspace (or any folder not named by a numeric id) gets all zeros, i.e. no limits. |

### `backend/jobbot/core/linkedin_notice.py`
**What it does:** Remembers that LinkedIn needs signing in again (the Chrome extension found Chrome signed out), so the Dashboard/Setup page can keep showing a warning until the user signs in. It is a tiny JSON file (`config/linkedin_signin.json`) in the user's workspace.
**Used by / uses:** Used by `api/routes/extension.py` (sets and clears it) and `api/routes/setup.py` (reads it for the status). Uses `core/config.py`.
**If something breaks here, you'd see:** The "Chrome is not signed in to LinkedIn" warning never appears even though runs fail, or it stays on screen after you signed in.

| Line | Function / class | What it does |
|---|---|---|
| 8 | `_file()` | Path of `linkedin_signin.json` in the current workspace's config folder. |
| 12 | `need()` | Saves the reason sign-in is needed and the time. |
| 18 | `clear()` | Deletes the file (sign-in is fine again). |
| 22 | `reason()` | Returns the saved reason, or "" if there is none or the file is unreadable. |

### `backend/jobbot/core/places.py`
**What it does:** Decides whether an older job's location still fits the places a resume searches (for example after "Worldwide" was removed from a role). There is no fixed list of countries or cities: what each place looks like is learned from the locations of jobs LinkedIn returned for it. A job fits when its location shares a word with those, or names the place itself; a place nothing is known about keeps every job.
**Used by / uses:** Used by `pipeline.py` (and `api/routes/resumes.py`). Uses `automation/linkedin.py` (the `WORLDWIDE` names).
**If something breaks here, you'd see:** After removing a location from a role, old jobs from that location stay in the lists; or valid jobs disappear from the lists after a location change.

| Line | Function / class | What it does |
|---|---|---|
| 14 | `GENERIC` (constant) | Words that say nothing about where a place is ("area", "greater", "remote", "north", ...). |
| 19 | `words()` | Returns the meaningful lower-case words (longer than 2 letters, not generic) of a location. |
| 23 | `learn()` | From (place searched, job location) pairs of jobs already seen, returns `{place: set of location words}`, ignoring worldwide searches. |
| 32 | `fits()` | True if a job location fits any of the given places: the location has no words, a place is worldwide or named in the location, nothing is known yet about a place, or the location shares a word with what is known about it. Otherwise False. |

### `backend/jobbot/core/profile_sync.py`
**What it does:** When you answer an application question that matches a profile field (notice period, expected CTC, current salary, start date, relocation, work authorisation, GitHub/portfolio/LinkedIn URL, city, ...), the answer is converted into that field's format and saved in your profile, so later forms can use it. Only empty fields are filled, never anything you typed yourself. A question that does not clearly match a field, or an answer that cannot be read, changes nothing.
**Used by / uses:** Used by `api/routes/questions.py` (answering on the Questions page), `automation/agent.py` (answers given during a run), `integrations/telegram_questions.py` (answers sent via Telegram). Uses `core/config.py`.
**If something breaks here, you'd see:** You answer "notice period: 30 days" on the Questions page but the Profile page still shows it empty and the bot asks again on the next form; or a profile field gets a wrongly converted value (e.g. salary in the wrong unit).

| Line | Function / class | What it does |
|---|---|---|
| 13 | `YES`, `NO`, `MONTHS` (constants) | Words that count as yes or no, and month abbreviations to numbers. |
| 18 | `_yes_no()` | Turns an answer into "Yes", "No", or None if it is neither. |
| 27 | `_numbers()` | Returns all numbers in a text (commas removed) as floats. |
| 31 | `_days()` | Turns a notice-period answer into days: "immediate"/"asap"/"now" is 0, "2 weeks" is 14, "1 month" is 30, a single number up to 180 is taken as days; else None. |
| 42 | `_lpa_range()` | Turns an expected-pay answer into (min, max) lakhs per year: numbers with "LPA"/"lakh" or all under 200 are taken as lakhs, "per month" amounts are multiplied by 12, other amounts are divided by 100000. None if no number or zero. |
| 58 | `_per_month()` | Turns a pay answer into a monthly amount: LPA/lakh converted, yearly amounts (or 300000 and above) divided by 12, else the number itself. |
| 72 | `_date()` | Turns a start-date answer into YYYY-MM-DD: "immediate"/"asap" is today; tries several date formats; "December 2026" becomes 1 December 2026; else None. |
| 87 | `_empty()` | True if a profile value is None, "", 0, or contains "TODO". |
| 92 | `_rules()` | Returns the list of (question test, label, converter) rules. Its inner helpers `wp_set` (fill work_preferences fields only if all are empty) and `set_in` (fill one section/key only if empty) do the actual writing. Rules cover: notice period (only if more than 0 days), expected stipend, expected CTC, current salary/stipend, earliest start date, relocation, authorised to work in India, willing to take assessments, how did you hear about us (60 chars max), GitHub, portfolio, LinkedIn URL, and current city (first part before a comma, no digits). |
| 144 | `fill_from_answer()` | Takes a question and your answer. Ignores empty answers and "skip"/"ok". Loads the profile, finds the first rule whose question test matches (one question fills at most one field), converts the answer and fills the field if it is empty; any error is ignored. Saves profile.json if something was filled and returns the labels filled. |

### `backend/jobbot/core/runtime.py`
**What it does:** In-memory state shared between the bot's background threads and the web pages: each user's Stop switch and each user's live Activity log (the last 800 printed lines). Everything is tagged with the user it belongs to (`current_owner`), so each signed-in user sees only their own log. Nothing here is saved to disk; it resets when the app restarts.
**Used by / uses:** Used by `app.py` (installs `Tee`), `pipeline.py`, `ai/llm.py`, `ai/scorer.py`, `api/state.py`, routes `run` (Stop), `status` (log), `contacts`, `admin`, `extension`, and the automation modules (via `check_stop`/`wait`). Uses nothing from the project.
**If something breaks here, you'd see:** Pressing Stop does nothing (or stops another user's run); the Dashboard's Activity log stays empty or shows another user's lines.

| Line | Function / class | What it does |
|---|---|---|
| 11 | `_stops` (module state) | One Stop event per user id. |
| 13 | `current_owner`, `in_run` (context variables) | The user id the current code runs for (0 = console/system), and whether it is inside a run that Stop can end. |
| 15 | `_logs` (module state) | Each user's last 800 log lines. |
| 18 | `StopRequested` | Raised to end a run when Stop is pressed. It is a `BaseException` so ordinary `except Exception` blocks do not swallow it. |
| 22 | `stop_for()` | Returns the Stop switch (a threading Event) of one user, so several users' runs can be stopped separately. |
| 27 | `check_stop()` | Inside a run, raises `StopRequested` if this user's Stop switch is set. Called in loops throughout the bot. |
| 32 | `wait()` | Sleeps for N seconds; inside a run it wakes up at once and raises `StopRequested` if Stop is pressed. |
| 40 | `log_for()` | Returns a copy of one user's log lines (shown on the Dashboard). |
| 44 | `Tee` | Wraps stdout so everything printed is still written to the console and also stored, line by line with a time stamp, in the current user's log. |
| 47 | `Tee.__init__()` | Stores the real output stream and a per-user buffer for unfinished lines. |
| 51 | `Tee.write()` | Writes to the real stream (errors ignored), then splits the text into complete lines and appends each to the current user's log; keeps the unfinished part for next time. |
| 64 | `Tee.flush()` | Flushes the real stream, ignoring errors. |
| 70 | `Tee.__getattr__()` | Passes any other attribute (e.g. `encoding`) through to the real stream. |

### `backend/jobbot/core/safekeep.py`
**What it does:** Keeps the SQLite databases safe. Once a day it copies the accounts database and every user's job database into `app/backups` (keeping 7 days). It also repairs a database whose first 24 bytes (the fixed SQLite header) were overwritten, which happened once when a network message was written into the file: the header is rebuilt from the file size and page count, or else the file is restored from the newest good daily copy. The damaged file is always kept beside it.
**Used by / uses:** Used by `api/app.py` (runs at start-up, before anything opens the databases) and `api/scheduler.py` (daily). Uses `core/config.py`.
**If something breaks here, you'd see:** "file is not a database" errors on sign-in or on every page (a damaged header not repaired); the `backups` folder has no recent copies; log lines starting with `[safekeep]` saying a database was rebuilt, restored, or "damaged and no good copy found".

| Line | Function / class | What it does |
|---|---|---|
| 16 | `MAGIC`, `KEEP_DAYS` (constants) | The 16 bytes every SQLite file starts with; how many daily copies to keep (7). |
| 20 | `databases()` | Returns the accounts database and every user's `data/jobs.db` that exist. |
| 28 | `_readable()` | Opens a database read-only and returns True if SQLite's integrity check says "ok". |
| 36 | `_fixed_header()` | Rebuilds the 24 header bytes from the page count stored in the file and the file size. Returns None if they do not give a valid page size (512 to 65536). Uses WAL version numbers if a `-wal` file exists. |
| 47 | `_backups()` | Returns the existing daily copies of a database, oldest first. |
| 52 | `_label()` | Name used for backup files: "accounts" or "jobs-<workspace folder>". |
| 56 | `repair()` | If the file does not start with the SQLite magic bytes (and is at least 100 bytes), keeps a `.damaged-<time>` copy, tries a rebuilt header on a trial copy and uses it if readable, else restores the newest readable backup. Returns a description of what was done, or "" if the file was fine. |
| 78 | `backup()` | Makes today's copy of a database (once a day, only if the database is readable, using SQLite's backup API) and deletes copies older than the last 7. Returns the copy's path, or None if skipped. |
| 92 | `check_all()` | Runs `repair` and `backup` on every database, printing `[safekeep]` notes. Never raises, so it cannot stop the app from starting. |


### `backend/jobbot/api/__init__.py`
**What it does:** An empty file. It only marks `backend/jobbot/api` as a Python package so other files can write `from jobbot.api import ...`.
**Used by / uses:** Imported implicitly whenever anything imports from `jobbot.api`; uses nothing.
**If something breaks here, you'd see:** Only if it were deleted: `ModuleNotFoundError: No module named 'jobbot.api'` when the server starts.

(No functions or classes.)

### `backend/jobbot/api/app.py`
**What it does:** Builds the FastAPI web application. It plugs in every API router (auth, jobs, setup, and so on), serves the public HTML pages (sign-in, docs, about, privacy, terms) and the signed-in app page, and serves the rest of the `frontend/` folder as static files. It also adds the auth and security-header middleware, runs the database safety check, and starts the background scheduler.
**Used by / uses:** Called by the server start-up code (whatever runs uvicorn with `create_app`). Uses `api/scheduler.py`, `core/config.py`, `core/safekeep.py`, every module in `api/routes/`, `api/headers.py`, `api/security.py`.
**If something breaks here, you'd see:** The server does not start at all; a whole section of the API returns 404 (its router was not included); UI changes need a hard refresh to show up (cache header missing); scheduled runs never happen (scheduler not started).

| Line | Function / class | What it does |
|---|---|---|
| 16 | `UIFiles` | A version of FastAPI's static-file server for the `frontend/` folder that tells the browser to re-check files on every load. |
| 19 | `UIFiles.get_response()` | Serves one static file. If the address starts with `/api/` it raises a JSON 404 instead of showing the HTML 404 page, so a mistyped API call stays an API error. Adds `Cache-Control: no-cache` to every file so UI updates show without a hard refresh. |
| 27 | `_page()` | Takes an HTML file name and returns a small route function that serves that file from `frontend/` with `no-cache`. Used for `/login`, `/signup`, `/forgot`, `/docs`, `/about`, `/privacy`, `/terms` and `/app`. |
| 33 | `create_app()` | Creates the FastAPI app (with the built-in Swagger docs turned off), includes all 15 routers, adds the page routes, mounts `frontend/` at `/`, adds `AuthMiddleware` and `SecurityHeadersMiddleware`, runs `safekeep.check_all()` before any database is opened, starts the scheduler, and returns the app. |

### `backend/jobbot/api/headers.py`
**What it does:** Adds browser security headers to every HTTP response: no embedding the site in frames, no MIME-type guessing, a strict referrer policy, no camera/microphone/location/payment access, and a Content Security Policy that only allows scripts, styles and fonts from this site plus jsDelivr and Google Fonts. When the site runs on https it also adds HSTS.
**Used by / uses:** Used by `api/app.py` (added as middleware). Uses nothing else in the project; reads the `PUBLIC_URL` environment variable.
**If something breaks here, you'd see:** A script or font from a new CDN is blocked and the browser console shows "Refused to load ... because it violates the Content Security Policy"; the Google sign-in form post is blocked if `accounts.google.com` is removed from `form-action`; security scanners report missing headers.

| Line | Function / class | What it does |
|---|---|---|
| 5 | `CSP` (constant) | The Content Security Policy text: which sources may supply scripts, styles, fonts, images and network connections, plus `frame-ancestors 'none'` and `form-action` allowing Google sign-in. Edit this if a new external resource is blocked. |
| 14 | `security_headers()` | Returns the list of header name/value pairs to add (frame, nosniff, referrer, permissions, CSP). Adds `strict-transport-security` only when `PUBLIC_URL` starts with `https://`. |
| 27 | `SecurityHeadersMiddleware` | A low-level (ASGI) middleware class that wraps the whole app and adds the security headers to each response. |
| 28 | `SecurityHeadersMiddleware.__init__()` | Stores the wrapped app. |
| 31 | `SecurityHeadersMiddleware.__call__()` | For HTTP requests only (WebSockets pass straight through), intercepts the response start message and appends each security header unless the route already set a header with that name. |

### `backend/jobbot/api/readiness.py`
**What it does:** Answers "is this account ready for the bot to run?". It checks, in the order a new user sets things up, that an AI key is saved, a resume is uploaded, at least one resume is switched on for roles, the Chrome extension is connected (for Easy Apply) and the required profile fields are filled. It returns the first problem as a message, or nothing if all is fine.
**Used by / uses:** Called before Start (`api/routes/run.py`, `api/state.py`) and before scheduled runs (`api/scheduler.py`). Uses `ai/llm.py`, `core/config.py`, and `api/routes/extension.py` (`connected`).
**If something breaks here, you'd see:** Start refuses with a "... on the Setup page first" message even though setup is complete; or a run starts and fails halfway because a missing key or resume was not caught.

| Line | Function / class | What it does |
|---|---|---|
| 7 | `first_problem()` | Takes a mode (`"run"`, `"apply"` or `"discover"`) and returns a plain-English message about the first thing to fix, or `None`. Checks the Gemini/Groq key for the chosen AI provider, uploaded resumes, valid roles config with at least one resume switched on, the Chrome extension (only in `"apply"` mode), and required profile fields (skipped in `"discover"` mode). |

### `backend/jobbot/api/routes/__init__.py`
**What it does:** An empty file that marks `api/routes` as a Python package so `api/app.py` can import the route modules from it.
**Used by / uses:** Imported implicitly by `api/app.py` and other files importing `jobbot.api.routes.*`; uses nothing.
**If something breaks here, you'd see:** Only if deleted: import errors for `jobbot.api.routes` at start-up.

(No functions or classes.)

### `backend/jobbot/api/routes/admin.py`
**What it does:** The API behind the owner-only Admin page. It lists every account with its activity counts (jobs found, applications, emails, AI calls per day), yes/no setup flags, extension status and daily limits, and lets the owner set daily limits, disable, stop or delete accounts. It never returns other users' keys, passwords, resumes or inbox contents, only counts and yes/no flags.
**Used by / uses:** Called by the Admin page in the frontend. Uses `core/accounts.py`, `core/config.py`, `core/limits.py`, `core/runtime.py`, `api/state.py`, `api/routes/extension.py`, `integrations/gmail.py`.
**If something breaks here, you'd see:** Admin page shows "Only the site owner can open the Admin page." for the owner; activity counts show 0 for an account that has applied; Disable or Delete does not stop a running bot; deleting returns "Their bot was running and is stopping now".

| Line | Function / class | What it does |
|---|---|---|
| 17 | `require_owner()` | A dependency applied to every route in this file: reads the signed-in user and raises 403 unless that user is the site owner. Returns the user. |
| 24 | `router` (constant) | The router for all `/api/admin/...` routes, with `require_owner` attached. |
| 27 | `_activity()` | Takes an account's workspace folder and opens its `data/jobs.db` read-only (never creates it). Returns counts of jobs found, applied (total, by bot, today), emails sent, last applied time, and a 7-day list of AI calls and bot applications per day. Returns all zeros if the database is missing or unreadable, and handles older databases without the `outreach` or `llm_usage` tables. |
| 65 | `_setup()` | Takes a workspace and the extension status and returns yes/no flags: AI key saved (or Ollama in use), Gmail able to send, extension key present and the extension has checked in at least once, Hunter key saved. Never returns the values themselves. |
| 77 | `_iso()` | Turns a datetime into a timezone-aware ISO text string, or `None` if empty. |
| 81 | `_row()` | Builds one account's row for the Admin table: id, email, name, sign-in type (Google/password), created and last-login dates, "last active" (latest of sign-in, application, extension check-in), whether it is running (server search or extension applying), extension info (last seen, version, outdated), activity, setup flags and daily limits (none for the owner). |
| 112 | `list_users()` | `GET /api/admin/users` — returns every account's row, totals (users, active in last 7 days, running, applied, applied today, emails sent) and the default daily limits. |
| 127 | `Limits` | Request body for limits: `ai_calls` (0 to 100000) and `applications` (0 to 1000), each optional. |
| 133 | `set_default_limits()` | `PUT /api/admin/limits` — saves the default daily limits for every account without its own (0 means no limit) and returns the new defaults. |
| 140 | `set_user_limits()` | `PUT /api/admin/users/{user_id}/limits` — saves one account's own daily limits; a null value goes back to the default. Returns the limits now in force for that account. Refuses the owner's account. |
| 147 | `_target()` | Looks up an account by id; raises 404 if it does not exist and 400 if it is the owner's account (the owner cannot be changed here). |
| 156 | `_stop()` | Stops one account's bot: sets its stop flag if a server run is going, and asks its Chrome extension to stop applying. |
| 163 | `Disable` | Request body: `disabled` true/false. |
| 168 | `set_disabled()` | `POST /api/admin/users/{user_id}/disable` — disables or re-enables an account; when disabling, first stops its bot. |
| 177 | `stop_user()` | `POST /api/admin/users/{user_id}/stop` — stops one account's run and extension (works for any existing account). |
| 186 | `remove_user()` | `DELETE /api/admin/users/{user_id}` — deletes an account. If its bot is running, it stops it and returns 409 asking to try again in a few seconds. Also clears that id's own limits so a reused id starts on the defaults. |

### `backend/jobbot/api/routes/auth.py`
**What it does:** All the sign-in routes under `/api/auth`. It handles sign-up with an emailed code plus a password, normal sign-in with a "keep me signed in" option, password reset by emailed code, Google sign-in (OpenID Connect), sign-out, and small "am I signed in / who am I" checks. It limits how many code emails one network can request and how many wrong passwords can be tried.
**Used by / uses:** Called by `frontend/auth.html` (sign-in, sign-up, forgot pages) and by the app page for `/me`. Uses `core/accounts.py`, `integrations/mailer.py`, `api/security.py`, and Google's token endpoint and `google.oauth2.id_token`.
**If something breaks here, you'd see:** Sign-up says "Could not send the code" or 503 (mail not configured); sign-in always says "Email or password is not correct."; "Too many attempts. Wait 15 minutes"; Google sign-in returns to `/login?error=google_state` or `google_token`; the user is signed in but bounced back to the sign-in page (cookie not set).

| Line | Function / class | What it does |
|---|---|---|
| 21 | `_public_url()` | Returns the site's public address from `PUBLIC_URL` (default `http://127.0.0.1:8000`), without a trailing slash. Used to build the Google callback address. |
| 25 | `_google_ready()` | True when both `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are set, i.e. Google sign-in is available. |
| 32 | `_signed_in()` | Finishes a sign-in: refuses disabled accounts (403), records the last-login time, and returns a JSON response with the user's public info and the session cookie set (remembered for 30 days or just this browser session). |
| 41 | `_valid_email()` | Normalises an email and raises 400 "Enter a valid email address." if it has no `@`, no dot in the domain, or is over 254 characters. |
| 49 | `auth_config()` | `GET /api/auth/config` — tells the sign-in page whether Google sign-in is available and the app's name. |
| 54 | `status()` | `GET /api/auth/status` — returns `{"signed_in": true/false}` for the public pages; never errors. |
| 60 | `me()` | `GET /api/auth/me` — returns the signed-in user's public info, or 401 "Please sign in.". |
| 67 | `SignupStart` | Request body: `email` and optional `name`. |
| 75 | `_limit_code_emails()` | Allows at most 10 code emails per visitor IP per hour (`CODE_EMAILS_PER_HOUR`); raises 429 otherwise and records this request. |
| 84 | `signup_start()` | `POST /api/auth/signup/start` — checks the email, refuses (409) if a password account already exists, applies the code-email limit, creates a sign-up code and emails it. Returns 429 if a code was just sent, 503 if mail is not configured or sending failed. |
| 102 | `SignupVerify` | Request body: `email`, `code`, `name`, `password`. |
| 110 | `signup_verify()` | `POST /api/auth/signup/verify` — checks password strength and the emailed code, then creates the account (or adds a password to an existing Google-only account), and signs the user in. 409 if a password account already exists. |
| 130 | `Login` | Request body: `email`, `password`, `remember` (default true). |
| 137 | `login()` | `POST /api/auth/login` — refuses with 429 after too many failures for that email+IP or that IP. Checks the password; on failure records it and returns 401 (or 400 "uses Google sign-in" for Google-only accounts). On success signs in. |
| 153 | `logout()` | `POST /api/auth/logout` — clears the session cookie. |
| 159 | `ResetStart` | Request body: `email`. |
| 164 | `reset_start()` | `POST /api/auth/reset/start` — applies the code-email limit and, if an account exists, emails a reset code. Always answers `{"ok": true}` so nobody can find out which emails have accounts; send errors are only printed to the log. |
| 178 | `ResetVerify` | Request body: `email`, `code`, `password`. |
| 185 | `reset_verify()` | `POST /api/auth/reset/verify` — checks password strength and the code, saves the new password, sets `sessions_after` to now so every older session (other devices, stolen cookies) stops working, and signs the user in. |
| 207 | `google_start()` | `GET /api/auth/google/start` — 404 if Google is not set up. Otherwise makes a random `state`, stores it in a 10-minute signed cookie `jb_oauth_state`, and redirects to Google's account chooser. |
| 220 | `google_callback()` | `GET /api/auth/google/callback` — Google sends the user back here. Checks the state cookie, swaps the code for tokens, verifies the ID token and that the email is verified, finds the user by Google id or email (creating one or linking Google if needed), refuses disabled accounts, sets the session cookie and redirects to `/app`. Any failure redirects to `/login?error=...` (`google_cancelled`, `google_state`, `google_token`, `google_verify`, `google_unverified`, `disabled`). |

### `backend/jobbot/api/routes/community.py`
**What it does:** The API for the Community page shared by all signed-in users: star ratings, posts (achievements, experiences, suggestions, issues), replies and "Helpful" votes. Authors can edit and delete their own content, and the owner can set a post's status and hide posts or replies. When a non-owner posts an issue, the owner gets an alert.
**Used by / uses:** Called by the Community page in the frontend. Uses `core/accounts.py`, `core/community.py` (all the real logic and storage), `core/config.py`, `integrations/notify.py`.
**If something breaks here, you'd see:** The Community page is empty or shows a 400 error when posting (too long, unknown kind); the owner gets no alert for new issues; hide/status buttons give "Only the site owner can do this.".

| Line | Function / class | What it does |
|---|---|---|
| 12 | `Stars` | Request body: `stars` (whole number). |
| 16 | `NewPost` | Request body: `kind` (achievement, experience, suggestion, issue) and `body` text. |
| 21 | `Text` | Request body: `body` text (for edits and replies). |
| 25 | `Status` | Request body: `status` (set by the owner on a post). |
| 29 | `Hidden` | Request body: `hidden` true/false. |
| 33 | `_me()` | Returns the signed-in user. |
| 37 | `_owner()` | Returns the signed-in user, or raises 403 if they are not the owner. |
| 44 | `_run()` | Calls a function from `core/community.py` and turns its errors into HTTP errors: `CommunityError` to 400, `LookupError` to 404, `PermissionError` to 403. |
| 56 | `overview()` | `GET /api/community` — returns the rating summary, the post feed (optionally filtered by `kind`, sorted by `sort`, default `new`), whether the user is the owner, and the post/reply length limits. |
| 63 | `rate()` | `PUT /api/community/rating` — saves the user's star rating and returns the new rating summary. |
| 69 | `add_post()` | `POST /api/community/posts` — creates a post and returns its id. If it is an issue from a non-owner, sends an alert (first 600 characters) to the owner using the owner's notification settings. |
| 79 | `edit_post()` | `PATCH /api/community/posts/{post_id}` — edits the text of a post (permission checked in `core/community.py`). |
| 85 | `delete_post()` | `DELETE /api/community/posts/{post_id}` — deletes a post (permission checked in `core/community.py`). |
| 91 | `add_reply()` | `POST /api/community/posts/{post_id}/replies` — adds a reply and returns its id. |
| 96 | `delete_reply()` | `DELETE /api/community/replies/{reply_id}` — deletes a reply. |
| 102 | `helpful()` | `POST /api/community/posts/{post_id}/helpful` — toggles your Helpful vote and returns whether you now have voted. |
| 107 | `set_status()` | `PUT /api/community/posts/{post_id}/status` — owner only: sets a post's status. |
| 114 | `hide_post()` | `PUT /api/community/posts/{post_id}/hidden` — owner only: hides or shows a post. |
| 121 | `hide_reply()` | `PUT /api/community/replies/{reply_id}/hidden` — owner only: hides or shows a reply. |

### `backend/jobbot/api/routes/contacts.py`
**What it does:** The API for recruiter/HR contacts. It lists the jobs that have contacts with the messages sent or prepared for them, starts a "Find recruiter" search for one job in the background (which also emails the recruiter with the job's resume when an email is found), reports that search's progress, sends the note to an extra email, and marks a prepared WhatsApp message as sent.
**Used by / uses:** Called by the Contacts page and the job details panel in the frontend. Uses `ai/resume_parser.py`, `automation/contacts.py`, `automation/outreach.py`, `core/config.py`, `core/db.py`, `core/accounts.py`, `core/runtime.py`, `api/state.py` (`browser_task_when_free`).
**If something breaks here, you'd see:** "Find recruiter" spins forever (progress stays "running", e.g. after a server restart it shows idle); it ends with "The search for X stopped: ..."; the Contacts page is empty though contacts were found; an extra email is never sent; a WhatsApp message stays "prepared" after you sent it.

| Line | Function / class | What it does |
|---|---|---|
| 13 | `_finds` (constant) | In-memory record of each Find recruiter search, keyed by (user id, job id): state `running`/`done`, outcome and message. Lost when the server restarts. |
| 19 | `list_contacts()` | `GET /api/contacts` — returns every job with contacts, each with its contacts and its messages (from the latest 500), plus how many messages were sent today and the outreach settings. |
| 33 | `find_contacts()` | `POST /api/contacts/{job_id}/find` — 404 if the job is unknown. If a search for this job is already running, does nothing. Otherwise marks it running and queues a browser task (waiting if the browser is busy) that runs `outreach.after_apply` (find the recruiter, email them with the job's resume) and stores the result; on failure stores "The search for X stopped: reason". Returns right away. |
| 62 | `find_progress()` | `GET /api/contacts/{job_id}/find` — returns `idle` if no search was started, otherwise its state. While running, adds the latest matching line from the user's activity log (outreach, Hunter or skipped lines) as `step`. |
| 75 | `EmailTo` | Request body: `to` (email address). |
| 80 | `email_contact()` | `POST /api/contacts/{job_id}/email` — sends the note and the job's resume to one more found email (the bot itself only emails the best one). Returns `{"outcome", "message"}`. |
| 87 | `mark_sent()` | `POST /api/outreach/{message_id}/sent` — marks a prepared message (WhatsApp) as sent in the database, after you sent it yourself. |
| 99 | `check()` | `GET /api/contacts/check?text=...` — debug helper: returns the emails and phone numbers the extractor finds in the given text. |

### `backend/jobbot/api/routes/extension.py`
**What it does:** The API that the AutoApply Chrome extension talks to. The extension applies to queued LinkedIn Easy Apply jobs inside the user's own Chrome: it asks for the next job, sends page snapshots step by step and gets back what to fill or click, downloads the resume to attach, reports how each application ended, and sends what it read about the hiring team so the bot can email the recruiter. It also checks in every minute (heartbeat) so the Dashboard can show what it is doing and pass on Start/Stop. The Setup page uses `/connect` to make the extension's key; every other route signs in with that key.
**Used by / uses:** Called by `extension/` (the Chrome extension's background script), the Setup page (`/connect`), and in Python by `api/readiness.py` (`connected`), `api/routes/admin.py` (`live_status`, `request_stop`), the run/status routes and scheduler (`request_start`, `request_stop`, `live_status`). Uses `pipeline.py` (`pick_jobs`), `ai/llm.py`, `ai/resume_parser.py`, `api/security.py`, `automation/remote_agent.py`, `automation/outreach.py`, `api/state.py`, `core/accounts.py`, `core/config.py`, `core/db.py`, `core/limits.py`, `core/linkedin_notice.py`, `core/runtime.py`.
**If something breaks here, you'd see:** Setup keeps saying the extension is not connected; the extension says "No Easy Apply jobs are waiting" though jobs are queued, or "Today's limit of N is reached"; Start on the Dashboard never reaches Chrome; applications stop with "This application session has ended"; the resume is not attached ("not in your resumes any more"); no recruiter email after an Easy Apply; the Dashboard shows "update the extension".

| Line | Function / class | What it does |
|---|---|---|
| 23 | `connected()` | True when the user has an extension key saved, meaning Easy Apply runs in their Chrome rather than this server's browser. |
| 32 | `_live`, `_live_lock` (constants) | In-memory per-user record of the extension's last check-in (time, running, status, version) and pending start/stop requests, with a lock. Lost on server restart. |
| 36 | `AUTO_EVERY` (constant) | 20 minutes: how often, at most, the server checks whether to auto-start Easy Apply when daily runs are on. |
| 39 | `_entry()` | Returns (creating if needed) the `_live` record for a user id. |
| 44 | `latest_version()` | Reads the version from `extension/manifest.json` in this project (what Setup hands out); empty text if it cannot be read. |
| 53 | `_older()` | Compares two version strings number by number; True if the running extension is older than the latest. An extension that sends no version counts as older. |
| 60 | `_auto_start_due()` | At most every 20 minutes: if "Run automatically every day" is on, today's application limit and AI-call limit are not reached, and at least one Easy Apply job is waiting, returns True so the extension starts by itself. |
| 81 | `request_start()` | Marks that Easy Apply should start for this user (Dashboard Start, or a scheduled run that finished searching); the extension picks it up on its next heartbeat. |
| 88 | `request_stop()` | Marks that the extension should stop for this user; picked up on its next heartbeat. |
| 94 | `live_status()` | Returns for the Dashboard/Admin: seconds since the last check-in (or None), whether it is running (only if seen in the last 150 seconds), its status text, whether a start is pending, its version, the latest version and whether it is outdated. |
| 106 | `_user_log()` | A `with` block that makes everything printed inside it go to the current user's own Activity log. |
| 119 | `connect()` | `POST /api/ext/connect` — (from the Setup page, cookie sign-in) makes a new extension key, shown once; any older key stops working. |
| 125 | `disconnect()` | `DELETE /api/ext/connect` — (from Setup) clears the extension key and the "seen" flag. |
| 133 | `me()` | `GET /api/ext/me` — the extension's first call: marks the extension as seen (Setup then shows "Connected"), and returns the user's email, today's cap, applied today by the bot, how many jobs are queued, the last 5 bot applications, and the delay between applications. |
| 153 | `next_job()` | `POST /api/ext/next` — picks the next Easy Apply job: stops if today's cap is reached; only uses jobs whose resume is switched on and still on disk, skips jobs already in progress, respects per-resume daily limits (`pipeline.pick_jobs`). Logs the job, starts a remote agent session, and returns the session id, job info and whether to collect recruiter info afterwards. Returns `{"job": null, "reason"}` when nothing is waiting. |
| 188 | `resume()` | `GET /api/ext/resume/{session}` — returns the resume file for this application (only a file from the resumes folder) as base64 with its name and type; 404 if it is gone. |
| 198 | `Step` | Request body: `session`, the page `snapshot`, and `results` of the last actions. |
| 205 | `step()` | `POST /api/ext/step` — passes the page snapshot to the remote agent, which decides the next actions with the AI, and returns them. If the AI quota or daily AI limit is used up, the job goes back to the queue and the answer is `paused` with when it continues. When the result is `applied`, clears the LinkedIn sign-in notice. |
| 219 | `Person` | Request body part: one hiring-team member (name, title, profile URL, contact info, about, posts). |
| 228 | `Post` | Request body part: one LinkedIn post (author, author title, URL, text). |
| 235 | `LinkedInPages` | Request body part: what the extension read on LinkedIn (team, company website, posts text, posts URL, post list). |
| 243 | `Contacts` | Request body: `job_id` and the `linkedin` pages. |
| 249 | `contacts()` | `POST /api/ext/contacts` — 404 unless the job exists and is applied. Trims and checks what the extension read (at most 2 team members with real LinkedIn profile URLs, 20 posts, length limits, only linkedin.com URLs kept), logs it, and calls `_contact_recruiter` to find and email the recruiter. |
| 273 | `_contact_recruiter()` | If outreach is enabled, queues a browser task (waiting for the server browser if busy) that runs `outreach.after_apply` with the job, its resume, the profile and the LinkedIn pages. If it cannot start, logs that you can use Find recruiter on the job later. |
| 288 | `Finish` | Request body: `session`, `status`, optional `reason`. |
| 295 | `finish()` | `POST /api/ext/finish` — the extension ended an application itself. Unknown statuses become `failed`. `external` moves the job to "Apply yourself" (company-site apply); `signed_out` keeps the job queued and shows a "sign in to LinkedIn" notice; anything else ends the session with that status and reason. |
| 314 | `Heartbeat` | Request body: `running`, `status`, new log `lines`, extension `version`. |
| 322 | `heartbeat()` | `POST /api/ext/heartbeat` — the extension's check-in. Copies up to 50 of its log lines into the Activity log, records the check-in, may set an automatic start (`_auto_start_due`), and replies `{"start", "stop"}` telling the extension whether to start or stop; clears the pending request once acted on. Marks the extension as seen. |
| 349 | `disconnect_from_extension()` | `POST /api/ext/disconnect` — Disconnect pressed inside the extension: clears the key and the seen flag and forgets its live status, so the Dashboard shows "not connected". |
| 358 | `signed_in()` | `POST /api/ext/signed-in` — the extension found Chrome signed in to LinkedIn: clears the Dashboard's sign-in notice. |
| 364 | `_agent()` | Finds the remote agent session for this id and user; raises 404 "This application session has ended. The extension starts the next job." if it does not exist. |

### `backend/jobbot/api/routes/jobs.py`
**What it does:** The API for the user's job lists and one job's details. It lists jobs for each tab of the Jobs page (Easy Apply to do, sent by the bot, apply-yourself), filtered by status, searched by company name and sorted as chosen; changes a job's status (retry, skip, move to apply-yourself, reserve), pushes a job to the front of the extension's queue ("Let the bot apply next"), produces AI help for a job (ready-to-paste answers, resume fit, interview prep) and stores it, marks a job as applied by you, and undoes a skip or manual "applied".
**Used by / uses:** Called by the Jobs page, the Dashboard and the job details panel in the frontend. Uses `core/accounts.py`, `core/db.py`, `ai/prepare.py`, `ai/llm.py`, `api/routes/extension.py`.
**If something breaks here, you'd see:** A job list is empty or shows hidden (filtered/duplicate) jobs; the company search or the sort menu has no effect; "Apply now" says "Only Easy Apply jobs can be applied to by the extension."; Prepare/Fit/Interview buttons fail with "AI not available right now" or "This job has no description saved"; Undo says "Only a skipped job or one you marked as applied can be undone.".

| Line | Function / class | What it does |
|---|---|---|
| 11 | `SORTS` (constant) | The orders the sort menu can ask for: `newest`, `score` (top score first), `score_low`, `company` (A to Z). Only these fixed SQL orders are ever used, so nothing typed into a request can change the query. |
| 20 | `jobs()` | `GET /api/jobs?status=&kind=&q=&sort=&limit=` — returns jobs from the user's database with whether a recruiter email was sent and whether contacts exist. Without `status`, hides filtered, duplicate, closed, new and reserve jobs. `kind=easy` gives Easy Apply jobs still to do; `kind=bot` the applications the bot sent; `kind=site` jobs you apply to yourself. `q` keeps only companies whose name contains that text (any case; `%` and `_` are searched as typed). `sort` is one of `SORTS`; without it Easy Apply is in the order the extension applies (priority, then not-failed, then score) and the other tabs newest first. At most 1000 rows. |
| 60 | `JobStatus` | Request body: `status`. |
| 65 | `set_job_status()` | `POST /api/jobs/{job_id}/status` — sets a job to `scored` (retry), `skipped`, `manual` (apply yourself) or `reserve`, and resets its attempts; anything else is 400. Moving to manual records the listed time. Moving a filtered job back to scored/manual ("Apply anyway") sets priority 1 so it is applied to whatever its score. |
| 83 | `apply_next()` | `POST /api/jobs/{job_id}/apply-next` — "Apply now": only for Easy Apply jobs (400 otherwise). Sets the job back to scored with priority 1 and no error, and if the extension is connected asks it to start on its next check-in. Returns whether the extension is connected. |
| 100 | `AI_HELP` (constant) | Maps each kind of AI help (`prepare`, `fit`, `interview`) to the jobs-table column where its result is stored. |
| 104 | `prepare_job()` | `POST /api/jobs/{job_id}/prepare?refresh=` — ready-to-paste answers for applying on the company site (see `_ai_help`). |
| 110 | `job_fit()` | `POST /api/jobs/{job_id}/fit?refresh=` — how your resume fits the job: matches, gaps, keywords, suggested edits (see `_ai_help`). |
| 116 | `job_interview()` | `POST /api/jobs/{job_id}/interview?refresh=` — interview preparation: company brief, likely questions, questions to ask, topics to revise (see `_ai_help`). |
| 121 | `_ai_help()` | Shared code for the three AI helpers. Returns the stored result if there is one and `refresh` is off (rewrites it if the stored JSON is damaged). Fit and interview need a saved job description (400 otherwise). Calls the matching function in `ai/prepare.py`; returns 503 if the AI is unavailable or the answer is empty. Saves the cleaned result on the job and returns it. |
| 152 | `done_manually()` | `POST /api/jobs/{job_id}/done-manually` — marks the job applied by you on the company site. |
| 163 | `job_details()` | `GET /api/jobs/{job_id}/details` — everything for the details panel: the job's main fields, the first 6000 characters of the description, stored AI help (prepare/fit/interview), recruiter contacts, and all emails/messages sent or prepared for it. 404 if unknown. |
| 192 | `UNDO_TO` (constant) | The statuses a job may be returned to by Undo. |
| 195 | `Undo` | Request body: `status` (the status to go back to). |
| 200 | `undo()` | `POST /api/jobs/{job_id}/undo` — takes back a Skip or a "Mark as applied" you did yourself, restoring the given earlier status and clearing applied info. Refuses (409) for anything else, so applications the bot sent cannot be undone. |

### `backend/jobbot/api/routes/preferences.py`
**What it does:** The API for the Profile page (facts the bot uses to fill application forms) and the Settings page (daily cap, minimum match score, schedule, browser mode and so on), with checks on the values. It also shows and deletes what the bot has learned about each career site.
**Used by / uses:** Called by the Profile page, Settings page and the Dashboard quick controls. Uses `core/config.py` (load/save JSON, profile checks).
**If something breaks here, you'd see:** Saving Settings fails with "Jobs per day must be between 1 and 100" or "Schedule time ... must look like 09:30"; Profile shows required fields as missing; Dashboard quick toggles do not stick; reply detection turns itself off after saving Settings (if the protection is removed).

| Line | Function / class | What it does |
|---|---|---|
| 13 | `get_profile()` | `GET /api/profile` — returns the saved profile. |
| 18 | `profile_meta()` | `GET /api/profile/meta` — returns the list of required profile fields and which ones are still empty. |
| 24 | `put_profile()` | `PUT /api/profile` — tidies the submitted profile, saves it to `profile.json`, and returns which required fields are still missing. |
| 31 | `get_settings()` | `GET /api/settings` — returns the saved settings. |
| 35 | `_validate()` | Checks settings: daily cap, minimum match score and agent max steps must be whole numbers 0 or more; daily cap between 1 and 100; browser mode one of the allowed ones; each schedule time like `09:30`. Raises 400 with a readable message otherwise. |
| 47 | `put_settings()` | `PUT /api/settings` — validates and saves the whole settings object. Keeps the current `reply_detection` value (it is switched on the Tracker page) so an old Settings tab cannot turn it off. Returns what was saved. |
| 57 | `patch_settings()` | `PATCH /api/settings` — changes only the given settings (nested objects such as `schedule` are merged), validates, saves and returns the full settings. Used by the Dashboard quick controls. |

### `backend/jobbot/api/routes/questions.py`
**What it does:** The API for application questions the bot could not answer by itself, and the answers you saved, which the bot reuses on later forms. Saving an answer can also fill a profile field, and if the bot is waiting on that exact question right now it gets the answer immediately.
**Used by / uses:** Called by the Questions page in the frontend. Uses `core/accounts.py`, `core/db.py`, `core/profile_sync.py`, `core/runtime.py`.
**If something breaks here, you'd see:** The Questions page is empty while jobs sit in "needs answer"; a saved answer is not reused on the next form; the bot keeps waiting on a question you just answered; skipping a question does not skip its jobs.

| Line | Function / class | What it does |
|---|---|---|
| 13 | `questions()` | `GET /api/questions` — returns open (unanswered) questions with their answer options, and all saved answers. |
| 22 | `Answer` | Request body: `question` and `answer`. |
| 28 | `save_answer()` | `POST /api/answers` — 400 if either is empty. Saves the answer (which also releases every job waiting on this question, in any wording) and fills matching profile fields from it. Returns the updated lists and which profile fields were filled. |
| 41 | `skip_question()` | `DELETE /api/questions/{question_id}` — closes a question without saving an answer; the jobs waiting on it are skipped. Returns the updated lists and how many jobs were skipped. |
| 52 | `delete_answer()` | `DELETE /api/answers/{answer_id}` — deletes a saved answer and returns the updated lists. |

### `backend/jobbot/api/routes/resumes.py`
**What it does:** The API for the Resumes & roles page. It lists resumes with what the AI read from them (role, summary, skills, suggested titles) and how many applications each was used for, uploads (PDF/DOCX up to 5 MB, with safe file names), downloads and deletes resumes, re-reads them, runs an AI "resume check" in the background, saves the role settings attached to each resume, and suggests city/region names for the Locations box from jobs already found.
**Used by / uses:** Called by the Resumes & roles page and the job details panel (download). Uses `ai/llm.py`, `ai/resume_parser.py`, `ai/resume_review.py`, `core/accounts.py`, `core/config.py`, `core/db.py`, `core/places.py`, `pipeline.py` (`drop_outside_places`), `api/state.py` (`background`, `ensure_idle`, `spawn`).
**If something breaks here, you'd see:** Upload fails with "only PDF or DOCX files", "larger than 5 MB" or "this is not a real PDF or Word file"; a resume shows no role/skills (parsing failed or never ran); "Resume check" stays running or says "The AI's free daily limit is used up"; saving roles gives "These role settings are not valid"; changing resumes refused while the bot is running.

| Line | Function / class | What it does |
|---|---|---|
| 16 | `_roles()` | Reads and returns the user's `roles.json` (the role settings per resume). |
| 20 | `MAX_RESUME_BYTES`, `_RESERVED` (constants) | The 5 MB upload limit, and the reserved Windows file names (CON, PRN, AUX, NUL, COM1-9, LPT1-9) that must not be used. |
| 24 | `safe_name()` | Turns an uploaded file name into one that works on every system: keeps letters in any language, digits, `-`, `_`, `.` and brackets, replaces everything else with `_`, avoids hidden and reserved Windows names (adds `_resume`), lowercases the extension and caps the name at 80 characters. |
| 38 | `list_resumes()` | `GET /api/resumes` — returns each resume file with its size, AI-read role, summary, first 20 skills, suggested titles, parse error, applications today and in total by the bot, and the review score (only if the review is for the current version of the file), plus the roles settings. |
| 58 | `upload_resumes()` | `POST /api/resumes` — refuses while your bot is running. For each file checks it is PDF/DOCX, at most 5 MB, and really starts like a PDF/Word file; saves it under a safe name. Then re-reads the resumes in the background. Returns the saved names. |
| 81 | `download_resume()` | `GET /api/resumes/{name}/file` — downloads one of your resumes (only files in your resumes folder), to attach when you apply yourself. |
| 91 | `delete_resume()` | `DELETE /api/resumes/{name}` — refuses while your bot is running; deletes the file, removes its roles, forgets its review and its entry in the resume index, and returns the updated list. |
| 108 | `_reviews` (constant) | In-memory state of resume checks per (user id, file): running or failed with an error. |
| 111 | `_resume()` | Finds a resume file by name in your resumes folder, or raises 404 "Resume not found". |
| 119 | `place_suggestions()` | `GET /api/places` — builds up to 300 city/region names from the locations of jobs you have found (first part before a comma, slash or bracket, generic words removed), most common first, for the Locations box. |
| 139 | `get_review()` | `GET /api/resumes/{name}/review` — returns the resume check state: `running`, `done` with the saved review, `failed` with the error, or `none`. |
| 154 | `start_review()` | `POST /api/resumes/{name}/review` — starts an AI check of the resume in a background thread (about 20 seconds) unless one is already running. Errors are stored as `failed` with a readable message (daily AI limit used up, AI error, or "could not finish"). |
| 178 | `reparse()` | `POST /api/resumes/reparse` — re-reads all resumes with the AI in the background, even ones already read. |
| 184 | `put_roles()` | `PUT /api/roles` — saves new role settings, then checks they load; if not, puts the old file back and returns 400 with the reason. On success, drops jobs outside the chosen places and returns the updated resume list plus how many jobs were dropped. |

### `backend/jobbot/api/routes/run.py`
**What it does:** Start and Stop for the bot. Start checks that the account is ready (keys, resumes, profile, extension) and starts a run in one of three modes: full run, search only (discover), or apply only. Stop stops your own run on the server and tells your Chrome extension to stop applying.
**Used by / uses:** Called by the Dashboard Start/Stop buttons. Uses `api/readiness.py`, `api/state.py` (`start_run`, `state_for`), `core/accounts.py`, `core/runtime.py`, `api/routes/extension.py` (`request_stop`).
**If something breaks here, you'd see:** Start shows a setup message like "Upload at least one resume ..." or "Your search is already running. Press Stop first"; Stop does not stop the extension or the server run.

| Line | Function / class | What it does |
|---|---|---|
| 12 | `RunRequest` | Request body: `mode` (`run`, `discover` or `apply`, default `run`) and an optional `limit`. |
| 18 | `run_start()` | `POST /api/run/start` — 400 for an unknown mode or if `readiness.first_problem` finds something to fix; 409 if your run is already going; otherwise starts the run. |
| 30 | `run_stop()` | `POST /api/run/stop` — if your own run is going, sets its stop flag; always also asks your Chrome extension to stop. |

### `backend/jobbot/api/routes/setup.py`
**What it does:** The API behind the Setup page. It downloads the Chrome extension as a zip, shows and saves settings stored in the user's `.env` (AI provider and keys, application email, Telegram, Ollama model, Hunter key) without ever sending secret keys back to the browser, tests the AI key, shows Hunter usage, connects Gmail (desktop window or in-browser Google sign-in for the web version), and sets up and tests Telegram alerts.
**Used by / uses:** Called by the Setup page (and the Tracker page for Gmail read access). Uses `ai/llm.py`, `core/accounts.py`, `core/config.py`, `core/linkedin_notice.py`, `integrations/gmail.py`, `integrations/hunter.py`, `integrations/notify.py`, `api/security.py`, `api/state.py`, `api/routes/extension.py` (`connected`), the Telegram Bot API.
**If something breaks here, you'd see:** Setup shows a key as not saved after saving; "The key did not work: ..." on Test; Gmail connect returns to Setup with nothing connected (error shown as "Gmail: ..."); "Upload credentials.json first."; Telegram "No messages yet ..."; the extension zip is empty or will not load in Chrome.

| Line | Function / class | What it does |
|---|---|---|
| 20 | `ENV_KEYS`, `SECRET_KEYS` (constants) | The `.env` settings this page may change, and which of them are secret (only "saved yes/no" is ever sent back). |
| 26 | `extension_zip()` | `GET /api/extension.zip` — zips the project's `extension/` folder (files at the top level of the zip) and sends it as `job-bot-extension.zip` to load in Chrome. |
| 43 | `get_env()` | `GET /api/env` — returns the non-secret settings, a yes/no for each secret key, the AI provider (default gemini), Gmail status (web sign-in available, credentials present, connected address, can send, can read), the LinkedIn sign-in notice, whether the extension is connected and has checked in, and whether the user is the owner. |
| 64 | `EnvUpdate` | Request body: `values`, a map of setting name to value. |
| 69 | `put_env()` | `PUT /api/env` — 400 for an unknown setting name. Trims values; an empty secret field keeps the saved key. Saves the changes and returns `get_env()`. |
| 84 | `llm_test()` | `POST /api/llm/test?provider=` — sends one tiny JSON request to the chosen AI provider (or the one in use) with the saved key. Returns the reply, provider and model, or 400 "No key saved yet" / "The key did not work: ...". |
| 100 | `hunter_account()` | `GET /api/hunter/account` — returns the Hunter plan and this month's usage (uses no credits); 400 with Hunter's error. |
| 110 | `gmail_credentials()` | `POST /api/gmail/credentials` — owner only (403 otherwise): uploads the Google OAuth client JSON (must contain `installed` or `web`), saves it for the whole installation and removes the saved Gmail login. |
| 126 | `_gmail_redirect()` | Returns the Gmail OAuth callback address: `PUBLIC_URL` + `/api/gmail/web/callback`. |
| 131 | `gmail_web_start()` | `GET /api/gmail/web/start?read=` — web version: 400 if Google client id/secret are not set. Asks for read access too if `read` or reply detection is on. Stores a random state in a 10-minute signed cookie and redirects to Google. |
| 144 | `gmail_web_callback()` | `GET /api/gmail/web/callback` — Google returns here. Checks the state cookie, finishes the Gmail connection, sets the application email if empty; errors are stored as the task error "Gmail: ...". Redirects back to `/app#tracker` (read access) or `/app#setup`. |
| 160 | `GmailConnect` | Request body: `read` (also allow reading replies). |
| 165 | `gmail_connect()` | `POST /api/gmail/connect` — desktop (PC) version only (400 on the server). Needs `credentials.json`. Deletes the saved login if it cannot send or lacks needed read access, then opens the Google login in the background and saves the connected address as the application email if none is set. Keeps read access when reply detection is on. |
| 187 | `telegram_test()` | `POST /api/telegram/test` — sends a test alert; 400 if the bot token or chat id is missing. |
| 196 | `telegram_find_chat()` | `POST /api/telegram/find-chat` — reads the Telegram bot's recent messages to find your chat id (you must have sent the bot a message first), saves it, sends "AutoApply connected." and returns `get_env()`. |

### `backend/jobbot/api/routes/status.py`
**What it does:** The Dashboard's live status. `GET /api/state` is polled by the app page every 2 seconds and returns everything the Dashboard and the menu show: whether the bot is running, the current task and any task error, the Activity log, counts of jobs and applications, the daily cap, open questions, AI usage, the schedule, whether this is the server version, and the Chrome extension's live status.
**Used by / uses:** Called by `frontend/js/lib/store.js` (polled). Uses `ai/llm.py` (`usage_summary`), `core/accounts.py`, `core/config.py`, `core/db.py`, `core/runtime.py`, `api/state.py` (`app_state`), `api/routes/extension.py` (`connected`, `live_status`).
**If something breaks here, you'd see:** The Dashboard is stuck or blank, the Activity log does not update, counts or menu badges show 0; a task error appears only once and then disappears on refresh (by design).

| Line | Function / class | What it does |
|---|---|---|
| 13 | `state()` | `GET /api/state` — returns the run state (running, mode, start time, last result, current task, task error), the last 300 Activity log lines, the user, job counts, applications today/total by bot and by you, the daily cap, open questions, apply-yourself jobs, jobs waiting to apply, prepared WhatsApp messages, AI usage, whether the server browser is busy, the schedule, server mode, and the extension's live status (if connected). The task error is cleared after being returned, so it shows only once. |

### `backend/jobbot/api/routes/system.py`
**What it does:** Owner-only setting for the PC version: "Start with Windows". It adds or removes one shortcut in the Windows Startup folder that starts the AutoApply server hidden (no window, no browser tab) when Windows signs in, so scheduled runs happen without opening the site.
**Used by / uses:** Called by the Settings page. Uses `core/config.py` (`BACKEND`), `api/routes/admin.py` (`require_owner`); runs PowerShell to create the shortcut.
**If something breaks here, you'd see:** The "Start with Windows" switch is missing or disabled (not Windows / no APPDATA); turning it on gives "Could not create the startup shortcut: ..."; scheduled runs do not happen after a reboot because the server did not start.

| Line | Function / class | What it does |
|---|---|---|
| 19 | `SHORTCUT_NAME` (constant) | The shortcut's file name, `AutoApply.lnk`. |
| 22 | `_startup_dir()` | Returns the Windows Startup folder (`%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup`), or `None` if `APPDATA` is not set. |
| 27 | `_shortcut()` | Returns the full path of the AutoApply shortcut in the Startup folder, or `None`. |
| 32 | `_pythonw()` | Returns `pythonw.exe` next to the running Python (no console window), or the current Python if it does not exist. |
| 39 | `autostart_status()` | `GET /api/system/autostart` — returns whether this is supported (Windows with a Startup folder) and whether the shortcut exists. |
| 44 | `Autostart` | Request body: `enabled` true/false. |
| 49 | `set_autostart()` | `POST /api/system/autostart` — 400 if not on Windows. Off: deletes the shortcut. On: runs PowerShell to create a minimised shortcut that starts `app.py --no-browser` in the backend folder; 500 with PowerShell's error if it fails. Returns the new status. |

### `backend/jobbot/api/routes/tracker.py`
**What it does:** The API for the Application tracker: what happened after each application (reply, interview, offer, rejection). It returns tracked jobs with stats per resume and overall reply/interview rates, switches Gmail reply detection on or off (asking Google for read access if needed), starts a "check Gmail now" scan in the background, and lets the user move a job to another stage with notes.
**Used by / uses:** Called by the Tracker page. Uses `ai/replies.py`, `core/accounts.py`, `core/config.py`, `core/db.py`, `integrations/gmail.py`, `api/state.py` (`background`, `state_for`), `api/routes/setup.py` (`gmail_connect`).
**If something breaks here, you'd see:** Tracker cards never move after recruiters reply; "Allow Gmail read access first: switch reply detection on."; switching reply detection on does nothing (no Google window/redirect); moving a card gives "Only jobs you applied to can be tracked."; reply/interview rates look wrong.

| Line | Function / class | What it does |
|---|---|---|
| 14 | `tracker()` | `GET /api/tracker` — returns the list of stages, every tracked (applied) job with whether it was emailed, stats per resume, totals with reply rate and interview rate (percent), and reply-detection info: on/off, Gmail read access, connected address, whether Gmail can be connected here, the 10 latest replies and the last scan state. |
| 34 | `Detection` | Request body: `enabled` true/false. |
| 39 | `set_detection()` | `POST /api/tracker/replies` — saves the reply-detection setting. If turned on without Gmail read access: on the server returns a redirect to `/api/gmail/web/start?read=true`; on a PC opens the Google login (via `gmail_connect`). Returns whether Google is needed. |
| 54 | `check_now()` | `POST /api/tracker/replies/check` — 400 without Gmail read access. If a check is already running does nothing; otherwise scans Gmail for replies in the background, showing "Checking Gmail for replies: X of Y" as the task, and logs how many emails were read and cards moved. |
| 69 | `StageUpdate` | Request body: `stage` and optional `notes`. |
| 75 | `set_stage()` | `POST /api/tracker/{job_id}` — moves an applied job to another stage with notes; 404 unless the job is applied, 400 for an unknown stage. |

### `backend/jobbot/api/scheduler.py`
**What it does:** A background thread inside the server that, every 30 seconds, goes through every (not disabled) account and starts that account's run at the times set in Settings. A time that was missed (PC asleep, server off, browser busy) is caught up later the same day within 6 hours, and finished times are saved per user in `data/schedule_state.json` so a restart never runs the same time twice. The same loop also checks Gmail for recruiter replies every 2 hours (and sends follow-ups), collects question answers sent on Telegram, and makes fresh database safety copies once a day.
**Used by / uses:** Started by `api/app.py` (`scheduler.start()`). Uses `ai/replies.py`, `core/accounts.py`, `core/config.py`, `core/runtime.py`, `core/safekeep.py`, `integrations/gmail.py`, `integrations/telegram_questions.py`, `automation/outreach.py` (`send_follow_ups`), `api/readiness.py`, `api/state.py` (`start_run`, `state_for`).
**If something breaks here, you'd see:** Scheduled runs never start, or Activity log shows "[schedule] ... daily run skipped. <reason>"; a run happens twice after a restart (state file not written); Tracker never updates by itself (reply check not running); answers sent on Telegram are ignored; "[schedule] error: ..." lines in the server output.

| Line | Function / class | What it does |
|---|---|---|
| 20 | `CATCH_UP`, `REPLY_EVERY`, `CHECK_EVERY` (constants) | A missed time is still run within 6 hours; replies are checked every 2 hours; the loop wakes every 30 seconds. `_reply_running` holds user ids whose reply check is in progress. |
| 26 | `_state_file()` | Path of the current workspace's `data/schedule_state.json`. |
| 30 | `_done_slots()` | Reads the set of already-run time slots (like `2026-11-04 09:30`); empty if the file is missing or damaged. |
| 37 | `_mark_done()` | Adds a slot to the done list, keeps only the last 3 days of slots, and saves the file. |
| 43 | `due_slots()` | Takes the schedule times, the current time and the done slots. Returns today's slots whose time has passed (by at most 6 hours) and have not run, oldest first; badly formatted times are ignored. |
| 57 | `_maybe_check_replies()` | If reply detection is on, Gmail can read, no check is running for this user and the last check was over 2 hours ago: starts a background thread (with this user's workspace and log) that scans Gmail for replies, then sends follow-up emails. On error records the error and waits for the next slot. |
| 84 | `_collect_telegram_answers()` | Picks up answers to application questions that the user replied to on Telegram; errors are only logged. Printed lines go to that user's Activity log. |
| 96 | `_check_users()` | Runs `_check_user` for every account that is not disabled; an error in one account is logged and does not stop the others. |
| 107 | `_check_user()` | Inside the user's workspace: loads settings, runs the reply check and Telegram collection, then if the schedule is on and a slot is due and their own run is not already going, checks readiness. If not ready, marks the slots done and logs "daily run skipped" with the reason. Otherwise starts the run; if it starts, marks all due slots done (one run covers them) and logs it (with "(caught up)" if late). If the browser is busy, the slot stays due and is retried. |
| 137 | `_loop()` | The forever loop: checks all users every 30 seconds, logs errors, and when the date changes runs `safekeep.check_all()` for fresh database copies. |
| 150 | `start()` | Starts `_loop` in a background thread, except on a web-only hosted copy (`WEB_ONLY`) or when `JOBBOT_NO_SCHEDULER` is set (unit tests). |

### `backend/jobbot/api/security.py`
**What it does:** Everything about who is signed in. It creates and checks signed session tokens (JWT) stored in an HttpOnly cookie, with "keep me signed in" lasting 30 days and renewed while in use, keeps count of failed sign-ins and code emails for rate limiting, makes and checks the Chrome extension's key, and contains `AuthMiddleware`, which runs before every API request: it rejects signed-out users, blocks cross-site form posts (CSRF), allows the extension's cross-origin calls, and switches the request to that user's own workspace so routes only ever see that user's data.
**Used by / uses:** Used by `api/app.py` (middleware), `api/routes/auth.py`, `api/routes/setup.py`, `api/routes/extension.py`, `api/routes/browser_view.py`. Uses `core/accounts.py`, `core/config.py`, the `jwt` (PyJWT) library.
**If something breaks here, you'd see:** Every API call returns 401 "Please sign in." or the app page bounces to `/login`; POST requests fail with 403 "Request blocked (missing app header)."; everyone is signed out after a restart (the JWT secret changed); users are signed out after a few days despite "keep me signed in"; the extension gets 401 or a CORS error; one user sees another user's data (workspace not switched).

| Line | Function / class | What it does |
|---|---|---|
| 17 | Constants (`COOKIE`, `REMEMBER_DAYS`, `BROWSER_SESSION_HOURS`, `RENEW_AFTER_DAYS`, `PUBLIC_API`, `EXTENSION_API`, `EXTENSION_DAYS`, `CSRF_HEADER`) | Cookie name `jb_session`; remembered sessions last 30 days and are renewed after 3 days; non-remembered sessions last 24 hours; `/api/auth/` is public; `/api/ext/` uses the extension key (valid 365 days); non-GET API calls must carry the `x-jobbot` header. |
| 30 | `_jwt_secret()` | Returns the secret used to sign tokens: `JWT_SECRET` from the environment, or a random key created once and saved in `APP_DATA/jwt.key`. |
| 41 | `make_token()` | Creates a signed token (HS256) for a user id with a purpose (`session`, `extension`, `oauth_state`, ...), an issue time, an expiry (default 30 days) and any extra fields. |
| 47 | `read_token()` | Checks a token's signature and expiry and that its purpose matches; returns its data, or `None` if invalid. |
| 55 | `secure_cookies()` | True when `PUBLIC_URL` is https, so cookies get the `Secure` flag. |
| 59 | `session_token()` | Makes a session token: 30 days with a "remembered" mark, or 24 hours if not remembered. |
| 65 | `session_cookie_header()` | Builds the full `Set-Cookie` text for the session (HttpOnly, SameSite=lax, Max-Age 30 days if remembered, Secure on https). Also used by the middleware to renew a session. |
| 75 | `set_session_cookie()` | Adds the session cookie to a response. |
| 79 | `clear_session_cookie()` | Deletes the session cookie (sign-out). |
| 85 | `_failures`, `WINDOW`, `MAX_FAILURES` (constants) | In-memory timestamps of failures/events per key; sign-in is blocked after 8 failures within 15 minutes. Lost on restart. |
| 89 | `too_many_failures()` | True if any of the given keys (e.g. email+IP, IP) has 8 or more failures in the last 15 minutes; drops older entries. |
| 100 | `too_many()` | General limiter: True if a key has reached `limit` events within `window` seconds (used for code emails). |
| 108 | `record()` | Records one event for a key. |
| 112 | `record_failure()` | Records one failure for each given key. |
| 119 | `_cookie()` | Reads a cookie value by name from the raw request headers. |
| 129 | `session_from_scope()` | Returns (user, token data) for the request's session cookie, or (None, None) if there is no valid token, the user does not exist or is disabled, or the token was issued before a password reset. |
| 141 | `user_from_scope()` | Returns just the user from `session_from_scope`. |
| 145 | `extension_token()` | Makes a new extension key: saves a random key id in the user's `.env` (clearing "seen"), and returns a 365-day token containing that id. Any older key stops working. |
| 152 | `extension_from_scope()` | For `/api/ext/` requests: reads `Authorization: Bearer ...`, checks the token, the user (exists, not disabled, not reset since) and that the key id still matches the one saved in that user's workspace. Returns the user or `None`. |
| 169 | `needs_renewal()` | True for a remembered session issued more than 3 days ago, so it gets a fresh 30 days. |
| 174 | `_json()` | Sends a JSON response directly from the middleware (used for 401/403). |
| 181 | `_redirect()` | Sends a 302 redirect directly from the middleware (used to send signed-out users to `/login`). |
| 186 | `AuthMiddleware` | The low-level middleware that protects `/api/*` (except `/api/auth/*` and `/api/docs`) and the `/app` page. |
| 189 | `AuthMiddleware.__init__()` | Stores the wrapped app. |
| 192 | `AuthMiddleware.__call__()` | For each HTTP request: for `/api/ext/` calls from a `chrome-extension://` origin, answers CORS preflight (OPTIONS) and adds CORS headers. Lets public paths through. Finds the user from the extension key (for `/api/ext/` except `/connect`) or the session cookie; if none, redirects the app page to `/login` or returns 401. Blocks cookie-based non-GET API calls without the `x-jobbot` header (403). Creates the user's workspace files if missing, sets the current workspace and user for the request, adds a renewed cookie when due, runs the route, then resets the workspace and user. |

### `backend/jobbot/api/state.py`
**What it does:** Keeps per-user, in-memory state for the web routes (is the bot running, which mode, current background task and its error, last result) and the single machine-wide browser lock, because the server runs only one automated Chrome at a time for all accounts. It provides helpers to run work in background threads that keep the user's workspace, to run browser tasks (giving up or waiting when the browser is busy), and to start a bot run (at most 3 searches at once across accounts).
**Used by / uses:** Used by almost every route (`run.py`, `status.py`, `resumes.py`, `setup.py`, `tracker.py`, `contacts.py`, `extension.py`, `admin.py`) and by `api/scheduler.py`. Uses `pipeline.py` (`run`), `core/accounts.py`, `core/config.py`, `core/runtime.py`, `automation/browser.py` (`Browser`, `main_page`).
**If something breaks here, you'd see:** The Dashboard says running forever (state not reset) or never shows a task; "The server's browser is busy with another task. Try again in a minute."; "Cannot change resumes while your search or another task is running"; a background task writes into the wrong user's data (context not carried into the thread); "Waiting for a free slot: other searches are running" for a long time; a task error like "Reading the uploaded resumes: ..." on the Dashboard.

| Line | Function / class | What it does |
|---|---|---|
| 16 | `_DEFAULT`, `_states`, `_lock`, `_browser_owner` (constants) | The default state of a user (not running, no task, no error), the per-user state store, a lock, and the id of the user currently holding the browser. All in memory, reset on restart. |
| 23 | `_uid()` | Returns the signed-in user's id, or 0 if none. |
| 28 | `state_for()` | Returns (creating if needed) the state dict for a user id. |
| 32 | `_CurrentUserState` | Makes `app_state[...]` read and write the current signed-in user's own state, so routes can write `app_state["running"]` without passing a user id. `app_state` (line 48) is the single instance. |
| 35 | `_CurrentUserState.__getitem__()` | Reads a key from the current user's state. |
| 38 | `_CurrentUserState.__setitem__()` | Writes a key in the current user's state. |
| 41 | `_CurrentUserState.get()` | Reads a key with a default. |
| 44 | `_CurrentUserState.update()` | Updates several keys at once. |
| 51 | `spawn()` | Runs a function in a background thread that keeps the current user's workspace and identity, and sends its printed lines to that user's Activity log. |
| 67 | `acquire_browser()` | Tries to take the browser for the current user; False if someone already holds it. |
| 76 | `release_browser()` | Frees the browser. |
| 82 | `ensure_idle()` | Raises 409 "Cannot <what> while your search or another task is running..." only if your own run or browser task is going; other accounts never block you. |
| 91 | `MAX_SEARCHES`, `_search_slots` (constants) | At most 3 searches run at the same time across all accounts; the rest wait. |
| 95 | `browser_task_when_free()` | Runs `fn(page)` in the server's Chrome in the background. If another account's task holds the browser it waits (checking every 5 seconds, up to 20 minutes) for the browser instead of failing, so the recruiter look-up after each Easy Apply is not skipped. Calls `on_fail` with a reason if it gives up, if it fails, or on the web-only copy (where it does nothing). |
| 127 | `background()` | Runs a slow task in a background thread, showing its name as the user's current task; on error stores "<name>: <error>" as the task error (shown once on the Dashboard) and logs it; clears the task at the end. |
| 143 | `start_run()` | Starts the bot for the signed-in user, or for `user` (scheduled runs: switches into that user's workspace first). 400 on the web-only copy. Returns False if this account's run is already going (not because of the browser). Otherwise marks it running and starts a thread that waits for one of the 3 search slots (it can be stopped while waiting), runs `pipeline.run` with search and/or apply depending on the mode, stores the result, and finally marks it not running and frees the slot. Returns True. |



### `backend/jobbot/automation/__init__.py`
**What it does:** An empty file. It only exists so Python treats the `automation` folder as a package, which makes imports like `from jobbot.automation import contacts` work.
**Used by / uses:** Every `from jobbot.automation import ...` line relies on it; it imports nothing.
**If something breaks here, you'd see:** Only if the file is deleted or gets a syntax error: `ModuleNotFoundError` / `ImportError` for `jobbot.automation` the moment the server or CLI starts.

(No functions or classes.)

### `backend/jobbot/automation/agent.py`
**What it does:** The text the Easy Apply agent sends the AI, apart from the per-step page. `FILLING_RULES` is the list of rules for filling any application question (use only real facts, ask about unknown questions, how to answer pay, notice, experience and Yes/No questions, salary 0 = Negotiable, "join immediately" = Yes...). The `Agent` class adds the candidate's facts (profile, pay figures, resume) and builds each step's message (job, saved answers for this page, the agent's memo, what its last actions did, the page). Until 4 Nov 2026 this file was also a whole second agent that filled forms on company career sites in the server's own Chrome (accounts, passwords, verification emails); that was removed when applying became Easy Apply only.
**Used by / uses:** Used by `automation/remote_agent.py` (`RemoteAgent` inherits `Agent`, and its prompt ends with `FILLING_RULES`). Uses `core/config.py` (`pay_facts`), `core/db.py` (saved answers), `automation/snapshot.py` (`describe`).
**If something breaks here, you'd see:** Forms filled with wrong or invented values (a rule is missing or unclear); the same question asked again although it has a saved answer (`_saved_answers` did not match the field's label); the AI "going in circles" on a field; "done" never accepted (`CONFIRM_WORDS` misses LinkedIn's confirmation text).

| Line | Function / class | What it does |
|---|---|---|
| 14 | `SUBMIT_WORDS` (constant) | Regex matching button labels like "Submit", "Send application". Clicking one sets `submit_clicked`, which is needed before "done" is accepted. |
| 15 | `CONFIRM_WORDS` (constant) | Phrases like "thank you for applying" that prove the application went through. |
| 21 | `FILLING_RULES` (constant) | The rules for answering every kind of form question; added to the end of `EASY_APPLY_PROMPT` in `remote_agent.py`. Change a rule here to change how every form is filled. |
| 75 | `Agent` (class) | The prompt-writing half of the agent. Has no `__init__`: `RemoteAgent` sets the profile, resume, job, settings, history, memo and database connection these methods read. |
| 79 | `Agent._facts()` | Returns the candidate's profile (without internal `_` keys), the pay and joining figures (`config.pay_facts`), the resume's role, summary, skills and highlights, and the first 4000 characters of the resume text. Added after the rules in the system prompt. |
| 88 | `Agent._user()` | Builds the per-step message: today's date, the job and trimmed description (1500 chars), the step number, saved answers for this page, the agent's memo, the last 10 actions and their results, notes from the code, and the page snapshot as text. |
| 105 | `Agent._saved_answers()` | For each form field on the page (not file or password fields), looks up a saved answer by its question/label in the DB, marks that answer as used, and returns lines like `[5] 'Notice period' -> '30 days'`, or "none". |

### `backend/jobbot/automation/browser.py`
**What it does:** Starts the server's own Chrome (or Edge) with Playwright, with a separate profile folder per user. It is used for one thing only: reading company websites during the recruiter look-up. Window modes: background (off-screen on a PC, what AutoApply uses), visible, hidden (headless); on the server it always runs on the virtual screen (Xvfb).
**Used by / uses:** Used by `api/state.py` (`browser_task_when_free`, for Find recruiter and the look-up after each Easy Apply) and `pipeline.py` (`pause`). Uses `core/config.py` and `core/runtime.py`.
**If something breaks here, you'd see:** Find recruiter fails with "Browser did not start: ..."; the browser hanging on start because of a leftover profile lock; the disk filling up with browser cache.

| Line | Function / class | What it does |
|---|---|---|
| 19 | `profile_dir()` | Returns the current user's Chrome profile folder (`<workspace>/browser_profile`). |
| 24 | `_clear_stale_lock()` | Deletes Chrome's `SingletonLock` / `SingletonCookie` / `SingletonSocket` files in a profile folder. A lock left by a crashed Chrome would make the next start hang; AutoApply runs only one browser at a time, so any lock found is stale. |
| 36 | `OFFSCREEN` / `SIZE` (constants) | Off-screen window position (-2400, -2400) and window size 1366x900. |
| 40 | `Browser` (class) | Context manager: `with Browser(mode="background") as ctx:` opens the browser and closes it afterwards. |
| 43 | `Browser.__init__()` | Picks the mode (given mode, else hidden if `headless` else visible); in server mode always "visible" (on the virtual screen). |
| 50 | `Browser.__enter__()` | Starts Playwright and opens a persistent browser context with a small disk cache (50 MB) and media cache (10 MB). Tries the user's profile, then a fresh temp profile if that fails, and for each tries Chrome, Edge (Windows only), then bundled Chromium. Adds off-screen position in background mode and server flags (no-sandbox) in server mode. Raises a `RuntimeError` with a friendly message if nothing starts. Sets a 15 s default timeout, records `bot_mode` on the context, and returns the context. |
| 89 | `Browser.__exit__()` | Closes the browser context and always stops Playwright. |
| 96 | `main_page()` | Returns the browser's first tab, or opens a new one if none exist. |
| 100 | `pause()` | Waits a random 1.5 to 4 seconds (via `runtime.wait`, so a stop request can interrupt it), to look less like a bot. |

### `backend/jobbot/automation/contacts.py`
**What it does:** Finds HR / recruiter contact details (emails, phones, LinkedIn profiles) for a job, from the best sources first: the job description, the job poster's profile/contact info/posts (as read by the Chrome extension), LinkedIn hiring posts, the company's own website, and finally Hunter.io. It filters hard: never guesses addresses, drops the candidate's own details, job-board addresses, placeholder addresses, general inboxes (info@, support@), toll-free and fake numbers, and addresses not on the company's domain. Each result says whether it is safe to email automatically.
**Used by / uses:** Used by `automation/outreach.py` and `api/routes/contacts.py`. Uses `automation/linkedin.py`, `automation/linkedin_public.py`, `integrations/hunter.py`, `core/config.py`.
**If something breaks here, you'd see:** The HR contacts list on a job is empty when the description clearly has an email; emails sent to the wrong inbox (info@, a job board, someone else's address from a shared post); the user's own email or phone showing up as a "contact"; console lines like "skipped x@y: a general inbox" for addresses that should have been kept.

| Line | Function / class | What it does |
|---|---|---|
| 16 | `EMAIL_RX`, `BAD_EMAIL`, `BAD_TLD`, `BOARD_DOMAINS`, `PLACEHOLDER_LOCALS`, `FREE_MAIL`, `PHONE_RX`, `PHONE_HINTS` (constants) | Patterns and block lists: email/phone regexes, words that mark useless addresses (noreply, support@, sales@...), image/script "endings" that are not real emails, job-board names (naukri, indeed...), template addresses (name@, you@), free mail providers, and words that must appear near a phone number (call, WhatsApp...). |
| 33 | `_own_details()` | Returns the candidate's own emails (profile personal email and `APPLY_EMAIL`) and the last 10 digits of their phone, so they are never listed as contacts. |
| 45 | `emails_in()` | Takes text and returns the unique, lowercased emails in it, skipping the candidate's own, bad ones, image-like endings, overlong ones, placeholder names and job-board domains. |
| 58 | `phones_in()` | Returns phone numbers in the text that start with `+` or have a hint word (call, WhatsApp...) in the 60 characters before them, normalised to `+<country><number>` (adds 91 to 10-digit Indian mobiles). Skips the candidate's own number and toll-free / fake numbers. |
| 78 | `_not_a_person()` | True for toll-free numbers (1800 / 1860) and made-up ones (few distinct digits, or runs like 1234567890 / 9876543210). |
| 85 | `_base()` | The name part of a domain: `careers.acme.co.in` -> `acme`, `mail.acme-group.io` -> `acme-group`. |
| 95 | `same_site()` | True when an email's domain has the same base name as the company website's domain. False if no website. |
| 102 | `_matches()` | True if the email's part before @ contains a 3+ letter part of the person's name (so the address likely belongs to them). |
| 109 | `ROLE_WORDS` (constant) | Words that make an address a team/role address (hr, jobs, info, contact, team...). |
| 113 | `_is_role_address()` | True for role addresses like careers@, hr.team@, talent-acquisition@ (checks whole words, so "tejashree" is not "hr"). |
| 120 | `JOB_WORDS`, `JOB_STARTS`, `NOT_JOB_WORDS` (constants) | Words that mark a hiring inbox (hr, jobs, recruit..., career...) and words that mark a general inbox nobody hiring reads (info, support, sales, billing...). |
| 132 | `is_job_contact()` | True for a hiring inbox or a person's own address; False for general inboxes like info@, support@, sales@. |
| 141 | `_name_from_email()` | Guesses a name from a first.last style address (`tejashree.patil@x.com` -> "Tejashree Patil"); "" for role addresses or single-word addresses. |
| 149 | `_text()` | Opens a URL in the Playwright page, waits, and returns the text of `selector` (or the whole body), up to 20000 characters; "" on error. |
| 160 | `_company_website()` | Browser-based fallback: opens the LinkedIn job, follows the company link to its About tab, finds the website link (unwrapping LinkedIn's redirect), and returns it with `https://` added if needed; None on failure. |
| 192 | `_site_emails()` | Reads the company home page and up to 3 more pages on the same host whose link mentions careers/jobs/contact/hiring/talent, collecting emails from text and `mailto:` links. Returns unique emails. |
| 212 | `_mailtos()` | Returns the addresses from all `mailto:` links on the current page; empty list on error. |
| 219 | `_domain_words()` | Words that identify the company's domain: company-name words of 4+ letters plus the website's first host label, minus generic words like "technologies", "solutions", "india". |
| 227 | `_website()` | Cleans the website URL the extension read: unwraps LinkedIn redirects, drops LinkedIn URLs (returns None), adds `https://` if missing. |
| 235 | `_post_contacts()` | From LinkedIn post text, keeps emails whose domain belongs to the company, or free-mail addresses with the company named within 400 characters before them; keeps phones only if the company is named within 400 characters. Returns at most 4. |
| 260 | `_hunter()` | Uses Hunter.io (if a key is set and searches remain): first the job poster's email by name (score 70+), else HR emails (score 60+, max 2), else company leaders (70+, max 1). Verifies each; only "valid" ones get `auto_send=True`. Returns [] on Hunter errors. |
| 290 | `_company_domain()` | True if an email is on the company's website domain or its domain contains a company-name word. |
| 296 | `find()` | Main entry. Given a page, a job and optional `linkedin_pages` (what the extension read), returns a ranked list of `{kind, value, source, name, title, auto_send, url}`. Order of sources: job description emails (hiring inboxes only) and phones; up to 2 job posters' profile, contact info and posts (an email from posts must match the poster's name or the company domain); then, only while no sendable email is found: finds the website, LinkedIn posts (max 20), company site emails (must be on the company's domain), and Hunter (only if job score >= `hunter_min_score`). Inner `add()` skips duplicates; `have_email()` checks for a sendable email; `rank()` sorts posters first, then job description, role addresses up, info@ style and unverified/free-mail addresses down, non-emails last. |

### `backend/jobbot/automation/linkedin.py`
**What it does:** Small LinkedIn helpers: builds LinkedIn job-search filter parameters and URLs, builds a job's link from its ID, unwraps LinkedIn's redirect links, and detects LinkedIn's sign-in/verification pages. It also turns words like "anywhere" or "global" into LinkedIn's "Worldwide".
**Used by / uses:** Used by `automation/linkedin_public.py`, `automation/agent.py`, `automation/contacts.py`, `pipeline.py`, `core/places.py` (the `WORLDWIDE` set). Uses `core/config.py` (`WORK_TYPES`).
**If something breaks here, you'd see:** Searches returning no jobs or jobs of the wrong type/experience/location; "Worldwide" searches treated as a city; company website links still pointing at linkedin.com/safety/go; the agent wrongly stopping with "LinkedIn logged you out".

| Line | Function / class | What it does |
|---|---|---|
| 9 | `GEO_IDS` / `WORLDWIDE` (constants) | LinkedIn's location IDs for India and Worldwide, and the words people use for "anywhere". |
| 14 | `search_location()` | Returns "Worldwide" if the place name is one of the "anywhere" words, else the trimmed name. |
| 18 | `search_params()` | Builds LinkedIn's search filters for one role and location: keywords (the role's titles joined with OR), location, posted-within time (`f_TPR`), job types, experience levels, work types (remote/hybrid/on-site), newest first, geoId when known, start offset, and `f_AL=true` for Easy Apply only. Returns a dict. |
| 41 | `unwrap_redirect()` | Turns a LinkedIn `/safety/go/?url=` or `/redir/redirect?url=` link into the real URL inside it; other URLs are returned unchanged. |
| 49 | `job_url()` | Returns `https://www.linkedin.com/jobs/view/<job_id>/`. |

### `backend/jobbot/automation/linkedin_public.py`
**What it does:** Searches LinkedIn jobs and reads job pages through LinkedIn's public "guest" pages, with plain HTTP requests and no sign-in. It parses the HTML with regexes into job cards and job details (title, company, location, description, and whether it is Easy Apply, an external company-site job, or closed). It can also find a company's website from its public LinkedIn page. The base URL can be pointed at a fake LinkedIn for end-to-end tests with `JOBBOT_LINKEDIN_BASE`.
**Used by / uses:** Used by `pipeline.py` (search and job details) and `automation/contacts.py` (company website). Uses `automation/linkedin.py` and `core/runtime.py`.
**If something breaks here, you'd see:** Discovery finds 0 jobs; errors like "LinkedIn answered 403"; jobs saved with empty title/company/description; every job marked "closed" (for example if LinkedIn changes its HTML class names); slow searches when LinkedIn rate-limits (429).

| Line | Function / class | What it does |
|---|---|---|
| 12 | `UA`, `BASE`, `SEARCH`, `POSTING`, `PER_PAGE` (constants) | Browser-like user agent, the LinkedIn base URL (overridable for tests), the guest search and job-posting API URLs, and 10 jobs per request. |
| 21 | `_get()` | Fetches a URL with a browser user agent. Returns the HTML on 200, "" on 404; on 429/5xx/999 waits 4, 8, 12 s and retries (4 tries in all); otherwise raises `RuntimeError("LinkedIn answered <code>")`. |
| 37 | `_text()` | Turns an HTML fragment into readable text: drops scripts/styles, turns line-break tags and list items into new lines/bullets, removes tags, decodes entities, tidies spaces. |
| 47 | `_first()` | Returns the text of the first element whose class list contains the given class; "" if none. |
| 53 | `parse_cards()` | Splits one page of search results into `<li>` blocks and returns cards `{job_id, title, company, location}` for blocks that contain a job ID. |
| 66 | `search()` | For one role and location, fetches result pages 10 jobs at a time (covering `max_pages` x 25 jobs, starting at `first_page`), checks for stop requests, de-duplicates by job ID, stops on a short page or no new jobs, waits 1 s between requests. Returns the list of cards. |
| 85 | `parse_job()` | Reads a public job page: `apply_type` is "closed" if it says "No longer accepting applications" or has no apply button, "easy" for Easy Apply, "external" for a company-site link. Also returns title, company, location, description (max 8000 chars) and an empty `external_url`. |
| 103 | `company_website()` | Opens the public job posting, follows its company link, finds the "about_website" link, unwraps LinkedIn's redirect, and returns the website URL; None if missing, still on linkedin.com, or on any error. |
| 121 | `get_job()` | Fetches one job by ID and returns `parse_job` output (or an empty "closed" record if the page is missing) plus `job_id` and its LinkedIn `url`. |

### `backend/jobbot/automation/outreach.py`
**What it does:** After applying to a job, this writes and sends a short personal note to the recruiter or hiring manager. It finds contacts (through `contacts.py`), saves them, emails the best published/verified address from the user's own Gmail with the job's resume attached, and prepares a ready-to-send WhatsApp message for phone numbers. It also sends the same note to another HR address the user picks, and one automatic follow-up email when nobody answered after some days. The `DRAFT_PROMPT` constant holds the rules for how the note is written.
**Used by / uses:** Used by `api/routes/contacts.py`, `api/routes/extension.py` (after an Easy Apply), `api/scheduler.py` (follow-ups). Uses `automation/contacts.py`, `ai/llm.py`, `ai/resume_parser.py`, `core/config.py`, `core/db.py`, `integrations/gmail.py`.
**If something breaks here, you'd see:** No recruiter email after applying, with messages like "Gmail cannot send yet", "today's email limit ... is reached" or "no resume is chosen for this job"; the same person emailed twice; emails missing the signature, the resume sentence, or the job ID in the subject; follow-ups never sent (or arriving as a new email instead of a reply in the thread).

| Line | Function / class | What it does |
|---|---|---|
| 19 | `DRAFT_PROMPT` (constant) | The LLM instructions for the note: a fixed email shape (greeting, who is writing, up to 3 matching bullet facts, why this company, one ask, the resume sentence, "Best regards,"), banned filler phrases, and a short WhatsApp version. The LLM returns `{subject, body, job_id}`. |
| 49 | `settings()` | Returns the outreach settings from settings.json with defaults: enabled, daily cap 10, channels email + WhatsApp, company website / post search / Hunter on, Hunter minimum score 80, follow-up after 6 days. |
| 55 | `signature()` | Builds the fixed email signature from the profile: full name, phone with country code, personal email, and LinkedIn / GitHub / Portfolio links when present. |
| 66 | `situation()` | Returns one sentence telling the LLM where the candidate stands (applied on the company site, just applied on LinkedIn, or not applied yet), so the note never claims more than is true. |
| 77 | `linkedin_id()` | Pulls the LinkedIn job ID out of the job's `linkedin.com/jobs/view/<id>` URL; "" for jobs found elsewhere. |
| 83 | `greet()` | If a name is known and the first line does not already contain the first name, replaces the greeting with "Dear <first>," (email) or "Hi <first>," (WhatsApp). |
| 93 | `RESUME_LINE` (constant) | The exact sentence "I have attached my resume for your reference." that every email must contain. |
| 96 | `short_role()` | Cuts a job title at " - ", " / ", en/em dashes or "\|" to get the role as a person would say it ("AI Python Developer / ... - Immediate Joiners" -> "AI Python Developer"). |
| 103 | `email_subject()` | Builds the subject "Application: <role> (Job ID <id>) - <name>", dropping parts until it fits in 90 characters. |
| 115 | `education_line()` | Returns the first education entry that has a school as "degree field, school, end year[, still studying]", or "not given". |
| 125 | `draft()` | Asks the LLM to write the note for a channel and recipient (job, description up to 3000 chars, resume text up to 4000, education, contact details). Then fixes it up: the right greeting, adds a "Role: ... (Job ID ...)" line if the role or ID is missing, makes sure the exact resume sentence is there (removing the AI's own version), replaces "I am writing to apply for", turns "Hi Hiring Team" into "Dear Hiring Team", puts a blank line above the closing and around bullet points, and appends the signature. For WhatsApp, appends LinkedIn/portfolio links and cuts to 600 chars. Returns `{subject, body}`. |
| 165 | `job_resume()` | Returns the resume file chosen for the job (only if it really exists in the resumes folder), or the user's only resume if there is exactly one; None otherwise. |
| 174 | `after_apply()` | Entry point after applying. Returns "off" if outreach is disabled; otherwise opens a DB connection and runs `_run`. Never raises: any error becomes a "failed" outcome with a message. Returns `{outcome, message}`. |
| 193 | `_run()` | Calls `contacts.find`, merges in contacts saved earlier for this job, saves all contacts to the DB, then splits them into sendable emails, phones and poster profiles. Emails the best sendable address with `send_email`. For the best phone (if not contacted yet) drafts a WhatsApp note and logs it as "ready" for the user to send from the app. Returns the outcome (sent, phone, none, ...). Inner `record()` writes an outreach log row. |
| 248 | `send_email()` | Emails one contact for one job. Stops early with "already" (this address already contacted for this job), "no_resume", "no_gmail" (no send permission) or "limit" (daily cap reached). Reuses the earlier note for this job if one was sent (`earlier_email`), else drafts a new one. Sends via Gmail with the resume attached and logs the result (with Gmail thread and message IDs for follow-ups). Returns `{outcome, message}`. |
| 289 | `earlier_email()` | Looks up the first email already sent for this job; returns the same subject and body with only the greeting changed to this person's name (from the contact, or a first.last address) or "Hiring Team". None if nothing was sent. |
| 308 | `send_to()` | Used when the user picks one of the found emails for a job in the app. Only accepts an address already saved as a contact for this job (never a typed or guessed one), loads the job's resume info and profile, and calls `send_email`. |
| 331 | `FOLLOW_UP_WINDOW` (constant) | Emails older than 30 days are never followed up. |
| 334 | `follow_ups_due()` | SQL query: sent recruiter emails at least `days` old (and under 30 days), whose job is still at "applied" with no later stage, that are not follow-ups themselves and have no follow-up sent or skipped yet. Returns them as dicts with the job title. |
| 349 | `follow_up_note()` | Builds a short follow-up reply: the same greeting as the first email, the date it was sent, the role and company, the signature, and a subject starting with "Re:". |
| 362 | `send_follow_ups()` | Sends due follow-ups, only when outreach is on, follow-up days > 0, and Gmail can both send and read (so replies are noticed). Stops at the daily cap. For old emails without a saved thread, looks them up in Gmail Sent; if not found, logs a "skipped" follow-up. Sends each follow-up as a reply in the same thread and logs sent/failed. Returns the recipients followed up. |

### `backend/jobbot/automation/remote_agent.py`
**What it does:** The Easy Apply "brain" for the Chrome extension. The extension sends a numbered snapshot of the LinkedIn Easy Apply dialog; this file asks the LLM what to do and returns actions (fill, select, check, click...) for the extension to perform in the user's own Chrome. It reuses the browser agent's prompt rules and helpers (`RemoteAgent` is a subclass of `Agent` without a browser), keeps each application as an in-memory session, and records the final result (applied, failed, needs_answer, needs_human) on the job.
**Used by / uses:** Used by `api/routes/extension.py`. Uses `automation/agent.py` (prompt, constants, `Agent` class), `automation/snapshot.py`, `ai/answers.py`, `ai/llm.py`, `core/config.py`, `core/db.py`, `integrations/telegram_questions.py`.
**If something breaks here, you'd see:** The extension stuck on an Easy Apply form or ending with "The bot went in circles on this form"; jobs going to needs_answer with a new question in the app (and on Telegram); applications forgotten after 30 idle minutes; the extension clicking "Follow company" instead of submitting; jobs marked applied but no log in the user's logs folder.

| Line | Function / class | What it does |
|---|---|---|
| 17 | `EASY_APPLY_PROMPT` (constant) | A shorter prompt just for LinkedIn Easy Apply dialogs (the actions the extension can do, including `uncheck`), followed by `FILLING_RULES` from `agent.py`. |
| 43 | `CLIENT_ACTIONS`, `PAGE_CHANGING`, `SESSION_MINUTES`, `_sessions`, `_lock` | The actions the extension can perform; actions after which the batch ends (click, press); the 30-minute idle timeout; the in-memory session table and its thread lock. |
| 50 | `RemoteAgent` (class) | One Easy Apply application driven step by step by the extension (subclass of `Agent`, but with no browser page). |
| 53 | `RemoteAgent.__init__()` | Stores user, job, resume path (from the resumes folder), settings, resume info, profile, `APPLY_EMAIL`, and fresh step counters/history. Does not open a browser or keep a DB connection (one is opened per request). |
| 73 | `RemoteAgent._system()` | The system prompt: `EASY_APPLY_PROMPT` (which ends with the filling rules) followed by `Agent._facts()` (profile, pay figures, resume). |
| 79 | `RemoteAgent.step()` | Public per-request call: opens a DB connection, runs `_step` with the page snapshot and the results of the last actions, and always closes the connection. Returns `{"actions": [...]}` or a finished `{"status", "reason"}`. |
| 90 | `RemoteAgent._step()` | Adds the last actions and their results to the history, cleans the snapshot, finishes as "applied" if Submit was clicked and a confirmation is visible, or "needs_human" on a CAPTCHA phrase. Then up to 3 tries: stops with "failed" past `agent_max_steps`, asks the LLM (purpose "form"), stores the memo, detects loops (warning the second time, needs_human the third), and turns the reply into extension actions with `_plan`. If nothing is ready, returns a 1-second wait action. |
| 138 | `RemoteAgent._plan()` | Converts the LLM's actions: "done" is accepted only after Submit or a confirmation; "failed" and "need_human" finish the session; "ask_user" uses a saved answer if one exists (fed back as a note), otherwise opens a question in the DB, sends it to Telegram, and finishes as "needs_answer". Drops actions the extension cannot do, forces uploads to the resume, refuses password placeholders, fills in `{{EMAIL}}`, turns a click on a checkbox into check/uncheck, marks Submit clicks, and stops after a page-changing action. Returns (actions or a finished result, ask_again). |
| 197 | `RemoteAgent.finish()` | Records the result on the job in the DB (status, error, attempts +1 unless needs_answer/scored/manual, `applied_by="bot"` when applied, clears priority), writes a JSON log to the logs folder (marked "via chrome extension"), closes the DB, removes this session, and returns `{status, reason}`. |
| 225 | `_is_box()` | True if a snapshot element is a checkbox, radio button or switch. |
| 230 | `_clean_snapshot()` | Sanitizes the snapshot sent by the extension: at most 200 elements with an integer `i` and only simple value types, URL up to 500 chars, title 200, at most 10 errors of 250 chars, text up to 4000 chars. |
| 243 | `start()` | Creates a `RemoteAgent` for a job, gives it a random session ID, drops expired sessions, stores it, and returns the ID. |
| 252 | `get()` | Returns the session for an ID, but only if it belongs to this user (after dropping expired ones); otherwise None. |
| 259 | `busy_jobs()` | Returns the job IDs this user currently has an Easy Apply session open for. |
| 264 | `_expire()` | Deletes sessions untouched for 30 minutes (for example Chrome closed mid-form); the job stays queued. |

### `backend/jobbot/automation/snapshot.py`
**What it does:** Turns the current web page into a compact, numbered list of interactive elements (inputs, selects, buttons, links, checkboxes...) plus visible error messages and page text, which is what the LLM "sees". It runs a JavaScript function in the page that focuses on the open dialog if there is one, works out each field's label, group, value, options, required flag, number limits and hints, and tags each element with a `data-aj-idx` number so actions can find it again. It also detects CAPTCHAs. The Chrome extension builds the same kind of snapshot on its side.
**Used by / uses:** Used by `automation/agent.py` and `automation/remote_agent.py` (`CAPTCHA_PHRASES`). Uses no other project files.
**If something breaks here, you'd see:** The bot not "seeing" a field or button (so it never fills it), filling the wrong field because labels are wrong, clicks failing because `data-aj-idx` is missing, or the bot stopping for a CAPTCHA that is not there (or missing a real one).

| Line | Function / class | What it does |
|---|---|---|
| 4 | `_SNAPSHOT_JS` (constant) | The JavaScript run in the page. Removes old index tags; picks the last visible dialog that has form controls, else the whole page; finds visible, enabled interactive elements (hidden file inputs and checkboxes count if their label is visible); keeps fields first, then buttons, then links, up to the limit; for each records tag, type, role, label, text, group, checked/selected, placeholder, required, accepted file types, current value, select options (max 60), expanded/invalid flags, numeric flag and min/max/length/pattern limits, and hint text; sets `data-aj-idx`. Also collects up to 10 visible error messages and the trimmed page text. |
| 101 | `take()` | Runs the snapshot script on a Playwright page (default at most 150 elements and 3000 characters of text) and returns the snapshot dict. |
| 105 | `describe()` | Formats a snapshot as text for the LLM: URL, title, whether it is inside a dialog, error messages, one line per element (`[i] tag {attributes}`), and the visible text. |
| 118 | `CAPTCHA_PHRASES` (constant) | Phrases like "verify you are human" or "press and hold" that mean a CAPTCHA is showing. |

### `backend/jobbot/integrations/__init__.py`
**What it does:** An empty file. It only marks the `integrations` folder as a Python package so `from jobbot.integrations import gmail` works.
**Used by / uses:** Every `from jobbot.integrations import ...` line relies on it; it imports nothing.
**If something breaks here, you'd see:** Only if deleted or broken: `ModuleNotFoundError` / `ImportError` for `jobbot.integrations` at startup.

(No functions or classes.)

### `backend/jobbot/integrations/gmail.py`
**What it does:** Everything to do with the user's Gmail: connecting it (Google login on the desktop or through the web app), checking which permissions were granted (send, and read only if reply detection is on), sending recruiter emails with attachments (also as a reply in an existing thread for follow-ups), searching the inbox, finding an email in Sent, and pulling verification codes / links / usernames / temporary passwords out of account emails. Each user has their own `token.json`, and each thread gets its own Gmail connection because Google's HTTP client is not safe to share between threads.
**Used by / uses:** Used by `automation/agent.py` (verification emails), `automation/outreach.py` (sending, follow-ups), `integrations/mailer.py` (owner's Gmail for sign-up codes), `ai/replies.py` (reply detection), `api/scheduler.py`, `api/routes/setup.py`, `api/routes/tracker.py`, `api/routes/admin.py`, `scripts/gmail_auth.py`. Uses `core/config.py` and `core/runtime.py`.
**If something breaks here, you'd see:** "Gmail sending is not allowed yet: click Connect Gmail again", "Gmail login expired: click Connect Gmail on the Setup page", or "Gmail API is switched off in your Google Cloud project"; recruiter emails not sent; follow-ups arriving as new emails instead of replies; the agent waiting 150 s and reporting "no new verification email arrived"; reply detection on the Tracker never finding replies.

| Line | Function / class | What it does |
|---|---|---|
| 16 | `READ_SCOPE`, `SEND_SCOPE`, `EMAIL_SCOPE`, `SCOPES`, `CREDENTIALS` (constants) | The Google permission names; the default request is send + "which address" only; `CREDENTIALS` is the Google Cloud app file `credentials.json` in the app data folder. |
| 23 | `token_path()` | Returns the current user's Gmail login file (`<workspace>/token.json`). |
| 31 | `_services` / `_login_version` | Per-thread cache of Gmail connections per user, and a counter bumped whenever a user's login changes so every thread reconnects. |
| 35 | `_forget()` | Bumps the current user's login version, so cached Gmail connections are rebuilt with the new login. |
| 39 | `authorize()` | Returns Gmail credentials: uses the saved token if valid, refreshes it if expired (saving the new one). If that fails and `interactive` is False, raises "Gmail login expired". Otherwise runs the desktop Google login in the browser using `credentials.json` and saves the token. |
| 67 | `web_ready()` | True if `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET` are set, so Gmail can be connected through the web app. |
| 74 | `_web_flow()` | Builds a Google OAuth web flow with those client details, asking for send scopes plus read access when `read` is True. |
| 84 | `web_auth_url()` | Returns the Google consent page URL (offline access, always asks consent) the user is sent to. |
| 90 | `web_finish()` | After Google redirects back: exchanges the code for a token, saves it as the user's `token.json`, resets cached connections, looks up the Gmail address, saves it to `gmail_account.txt`, and returns it. |
| 105 | `account_file()` | Returns the path of `gmail_account.txt` in the user's data folder (holds the connected address). |
| 109 | `connect_account()` | Desktop way to connect: runs the Google login (adds read access if `read=True`), resets connections, looks up and saves the address. If the Gmail API is disabled in the Google project, raises a message with the link to enable it. |
| 130 | `_granted()` | Returns the list of permissions saved in `token.json` (empty if not connected). |
| 137 | `can_send()` | True if the saved login includes permission to send email. |
| 142 | `can_read()` | True if the saved login includes read access (needed for reply detection). |
| 147 | `_execute()` | Runs a Gmail request; on "too many requests" (429, or 403 rateLimitExceeded) waits 4, 8, 16... up to 60 s and retries, up to 5 tries; other errors are raised. |
| 160 | `search()` | Runs a Gmail search query and returns messages newest first as `{id, thread_id, from, subject, received, text}`. `skip(id)` can leave out already-read messages without downloading them. |
| 178 | `build_email()` | Builds an email with To/From/Subject, its own Message-ID, optional In-Reply-To/References (for replies), plain text body, optional HTML version, and file attachments with guessed types. |
| 205 | `send_email()` | Sends an email from the connected Gmail (raises if send permission is missing), optionally inside an existing thread. Returns `{id, thread_id, message_id}` (the Message-ID as Gmail stored it if read access allows, else the one it set). |
| 220 | `_header()` | Reads one header of a sent message from Gmail; needs read access, returns "" otherwise or on error. |
| 233 | `find_sent()` | Searches Sent for an email to `to` with exactly this subject and returns the oldest match's `{thread_id, message_id}`, or None. |
| 249 | `connected_account()` | Returns the connected Gmail address, or "" if there is no token or no saved address. |
| 255 | `_gmail()` | Returns this thread's Gmail API connection for the current user, building a new one (with a 60 s request timeout, non-interactive login) if none exists or the login changed. |
| 271 | `_body_text()` | Walks a Gmail message's parts and returns (plain text, HTML) decoded from base64. |

### `backend/jobbot/integrations/hunter.py`
**What it does:** A small client for the Hunter.io API, used as the last source of recruiter emails when free sources found nothing. It can find one person's email by name, list a company's HR emails, list founders/leaders, verify an email, and report how many searches are left this month. It only works when `HUNTER_API_KEY` is set on the Setup page.
**Used by / uses:** Used by `automation/contacts.py` and `api/routes/setup.py`. Uses `core/config.py`.
**If something breaks here, you'd see:** "Hunter: no searches left this month", "Hunter monthly limit reached" or "Hunter 401: ..." in the console; no Hunter-sourced contacts on high-score jobs; the Setup page failing to show Hunter usage.

| Line | Function / class | What it does |
|---|---|---|
| 14 | `HunterError` (class) | Exception for any Hunter problem (no key, limit reached, API error). |
| 18 | `enabled()` | True if a Hunter API key is saved. |
| 22 | `_get()` | Calls a Hunter API path with the key; raises `HunterError` if there is no key, on 429 (monthly limit), or on any 4xx/5xx (with Hunter's error details). Returns the response's `data`. |
| 35 | `account()` | Returns the plan name, reset date, and searches/verifications used and available (free to call). |
| 43 | `searches_left()` | Returns available minus used searches. |
| 48 | `find_person()` | Finds one person's email at a domain by first and last name (needs a real last name, not an initial). Returns `{email, score, position, name}` or None. |
| 60 | `hr_emails()` | Domain search in Hunter's HR department; returns emails sorted with recruiting/talent/HR positions first, then by confidence. |
| 75 | `LEADER_WORDS` (constant) | Job-title words for leaders (founder, CEO, CTO, head, director...). |
| 78 | `leaders()` | Domain search for senior/executive personal emails whose position has a leader word; founders/CTO/engineering first, then by confidence. |
| 92 | `verify()` | Verifies one email (uses one verification credit) and returns its status: 'valid', 'accept_all', 'invalid', 'unknown', ... |

### `backend/jobbot/integrations/mailer.py`
**What it does:** Sends account emails (sign-up and password-reset codes) to people signing in to the AutoApply website. It tries Resend first (if configured), then the owner's connected Gmail, then prints the code to the server console in development or for the owner's own first sign-up. If nothing can send, it raises a friendly "not open yet" error.
**Used by / uses:** Used by `api/routes/auth.py`. Uses `core/accounts.py`, `core/config.py`, `integrations/gmail.py`.
**If something breaks here, you'd see:** People never receive their sign-up / reset code; "Sign-up by email is not open yet" shown on the sign-up page; "Resend could not send the email" errors; "Sign-up code not sent: no email sender" in the server log.

| Line | Function / class | What it does |
|---|---|---|
| 16 | `NotConfigured` (class) | Error meaning this server has no way to send email yet; its message is shown to visitors. |
| 20 | `_content()` | Builds the subject ("<code> is your AutoApply code"), plain text and a designed HTML version of a sign-up or password-reset code email (code expires in 10 minutes; links to `PUBLIC_URL` if set). |
| 58 | `_resend()` | Sends through the Resend API if `RESEND_API_KEY` and `RESEND_FROM` are set; returns False if not configured, raises on a Resend error. |
| 69 | `_owner_gmail()` | Sends through the owner's connected Gmail (switches to the owner's workspace); returns False if that Gmail cannot send. |
| 78 | `send_code()` | Normalises the address, builds the email, and tries Resend, then the owner's Gmail, then printing the code (when `DEV_PRINT_CODES=1`, or when the address is the owner's). Otherwise prints a hint and raises `NotConfigured`. |

### `backend/jobbot/integrations/notify.py`
**What it does:** Alerts. `alert()` prints a message (so it appears in the Activity log) and, if Telegram is connected, sends it there too. `_tg()` gives the Telegram address, which `telegram_questions.py` also uses to send new application questions. (Until 4 Nov 2026 it also held the old agent's "waiting for you" prompts; those were removed.)
**Used by / uses:** Used by `pipeline.py` (end-of-run summary, crashes), `ai/replies.py`, `ai/resume_parser.py`, `api/routes/community.py`, `api/routes/setup.py` (Test Telegram), `integrations/telegram_questions.py`. Uses `core/config.py` (the Telegram keys).
**If something breaks here, you'd see:** No Telegram messages ("[telegram] failed to send: ..." in the Activity log); the Setup page's Telegram test does nothing.

| Line | Function / class | What it does |
|---|---|---|
| 12 | `_tg()` | Returns the Telegram bot API URL and chat ID if both `TELEGRAM_BOT_TOKEN` and `TELEGRAM_CHAT_ID` are set, else (None, None). |
| 18 | `alert()` | Prints `[ALERT] message`, and if Telegram is set up sends it there (as a photo caption when a picture path is given, plus a full text message if it is long). Telegram errors are printed, not raised. |

### `backend/jobbot/integrations/telegram_questions.py`
**What it does:** When the Chrome extension meets a new application question, this sends it to the user's Telegram (options become tap-to-answer buttons). Later it reads Telegram replies and saves them as answers exactly like the Questions page does: the answer is reused on future forms, can fill a profile field, and the stopped job goes back in line. It keeps a small state file of the last 50 questions sent and the Telegram update offset.
**Used by / uses:** Used by `automation/remote_agent.py` (`send`) and `api/scheduler.py` (`collect`). Uses `integrations/notify.py` (`_tg`), `core/config.py`, `core/db.py`, `core/profile_sync.py`.
**If something breaks here, you'd see:** Questions never arriving on Telegram; replies on Telegram not showing up as answers on the Questions page; the job staying at needs_answer after you replied; no "Saved: ..." confirmation message back on Telegram.

| Line | Function / class | What it does |
|---|---|---|
| 13 | `STATE` (constant) | Name of the state file `telegram_questions.json` (next update offset, and message ID -> question). |
| 16 | `_state()` | Reads the state file from the user's config folder; returns an empty state if missing or broken. |
| 23 | `_save()` | Writes the state file, keeping only the latest 50 question messages. |
| 30 | `send()` | If Telegram is connected, sends "New question for <job> at <company>" with the question (and up to 12 options as reply buttons), and remembers the message ID for that question. Returns True if sent. |
| 53 | `collect()` | Reads new Telegram updates from the user's chat (ignoring commands starting with "/"). A reply to a question message answers that question; a plain message answers the latest question still open. Saves the answer to the DB, fills the matching profile field, sends a "Saved: ..." confirmation, and returns how many answers were saved. Always saves the new offset. |

### `backend/jobbot/pipeline.py`
**What it does:** The job-hunting pipeline. "Discover" searches LinkedIn's public job search for every role and location in the user's resume settings, drops jobs whose titles or required years do not fit, opens each new job page, saves it in the database, and has the LLM score how well it matches a resume. Good Easy Apply matches wait in the queue for the Chrome extension; company-site matches go on the "Apply yourself" list. "Apply" now only tells the Chrome extension to start. It also re-scores waiting jobs after settings change, removes waiting jobs that no longer fit the chosen places or years, and picks which jobs to apply to today within per-resume limits.
**Used by / uses:** Used by `cli.py`, `api/state.py` (background runs), `api/routes/extension.py` (`pick_jobs`), `api/routes/resumes.py` (`drop_outside_places`). Uses `automation/linkedin.py`, `automation/linkedin_public.py`, `automation/browser.py` (`pause`), `ai/scorer.py`, `ai/resume_parser.py`, `ai/llm.py`, `core/config.py`, `core/db.py`, `core/places.py`, `core/runtime.py`, `core/accounts.py`, `integrations/notify.py`, `api/routes/extension.py`.
**If something breaks here, you'd see:** A run that finds "0 jobs listed" or "No jobs were listed for any search"; jobs stuck at status "new" with no score; good jobs hidden as "filtered" (too senior, low score, outside the places you search now); the Easy Apply queue running dry; "Run crashed: ..." or "Run paused: ..." alerts; "Connect the AutoApply Chrome extension on Setup to Easy Apply" when applying.

| Line | Function / class | What it does |
|---|---|---|
| 15 | `blocklist_path()` | Returns the user's `blocklist.txt` (companies/words to skip) in their workspace. |
| 19 | `status_after_scoring()` | Decides a scored job's status: "filtered" if too senior or the score is below `min_match_score` (65 by default); "manual" (Apply yourself) if Easy Apply only is on and the job is not Easy Apply; otherwise "scored" (the bot applies). |
| 29 | `candidate_note()` | Builds one line about the candidate for the scorer: student status (degree, field, graduation) if studying, years of experience, and the highest `max_years` across roles. |
| 41 | `WIDER_HOURS` / `DEEP_PAGES` (constants) | A search that finds nothing is retried over the last 7 days; when no new Easy Apply job turns up, Easy Apply results are read up to 6 pages deep. |
| 45 | `_search()` | For one role and location: first searches with LinkedIn's Easy Apply filter (recording those job IDs), then all jobs, and returns Easy Apply cards first followed by the rest without duplicates. |
| 56 | `WAITING` (constant) | Statuses that count as "still waiting" (scored, manual, reserve, needs_answer, needs_human, failed). |
| 59 | `drop_outside_places()` | After resume settings change: for waiting jobs not chosen by the user (no priority), marks as "filtered" those asking for more years than the role now allows, and those outside every place the role searches now (unless found by a place still in the list or the location fits, using `places` learned from earlier jobs). Returns how many were dropped. |
| 97 | `discover()` | The main search. Loads roles, the resume index and blocklist; drops jobs that no longer fit; sets a goal from the daily cap and `site_jobs_per_easy`; searches every role and location (retrying over 7 days when empty). Inner `add()` saves title-filtered cards as "filtered" and keeps the rest as candidates. If no new Easy Apply job was found, searches deeper. Then opens up to a limit of job pages (Easy Apply first), marks closed / filtered (title, blocklist, years) / duplicate jobs, and saves each job. Scores all "new" jobs with the LLM and sets score, required years, best resume, reason and status. Runs the place check again and fills the "Apply yourself" list (`db.list_site_jobs`). Returns how many job pages were opened. |
| 230 | `rescore()` | For jobs at "scored" or "new": re-applies the title/blocklist/years filters (marking filtered ones), re-scores the rest with the LLM and sets their status; if the AI call returns nothing for a job it stays "scored" with its old score. Returns `{checked, filtered_by_rules, rescored}`. |
| 266 | `pick_jobs()` | Takes jobs sorted best first and returns at most `cap` of them, skipping any whose resume already reached its daily limit (counting `used` applications already sent today). |
| 281 | `run()` | Public entry: clears this user's stop flag, marks that a run is in progress (so Stop can end it even mid-wait), runs `_run`, and always resets the flag. |
| 290 | `_run()` | Loads settings and roles (fails fast on config errors), runs `discover` if asked; for apply, asks the Chrome extension to start (`extension.request_start`) if it is connected, otherwise prints how to connect it. Handles Stop ("Stopped."), LLM quota exhaustion ("Run paused") and crashes ("Run crashed", with traceback). Ends with a summary alert (jobs opened, applied today by bot and by you, waiting count, next top 3 jobs). The alert's Needs you / Waiting for your answer / Failed numbers are the jobs' current counts from `db.counts`. Returns `{"opened": n}`. |

### `backend/scripts/gmail_auth.py`
**What it does:** A one-time command-line script to connect Gmail on a local install. It runs the Google login in the browser (using `credentials.json`), saves `token.json`, and prints the connected address with a reminder that `APPLY_EMAIL` in `.env` must be the same address.
**Used by / uses:** Run by hand (`python scripts/gmail_auth.py`); nothing imports it. Uses `integrations/gmail.py` (`authorize`).
**If something breaks here, you'd see:** "Missing ...credentials.json. See SETUP.md step 3." or a Google login error in the terminal; no `token.json` created, so the app later says Gmail is not connected.

(No functions or classes: the whole file is a top-level script.)

### `backend/scripts/telegram_chat_id.py`
**What it does:** A one-time helper to find your Telegram chat ID. After you put `TELEGRAM_BOT_TOKEN` in `.env` and message your bot, it reads the bot's recent messages, prints `TELEGRAM_CHAT_ID=<id>` lines for each chat, and sends a "AutoApply connected." test message to the first one.
**Used by / uses:** Run by hand; nothing imports it. Uses `core/config.py` (only to load `.env`).
**If something breaks here, you'd see:** "Set TELEGRAM_BOT_TOKEN in .env first.", "Telegram error: ... Check the token.", or "No messages found. Open your bot in Telegram, press Start, send 'hi'..." in the terminal; without the chat ID, no Telegram alerts or questions are ever sent.

(No functions or classes: the whole file is a top-level script.)

### `backend/scripts/test_all.py`
**What it does:** Runs the whole test suite and prints a short PASS/FAIL report: unit tests, the end-to-end browser tests (web app, Chrome extension, a new user start to finish), and with `--docker` the server image test. `--unit` runs only the fast unit tests. It exits with code 1 if any suite failed and prints the last part of each failing suite's output.
**Used by / uses:** Run by hand from `backend/`; nothing imports it. Runs the test modules in `tests/` and `tests_e2e/` through `python -m unittest`.
**If something breaks here, you'd see:** A "FAIL" line for a suite and its error output at the end; "N suite(s) failed. See details above and tests_e2e/artifacts/."; exit code 1 (failing CI or scripts that depend on it).

| Line | Function / class | What it does |
|---|---|---|
| 17 | `BACKEND` (constant) | The `backend/` folder, used as the working directory for the tests. |
| 20 | `run()` | Runs one suite with `python -m unittest <args>` in `backend/` (with extra environment variables if given), and returns (a one-line summary like "Ran 120 tests OK", passed?, seconds taken, full output if it failed). |
| 31 | `main()` | Builds the suite list from the command-line flags (`--unit`, `--docker`), runs each, prints PASS/FAIL with times, prints the last 6000 characters of output for failures (without `[ALERT]` lines), and exits 0 if all passed, else 1. |



### `extension/background.js`
**What it does:** The brain of the Chrome extension. It runs in the background, checks in with AutoApply every minute, and when told to start it takes the waiting Easy Apply jobs one by one, opens each in its own (usually minimized) LinkedIn window, and asks the server step by step what to click and type. After a successful application it can also read the hiring team's LinkedIn pages and send them to AutoApply so the recruiter can be emailed.
**Used by / uses:** Loaded by Chrome as the extension's service worker; `extension/popup.js` talks to it with `chrome.runtime.sendMessage`. It loads `extension/snapshot.js` and `extension/page.js` and runs their functions inside the LinkedIn tab. It calls the server's `/api/ext/*` routes (heartbeat, me, next, step, finish, resume, signed-in, contacts, disconnect).
**If something breaks here, you'd see:** Pressing Start on the Dashboard does nothing (no check-in, or Dashboard says the extension has not been seen). Jobs stay "queued" forever, or every job ends as "failed" with "the LinkedIn page did not answer" / "the Easy Apply form did not open". Extra LinkedIn windows or tabs pile up, or the recruiter is never emailed after applying.

| Line | Function / class | What it does |
|---|---|---|
| 5 | `STEP_LIMIT` / `state` (constants) | `STEP_LIMIT = 60` is the most form steps one application may take. `state` holds whether the queue is running, whether Stop was pressed, the current status text, current job, how many were applied this session, and the last 40 log lines. |
| 8 | `sleep()` | Takes milliseconds and returns a promise that resolves after that long; used for every wait. |
| 12 | `log()` | Adds a time-stamped line to `state.log` (keeps only the last 40) and queues the plain line in `outbox` to be sent to the Dashboard at the next check-in. |
| 18 | `setStatus()` | Sets the current status text, logs it, and immediately calls `checkIn()` so the Dashboard sees the change. |
| 24 | `settings()` | Reads `site` (AutoApply address), `key` (connection key) and `show` ("Show the LinkedIn tab") from Chrome's local storage. |
| 31 | `checkIn()` | Does nothing if there is no key. Otherwise sends `POST /api/ext/heartbeat` with running/status/new log lines/extension version. If the answer says `stop` it sets the stop flag; if it says `start` and the queue is idle it calls `runQueue()`. On a network error the log lines are put back in the outbox and the error is swallowed (next minute tries again). |
| 46 | `pause()` | Waits the given number of seconds one second at a time, checking in every 5 seconds, and ends early when Stop is pressed. Used for the human-like gap between applications. |
| 53 | `api()` | Calls a AutoApply URL with the saved site and `Bearer` key, sending JSON if given. Throws "Not connected" if no site/key, a clear message on 401 (bad key), or the server's `detail` on other errors; returns the parsed JSON. |
| 73 | `workTab()` | Looks up the extension's remembered LinkedIn tab id in local storage and returns that tab, or null if it no longer exists. |
| 78 | `chrome.runtime.onStartup` listener (forget tab) | When Chrome starts, forgets the saved work tab id (tab numbers restart, so the old id might now be one of your own tabs). |
| 82 | `chrome.tabs.onCreated` listener | When LinkedIn opens a new tab from the extension's work tab (a company page, an Apply link), closes it immediately and logs it, so the bot stays in one tab. Tabs you open are never touched. |
| 94 | `lighten()` | Adds a Chrome network rule (id `LIGHT_RULE = 1`) that blocks images, video and fonts for the work tab only, and mutes it, to save laptop resources. |
| 102 | `rest()` | Points the work tab at `about:blank` between applications so LinkedIn's scripts are not running during the pause. |
| 109 | `openJob()` | Opens a job URL in the work tab: reuses the existing tab (setting its window normal or minimized depending on `show`) or creates a new unfocused window. Saves the tab id, applies `lighten()`, loads the URL, waits for it to load plus 3 seconds, and returns the tab id. |
| 126 | `closeWorkTab()` | When the queue finishes: forgets the tab id, removes the blocking rule, and closes the extension's window (or just its tab if the window has other tabs). |
| 136 | `visit()` | Loads a URL in the given tab, waits for it to finish loading, then waits an extra `wait` ms (default 3 s). Used when reading recruiter pages. |
| 142 | `waitForLoad()` | Returns a promise that resolves when the tab reports "complete" or after 30 s, whichever comes first. Also checks immediately in case it already finished, but never counts the blank resting page as loaded. |
| 157 | `run()` | Runs one of the `page.js`/`snapshot.js` functions inside the tab with `chrome.scripting.executeScript` and returns its result. If the page does not answer within `RUN_LIMIT` (30 s) it throws "the LinkedIn page did not answer", so the job fails instead of the queue freezing. |
| 170 | `readJobPage()` | Polls `JOBBOT_PAGE_STATE` up to 12 times (once a second) until the page shows signed out, Easy Apply, an external Apply, closed, or already applied. If nothing shows, un-minimizes the window (without focus), reloads once and tries again. Returns the last page state. |
| 192 | `applyOne()` | Applies to one job from `/api/ext/next`. Opens the job, reads the page and reports `signed_out`, `closed`, `external` or `failed` via `/api/ext/finish` when it cannot apply; otherwise tells the server LinkedIn is signed in, clicks Easy Apply, waits for the dialog, then loops up to 60 steps: check in (to hear Stop), snapshot the page, send it to `POST /api/ext/step`, and run the returned actions with `JOBBOT_ACT` (fetching the resume file first if an upload is needed). When the server returns a final status it is returned (and on `applied` the recruiter is read). If AutoApply is unreachable it waits up to 120 s and returns `retry` or `offline`; other errors finish the job as `failed`. |
| 196 | `finish()` (inside `applyOne`) | Small helper: sends `POST /api/ext/finish` with the session, a status and a reason, and returns the server's answer. |
| 258 | `unreachable()` | Returns true when an error is a `TypeError` about fetch/network, which means AutoApply could not be reached at all (as opposed to answering with an error). |
| 261 | `waitForJobBot()` | Every 5 seconds, up to `seconds`, tries `GET /api/ext/me`; returns true as soon as AutoApply answers (even with an error), false if it never does or Stop is pressed. |
| 273 | `readRecruiter()` | Only if recruiter emails are enabled for this job. Revisits the job page, reads the hiring team, and for each person reads their profile, contact info and recent posts. Then reads the company's website link from its LinkedIn About page and, if enabled, searches LinkedIn posts for "<company> hiring" from the past month. Errors stop the look-up early but whatever was gathered is still sent to `POST /api/ext/contacts`, where the server finds and emails the recruiter. |
| 313 | `runQueue()` | The main loop (does nothing if already running). Reads settings, calls `/api/ext/me` for today's count and delay range, then repeatedly asks `POST /api/ext/next` for a job and calls `applyOne()`. Updates the toolbar badge on each `applied`; stops on signed out, AI quota paused, offline, three connection drops in a row, Stop, or an empty queue. Between jobs it rests the tab and pauses a random time between the delay limits. Always closes the work tab and checks in at the end. |
| 350 | `chrome.runtime.onMessage` listener | Answers the popup: `checkin` runs a check-in, `disconnect` stops and tells the server via `/api/ext/disconnect`, `stop` sets the stop flag, `state` returns the current state, `me` returns `/api/ext/me` or an error. |
| 361 | `chrome.alarms` check-in | Creates a once-a-minute alarm `jobbot-check-in` that calls `checkIn()`; this is how Start on the Dashboard reaches the extension within a minute. |
| 363 | `chrome.runtime.onStartup` listener (check in) | Checks in as soon as Chrome starts. |

### `extension/page.js`
**What it does:** A set of small functions that the extension injects into the LinkedIn tab to look at and act on the page. They read whether you are signed in and which Apply button a job shows, click Easy Apply, carry out the fill/select/click/upload actions the server chose, and scrape the hiring team, posts, page text and company website for the recruiter look-up. Each function must be fully self-contained because Chrome copies only that function's source into the page.
**Used by / uses:** Loaded by `extension/background.js` (`importScripts`) and run in the tab through its `run()` helper. Acts on elements numbered by `JOBBOT_SNAPSHOT` in `extension/snapshot.js`. Uses no other project files.
**If something breaks here, you'd see:** Every job ends as "no Easy Apply button on the job page" or "signed_out" even though you are signed in (LinkedIn changed its markup). Forms are left half-filled, with step results like "element [12] is not on the page any more" or "no option matching ...". Resume uploads fail ("upload failed: no file field"), or no recruiter is ever found after applying.

| Line | Function / class | What it does |
|---|---|---|
| 6 | `JOBBOT_PAGE_STATE()` | Inspects the job page and returns `{url, signedOut, easy, external, closed, applied, loaded, buttons}`: whether it is a LinkedIn sign-in page (or a guest page with "Join now"/"Sign in" and no member nav), whether an Easy Apply or a company-site Apply button exists, whether the text says "no longer accepting applications" or that you already applied, and up to 4 Apply-button labels for error messages. |
| 7 | `clean()` (inside `JOBBOT_PAGE_STATE`) | Collapses all whitespace in a string to single spaces and trims it. |
| 8 | `shown()` (inside `JOBBOT_PAGE_STATE`) | True if an element is in the page, not `display:none`, and not inside a hidden/aria-hidden parent (it does not require it to be laid out, because a minimized window may not draw it). |
| 9 | `label()` (inside `JOBBOT_PAGE_STATE`) | Builds a clean label for an element from its `aria-label` plus visible text. |
| 31 | `JOBBOT_CLICK_EASY_APPLY()` | Finds a displayed button/link whose label says "Easy Apply", scrolls it into view and clicks it just after returning (so Chrome does not leave the call unanswered if a tab opens). Returns true if found, false if not. |
| 32 | `clean()` (inside `JOBBOT_CLICK_EASY_APPLY`) | Same whitespace cleaner as above. |
| 33 | `label()` (inside `JOBBOT_CLICK_EASY_APPLY`) | Same label builder as above. |
| 44 | `JOBBOT_DIALOG_OPEN()` | Returns true when a dialog/modal with visible height and at least one input, select, textarea or button is on the page, meaning the Easy Apply form has opened. |
| 50 | `JOBBOT_ACT()` | Takes the server's list of actions and the resume file (if sent) and performs them in order on elements tagged `data-aj-idx` by the snapshot: `fill`, `select`, `check`, `uncheck`, `upload`, `click`, `press` (a key), `scroll` (the dialog's scrollable box) and `wait` (max 10 s). Returns one result line per action. Stops after the first failure, a missing element, or after a `click`/`press` (since those can change the page); waits 300 ms between actions. |
| 51 | `sleep()` (inside `JOBBOT_ACT`) | Promise-based wait in milliseconds. |
| 52 | `clean()` (inside `JOBBOT_ACT`) | Whitespace cleaner. |
| 53 | `byIdx()` (inside `JOBBOT_ACT`) | Finds the element the snapshot numbered `i` (`[data-aj-idx="i"]`). |
| 54 | `labelOf()` (inside `JOBBOT_ACT`) | A short (50 character) label for an element from its text, aria-label and value, used in "clicked [i] '...'" result lines. |
| 55 | `setValue()` (inside `JOBBOT_ACT`) | Sets an input/textarea/select value through the browser's native setter (so LinkedIn's framework notices) and fires `input` and `change` events. |
| 62 | `key()` (inside `JOBBOT_ACT`) | Sends keydown and keyup events for one key to an element. |
| 67 | `scope()` (inside `JOBBOT_ACT`) | Returns the top-most visible dialog on the page, or the page body if none. |
| 70 | `select()` (inside `JOBBOT_ACT`) | Chooses an answer in a dropdown. For a real `<select>` it matches the option by exact text, value, or partial text. For LinkedIn's custom dropdowns/typeaheads it clicks the box, types the value if it is a text field, then clicks a matching visible option (or the first suggestion, flagged "verify it"). Returns a result line explaining what happened. |
| 93 | `upload()` (inside `JOBBOT_ACT`) | Finds the file input (the element itself, one near it, or one in the dialog) and puts a file into it: a generated `Cover_letter.txt` from the action's text, or the resume decoded from base64 sent by the server. Returns a result line, or a failure if no file field or no resume was sent. |
| 171 | `JOBBOT_HIRING_TEAM()` | Finds the "Meet the hiring team" label on the job page, then the profile links that follow it, and returns up to 2 people as `{name, title, profile}` plus the link to the company's LinkedIn page. |
| 195 | `JOBBOT_POSTS()` | Reads LinkedIn post search results (falling back to links to posts if the markup changed), keeps only the outermost box per post, and returns up to 20 posts as `{url, author, author_title, profile, text}` (text cut to 4000 characters). |
| 218 | `JOBBOT_TEXT()` | Returns the visible text of the element matching a CSS selector (or the whole page), cut to 20,000 characters. Used for profiles, contact info and posts. |
| 224 | `JOBBOT_COMPANY_WEBSITE()` | On a company's LinkedIn About page, returns the Website link: a link whose text is a URL, else a LinkedIn redirect link, else the first non-LinkedIn link; empty string if none. |

### `extension/popup.js`
**What it does:** Runs the small window you get when you click the extension's toolbar icon (or the same page opened as a full tab). It lets you paste the connection code from the Setup page to connect, then shows who you are connected as, today's applied count and queue, recent applications and the live status, with buttons to stop, open the Dashboard, toggle "Show the LinkedIn tab", and disconnect.
**Used by / uses:** Loaded by `extension/popup.html`. Sends commands (`me`, `state`, `checkin`, `stop`, `disconnect`) to `extension/background.js`, which does the actual server calls. Stores `site`, `key`, `show` and `draft` in Chrome local storage.
**If something breaks here, you'd see:** Pasting the connection code shows "Paste the whole connection code..." or the server's error and never connects. The popup stays blank, shows an old status, or the Stop button stays disabled while the bot is running.

| Line | Function / class | What it does |
|---|---|---|
| 3 | `send()` | Sends a `{cmd}` message to the background worker and returns its reply. (Line 2 defines `$`, a shortcut for `document.getElementById`; line 4 `IN_TAB` is true when the popup was opened as a page with `?tab=1`.) |
| 5 | `openTab()` | Opens the popup page in a normal browser tab (`popup.html?tab=1`) and closes the toolbar popup, so it does not vanish while you copy the code from AutoApply. |
| 8 | `show()` | Draws the right screen. With no key: in the toolbar popup it switches to a tab; in a tab it shows the connect box with any saved draft. With a key: shows the main screen, the "show tab" checkbox, loads counts and status, and asks the background to check in so a Start from the Dashboard is picked up immediately. |
| 24 | `counts()` | Asks the background for `me` and fills in the signed-in email, "applied today / cap", queue size and recent applications (using `textContent` only, since job titles are untrusted). Shows the error in the status line and returns false if it fails. |
| 44 | `refresh()` | Asks the background for its `state`, shows the status text, enables Stop only while running, and reloads the counts whenever the status changed. |
| 52 | `btn-connect` click handler | Splits the pasted code `"<AutoApply address>#<key>"`, saves `site` and `key`, and checks them with `me`. On error it removes the key and shows the message; on success it clears the draft and shows the main screen. |
| 56 | `code` input / keydown handlers | Saves what you type as a draft (Chrome closes the popup when you click away) and makes Enter press Connect. |
| 81 | Other button handlers | `btn-dashboard` opens `<site>/app#dashboard`; `btn-stop` sends `stop`; `show` checkbox saves the "Show the LinkedIn tab" choice; `btn-tab` opens as a tab; `btn-disconnect` tells the server, removes the key and returns to the connect screen. |
| 95 | Start-up and timer | Calls `show()` once, then refreshes the status every 1.5 seconds while the main screen is visible. |

### `extension/snapshot.js`
**What it does:** Defines one function that takes a "snapshot" of the Easy Apply form for the AI agent on the server: a numbered list of every visible field, button and link with its label, value, options, whether it is required or invalid, plus any error messages and the form's text. It also tags each element in the page with its number so later actions can find it. It is an exact copy of the snapshot script in the backend, and a test checks the two stay the same.
**Used by / uses:** Loaded by `extension/background.js` and run in the LinkedIn tab before every form step; the result is sent to `POST /api/ext/step`. Its numbering is used by `JOBBOT_ACT` in `extension/page.js`. Mirrors `_SNAPSHOT_JS` in `backend/jobbot/automation/snapshot.py`.
**If something breaks here, you'd see:** The AI fills the wrong fields or keeps saying it cannot find a field, steps fail with "element [n] is not on the page any more", or the snapshot-equality test fails after editing only one of the two copies.

| Line | Function / class | What it does |
|---|---|---|
| 3 | `JOBBOT_SNAPSHOT()` | Takes `{maxElements, maxText}`. Clears old `data-aj-idx` tags, picks the top-most visible dialog with form controls (or the whole page), collects enabled, visible fields/buttons/links (hidden checkboxes, radios and file inputs count if their label is visible), keeps up to `maxElements` with fields first, and for each records tag, type, role, label, text, value, group, checked/selected, placeholder, required, accepted file types, select options (max 60), expanded, invalid, numeric limits and hint text. Tags each element with its number and returns `{url, title, in_dialog, elements, errors (max 10), text}`. |
| 6 | `vis()` (inside) | True if an element has non-zero size and is not hidden, `display:none` or fully transparent. |
| 14 | `byIds()` (inside) | Joins the visible text of the elements whose ids are listed (used for `aria-labelledby`, `aria-describedby`, `aria-errormessage`). |
| 15 | `labelOf()` (inside) | Finds a field's label: `aria-label`, then `aria-labelledby`, then a `<label for>`, then a wrapping `<label>`, then the short text of a parent up to 4 levels up. Returns it cleaned and cut to 160 characters. |
| 29 | `groupOf()` (inside) | For a checkbox or radio, returns the question it belongs to: the `<legend>` of its fieldset, or the label of its radiogroup/group; empty if none. |

### `frontend/js/auth.js`
**What it does:** All the logic for the sign-in page: signing in with email and password, creating an account (email code, then a password), resetting a forgotten password, and showing the "Continue with Google" button when the server has Google sign-in set up. It switches between these views without reloading and goes to the app once you are signed in.
**Used by / uses:** Loaded by `frontend/auth.html`. Imports `bindToggle` from `frontend/js/lib/theme.js`. Calls the server's `/api/auth/*` routes (login, signup/start, signup/verify, reset/start, reset/verify, config, status, google/start).
**If something breaks here, you'd see:** The Sign in button does nothing or always shows "Something went wrong". The sign-up code never arrives or "Send a new code" stays disabled. The Google button never appears, or a Google error is shown as the generic "Sign-in failed".

| Line | Function / class | What it does |
|---|---|---|
| 5 | `ERRORS` (constant) | Friendly messages for error codes the Google sign-in redirect or a disabled account can put in `?error=` (cancelled, expired, token, verify, unverified email, disabled). |
| 17 | `show()` | Shows one view (`signin`, `signup`, `verify`, `forgot`) and hides the others, sets the page title, hides any alert and focuses the first input. |
| 26 | `alertBox()` | Shows a message in the alert box, green when `ok` is true, red otherwise. |
| 32 | `hideAlert()` | Hides the alert box. |
| 34 | `post()` | Sends JSON with POST to an auth URL and returns the answer. On an error it throws the server's `detail` message (or the first validation message, or a generic one). |
| 44 | `onSubmit()` | Wires a form's submit: prevents reloading, disables the submit button, hides the alert, runs the given function, and shows any error in the alert box. |
| 54 | `goApp()` | Goes to `/app`. |
| 56 | Sign-in form handler | `POST /api/auth/login` with email, password and "remember me", then goes to the app. |
| 61 | Sign-up form handler | `POST /api/auth/signup/start` with name and email (the server emails a code), switches to the "Check your email" view and starts the resend countdown. |
| 71 | Verify form handler | `POST /api/auth/signup/verify` with email, name, code and new password, then goes to the app. |
| 79 | `startResendCountdown()` | Disables "Send a new code" and counts down from 60 seconds (the server's one-minute pause), then enables it. |
| 83 | `paint()` (inside `startResendCountdown`) | Updates the button's disabled state and its "Send a new code in 0:SS" text. |
| 91 | Resend button handler | Calls `signup/start` again for a new code and restarts the countdown; if the server says to wait a minute, restarts the countdown too. |
| 103 | Forgot-password form handler | `POST /api/auth/reset/start` with the email, then shows the code + new password form. |
| 112 | Reset form handler | `POST /api/auth/reset/verify` with email, code and new password, then goes to the app. |
| 118 | `[data-go]` link handlers | Switch views without reloading and update the address bar (`/login`, `/signup`, `/forgot`). |
| 126 | `initialView()` | Picks the starting view from the URL path: `signup`, `forgot`, otherwise `signin`. Also used when the back button is pressed (`popstate`). |
| 134 | Google config fetch | `GET /api/auth/config`; if Google sign-in is set up, adds a "Continue with Google" link to `/api/auth/google/start`. |
| 143 | Signed-in check | `GET /api/auth/status`; if already signed in, goes straight to the app. Then the theme toggle is bound, the first view shown, and any `?error=` code shown as a message. |

### `frontend/js/components/ActivityChart.js`
**What it does:** Draws the small bar chart of how many applications you sent each day over the last 30 days, as hand-built SVG (no chart library). Each day shows a tooltip with its count and how many got a reply, and a one-line summary is written under the chart (also read by screen readers).
**Used by / uses:** Used by `frontend/js/pages/TrackerPage.js`. Uses `esc` from `frontend/js/lib/dom.js`.
**If something breaks here, you'd see:** The Tracker page's activity chart is empty or says "No applications in the last 30 days yet" even though you applied, bars land on the wrong day, or hovering shows no tooltip.

| Line | Function / class | What it does |
|---|---|---|
| 7 | `dayKey()` | Turns a date into a local `YYYY-MM-DD` key, used to bucket applications by day. |
| 8 | `label()` | Formats a date as a short label like "4 Nov" in the browser's locale. |
| 10 | `activityChart()` | Takes the list of jobs, counts those with `applied_at` in each of the last 30 days (and those whose `stage` moved past "applied" as replies), scales bars to the busiest day, and returns HTML: the SVG bars with per-day tooltip text, three date labels, a hidden tooltip box, and a summary sentence (total, replies, busiest day). |
| 56 | `bindActivityChart()` | Makes the tooltip work: on pointer enter/leave/move over a day's column it shows that day's text, highlights it, and moves the tooltip with the pointer (kept 70 px inside the edges). Does nothing if the chart is not on the page. |

### `frontend/js/components/ExtensionUpdate.js`
**What it does:** Shows a notice bar at the top of every app page when the Chrome extension you are running is older than the version AutoApply hands out. It explains how to reload or re-download the extension, and "Later" hides the notice for a day in this browser (a newer version brings it back immediately).
**Used by / uses:** Used by `frontend/js/main.js` on every state update. Uses `toast` from `frontend/js/lib/api.js`, `$`/`esc` from `frontend/js/lib/dom.js`, and `icons` from `frontend/js/components/icons.js`. Reads `state.extension` (from `/api/state`) and links to `/api/extension.zip`.
**If something breaks here, you'd see:** The update bar never appears even though the extension is outdated, keeps reappearing after "Later", or its buttons (How to update / Copy address) do nothing.

| Line | Function / class | What it does |
|---|---|---|
| 12 | `laterFor()` | Checks localStorage: returns true if "Later" was pressed for this exact version pair less than a day ago. Returns false if storage is unavailable. |
| 21 | `renderExtensionUpdate()` | Takes the container element and the live state. If the extension is not outdated (or "Later" applies) it clears the bar; if the same notice is already shown it does nothing. Otherwise draws the bar with the running and latest versions and wires its buttons: "How to update" toggles the steps, "Copy address" copies `chrome://extensions`, "Download" fetches the zip, and "Later" saves the snooze and hides the bar. |

### `frontend/js/components/FormField.js`
**What it does:** Builds one labelled input for a profile value based on a small description (its "spec"): text, email, number, date, dropdown, dropdown-with-"Other", multi-choice chips, list, checkbox or textarea. Whatever you type is written straight back into the profile object, and required fields that are empty (or still contain "TODO") are highlighted.
**Used by / uses:** Used by `frontend/js/pages/ProfilePage.js` (with specs from `frontend/js/pages/profileSchema.js`). Uses `esc` and `pretty` from `frontend/js/lib/dom.js`.
**If something breaks here, you'd see:** Profile edits are not saved (the value in the object never changes), numbers save as 0 or text, the "Other" box does not appear, or required fields are not marked.

| Line | Function / class | What it does |
|---|---|---|
| 12 | `FormField()` | Takes the object, the key and a spec. Works out the input type (from the spec, or from the value's type), the label (spec or a prettified key) and any hint (a "TODO: ..." value becomes the hint and shows empty). Returns a `<label>` element containing the right control and wires change handlers that write back into `obj[key]`. Booleans become a checkbox, `multi` becomes clickable chips saved as an array, `select`/`combo` become dropdowns (combo adds "Other (type below)" with a text box), `list` becomes one-item-per-line textarea, numbers keep empty as empty. |
| 18 | `isEmpty()` (inside `FormField`) | True when a value is missing, blank, or still contains "TODO"; decides the red "todo" highlight on required fields. |
| 71 | `write()` (inside `FormField`) | Reads the control and writes into `obj[key]`: a list is split by lines, a number is parsed (empty stays empty), anything else is the text. Then updates the required-field highlight. |

### `frontend/js/components/Guide.js`
**What it does:** Builds a setup guide card used on the Setup page: what a service is for, whether it is required, what it costs, how long it takes, and a collapsible numbered list of steps with optional tips.
**Used by / uses:** Used by `frontend/js/pages/SetupPage.js`. Uses `icons` from `frontend/js/components/icons.js`.
**If something breaks here, you'd see:** A Setup section shows no guide, or the "How to set it up" steps are missing or broken.

| Line | Function / class | What it does |
|---|---|---|
| 8 | `Guide()` | Takes `{purpose, required, cost, time, steps, tips, open}` and returns an HTML string with "Required"/"Optional", cost and time chips and a `<details>` block of steps and "Good to know" tips. Steps and tips are inserted as raw HTML (they are written in this codebase, never user input). |

### `frontend/js/components/JobDetails.js`
**What it does:** The side panel that opens when you click a job title anywhere in the app. It loads everything about that one job (score and why, status, resume used, stage, recruiter contacts and emails sent, prepared answers, notes, description) and offers AI help: a resume-fit check and interview preparation. It also provides the "Send mail" button used to email a found recruiter address.
**Used by / uses:** Imported by `frontend/js/main.js` (so its global click listener is active on every page) and by `frontend/js/pages/ContactsPage.js` (for `sendMail` / `sendMailButton`). Any element with `data-details="<job id>"` opens it. Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$`/`esc`/`timeAgo` from `frontend/js/lib/dom.js`, `icons`. Calls `GET /api/jobs/{id}/details`, `POST /api/jobs/{id}/fit` or `/interview`, and `POST /api/contacts/{id}/email`.
**If something breaks here, you'd see:** Clicking a job title does nothing or the panel spins forever / shows an error message. "Check my resume against this job" or "Prepare for the interview" never returns, or "Send mail" shows an error toast and the contact never shows "Emailed".

| Line | Function / class | What it does |
|---|---|---|
| 7 | `STATUS` / `STAGE` / `KIND` (constants) | Plain-English names for job statuses and tracker stages, and the icon for each contact kind (email, phone, LinkedIn). |
| 13 | `date()` | Formats an ISO date as "4 Nov 2026"; empty string if missing. |
| 14 | `status()` | Returns a readable status for a job: "Applied by you" / "Applied by the bot" for applied jobs, else the `STATUS` name or the raw status. |
| 15 | `safeUrl()` | Returns the URL only if it starts with http(s), otherwise empty, so no `javascript:` links get into the page. |
| 16 | `contactHref()` | Builds the link for a contact: `mailto:` for email, `tel:` (digits and + only) for phone, or a safe URL for LinkedIn. |
| 19 | `sendMailButton()` | Returns the HTML for a "Send mail" button for one email contact; marks it `data-unverified` if the address was not verified for automatic sending. |
| 23 | `sendMail()` | Takes the job id, the clicked button and an optional refresh callback. Asks for confirmation if the address is unverified, shows "Sending...", calls `POST /api/contacts/{job id}/email` with the address (the server sends the note with the resume), shows the server's message as a toast (error style unless the outcome is `sent` or `already`) and calls the refresh callback. |
| 36 | `list()` | Small helper: returns a sub-heading and bullet list for an array of strings, or nothing if empty. |
| 40 | `AI` (constant) | Describes the two AI sections, `fit` (Resume fit) and `interview` (Interview prep): their titles, button and busy texts, hint, and a `render` function that turns the server's answer into HTML (matches, missing items, keywords, edits; or company brief, focus areas, likely questions with answer hints, questions to ask, topics to revise). |
| 62 | `aiSection()` | Returns the HTML for one AI section: the saved answer with a "Write again" button if it exists, or the hint and a button to generate it. |
| 71 | `body()` | Builds the whole panel body for a job: facts (match score, status, resume download link, applied date, stage, when found), why this score, the AI sections (interview first if the job is at the interview stage), the last error, recruiter contacts with "Emailed" or "Send mail", messages sent, prepared answers, your notes and the job description. Every value is escaped. |
| 72 | `fact()` (inside `body`) | Returns one label/value row, or nothing if there is no value. |
| 118 | `bindAi()` | Wires the AI buttons inside the panel (or one section): on click shows the busy text and calls `POST /api/jobs/{id}/{fit or interview}` (with `?refresh=1` for "Write again"), saves the answer on the job object, and redraws that section in place whether it worked or not (then rebinds its button). |
| 134 | `openJobDetails()` | Closes any open panel, builds a new overlay with a spinner, then loads `GET /api/jobs/{id}/details`, fills in the title, company/location/apply type, an "Open the job" link and the body, and wires "Send mail" (refreshes the panel after) and AI buttons. Shows the error message in the panel if loading fails. |
| 147 | `close()` (inside `openJobDetails`) | Removes the panel and stops listening for Escape. Also triggered by clicking outside the panel or the Close button. |
| 148 | `onKey()` (inside `openJobDetails`) | Closes the panel when Escape is pressed. |
| 168 | Global `data-details` click listener | Any click on an element with `data-details="<job id>"`, anywhere in the app, opens the panel for that job. |

### `frontend/js/components/PlaceInput.js`
**What it does:** A location text box with a suggestion list as you type: "Worldwide", every country name (taken from the browser itself), and the cities and regions from jobs you have already found. You can still type any place; arrow keys, Enter and Escape work in the list.
**Used by / uses:** Used by `frontend/js/components/RoleCard.js` for each search location. Uses `api` from `frontend/js/lib/api.js` (calls `GET /api/places` once per page) and `esc` from `frontend/js/lib/dom.js`.
**If something breaks here, you'd see:** No suggestions appear under a location box, clicking a suggestion does not fill it, or the typed location is not saved with the resume's search settings.

| Line | Function / class | What it does |
|---|---|---|
| 8 | `countries()` | Builds a sorted list of country/region names by asking the browser's `Intl.DisplayNames` for every two-letter code, skipping unknown ones. |
| 21 | `suggestions()` | Loads the cities from your jobs (`GET /api/places`) once per page and returns them together with "Worldwide" and all countries, without duplicates. Network errors give an empty city list. |
| 26 | `placeInput()` | Takes the current value and an `onChange` callback; returns the input with its hidden list. Typing calls `onChange` and redraws suggestions; focus shows them; blur hides them shortly after; arrow keys move the highlight, Enter picks, Escape closes; a mouse press on an item picks it before the blur fires. |
| 35 | `close()` (inside `placeInput`) | Hides the list and resets the highlight. |
| 36 | `pick()` (inside `placeInput`) | Puts the chosen name in the box, calls `onChange`, and closes the list. |
| 37 | `draw()` (inside `placeInput`) | Filters suggestions: names that start with what you typed (shortest first), then names with a word that starts with it; shows up to 8, excluding an exact match. Shows the list only while the box has focus. |

### `frontend/js/components/ResumeReview.js`
**What it does:** The "Resume check" side panel. It asks the server to have the AI review one resume against the jobs found for it, shows progress messages while the review runs in the background, and then shows the report: an overall score with a label (Strong / Good / Needs work / Weak), sub-scores, strengths, top fixes, stronger rewritten lines you can copy, skills your jobs ask for that the resume lacks, and format checks.
**Used by / uses:** Used by `frontend/js/pages/ResumesPage.js` (the "Resume check" button on each `RoleCard`). Uses `api`/`toast` from `frontend/js/lib/api.js`, `$`/`esc` from `frontend/js/lib/dom.js`, `icons`. Calls `GET` and `POST /api/resumes/{file}/review`.
**If something breaks here, you'd see:** The panel spins forever, says "The check didn't finish" with an error, the "Copy" buttons do nothing, or the score on the resume card is not updated after a check.

| Line | Function / class | What it does |
|---|---|---|
| 6 | `STEPS` (constant) | The progress messages shown one after another (every 4 seconds) while the review runs. |
| 10 | `band()` | Turns a score into a word: 80+ Strong, 65+ Good, 45+ Needs work, otherwise Weak. |
| 12 | `report()` | Takes the review object and returns the report HTML: score ring and verdict, Content/Keywords/Format bars, strengths, numbered fixes with examples, before/after rewrites with Copy buttons (and a note to replace "[number]"), missing skills with how many jobs ask for each (or a note when no jobs were compared), and pass/fail format checks. All text is escaped. |
| 13 | `sub()` (inside `report`) | Returns one sub-score row: label, number, a bar and a hint. |
| 63 | `openReview()` | Takes the resume file name and an optional `onScore` callback. Closes any open panel, builds the overlay (Close, Escape and clicking outside close it), then asks `GET /api/resumes/{file}/review` for the current state and shows the intro, progress, result or failure accordingly. |
| 80 | `close()` (inside `openReview`) | Marks the panel closed (so polling stops), clears the timer and removes the overlay. |
| 86 | `intro()` (inside `openReview`) | Shows the explanation and a "Check my resume" button that starts a review. |
| 98 | `running()` (inside `openReview`) | Shows a spinner with the progress messages, advancing one step every 4 seconds while the panel is open. |
| 105 | `show()` (inside `openReview`) | Draws the finished report, shows "Check again", wires the Copy buttons (copies the stronger line and shows "Copied"), and passes the score to `onScore`. |
| 114 | `handle()` (inside `openReview`) | Reacts to the server's state: `running` polls again in 2 s, `done` shows the report, `failed` shows the error with "Try again", anything else shows the intro. |
| 123 | `poll()` (inside `openReview`) | If still open, fetches the review state and hands it to `handle()`; shows the error text in the panel if the request fails. |
| 127 | `start()` (inside `openReview`) | Hides "Check again", shows progress, sends `POST /api/resumes/{file}/review` to start a review (one AI request), and begins polling. If starting fails, shows an error toast and the intro. |

### `frontend/js/components/RoleCard.js`
**What it does:** Builds the card for one uploaded resume on the Resumes page, together with what the bot should search for with it: job titles (with AI-suggested ones to add), job types, years of experience, a per-resume daily limit, locations with on-site/hybrid/remote choices, and an on/off switch. It also shows what the AI read from the resume and how many applications used it. Every change is written straight into the role object; saving is done by the page.
**Used by / uses:** Used by `frontend/js/pages/ResumesPage.js`. Uses `$`/`$$`/`esc` from `frontend/js/lib/dom.js`, `icons`, `choices`/`field`/`readChoices`/`toggle` from `frontend/js/components/controls.js`, and `placeInput` from `frontend/js/components/PlaceInput.js`.
**If something breaks here, you'd see:** A resume's search settings do not stick after Save (for example titles or locations revert), the one-line overview under the card is wrong, suggested titles cannot be added, or Delete / Resume check buttons do nothing.

| Line | Function / class | What it does |
|---|---|---|
| 7 | `JOB_TYPES` / `WORK_TYPES` (constants) | The job-type choices (internship, full-time, contract, part-time) and work-type choices (on-site, hybrid, remote) as `[value, label]` pairs. |
| 14 | `RoleCard()` | Takes the role object (edited in place), the resume info and `{onDelete, onReview}` callbacks. Builds the card with a readable title, an "AI has not read this yet" note if parsing failed, a Resume check button with the last score, the on/off toggle, applied today/total, and the search settings (opened automatically if there are no titles yet). Wires every input to update the role: titles (one per line), suggested-title chips, job types, min/max years, daily limit (never negative), add/remove location, and the toggle (also greys out the card). Returns the card element. |
| 70 | `overview()` (inside `RoleCard`) | Writes the one-line summary under the card: first two titles (and "N more"), job types, the years range and location names. Re-run on every input, change and click in the card. |
| 84 | `drawLocations()` (inside `RoleCard`) | Draws one row per location with a `placeInput` box, work-type chips and Remove (or "No locations yet. Add at least one."), and wires each row to update that location's name and work types or remove it. |

### `frontend/js/components/Sidebar.js`
**What it does:** Draws the left-hand navigation menu of the app, grouped into Job search, Your details and Account, plus a Documentation link. It highlights the current page, can show a count badge on a menu item (used for Questions waiting for answers), and keeps owner-only pages (Admin) hidden until the owner is signed in.
**Used by / uses:** Used by `frontend/js/main.js`. Uses `icons` from `frontend/js/components/icons.js` and `esc` from `frontend/js/lib/dom.js`.
**If something breaks here, you'd see:** The menu is empty or clicking an item does not change the page, the current page is not highlighted, the Questions badge never shows, or the Admin page is missing for the owner (or visible to others).

| Line | Function / class | What it does |
|---|---|---|
| 7 | `GROUPS` (constant) | Which page ids go in which menu group; any page not listed goes under "Account". |
| 14 | `item()` | Returns the HTML for one menu button with its icon, title and a hidden badge; owner-only pages start hidden. |
| 17 | `renderSidebar()` | Takes the container, the list of pages and a navigate callback. Draws the brand, grouped menu, Documentation link and footer, and calls `onNavigate(pageId)` when an item is clicked. |
| 31 | `showOwnerPages()` | Un-hides the owner-only menu items. |
| 35 | `setActive()` | Highlights the menu item for the given page id and scrolls it into view (the menu scrolls sideways on phones). |
| 41 | `setBadge()` | Shows a number on a menu item's badge, or hides the badge when the count is 0. |

### `frontend/js/components/TimePicker.js`
**What it does:** The control for choosing the daily run times on the Settings page: each time is a removable chip, and a clock input with "Add time" adds another (up to 6). Times are stored as 24-hour "HH:MM" strings, and helpers turn them into friendly text like "9:30 AM and 6:30 PM".
**Used by / uses:** `timePicker`/`bindTimePicker` are used by `frontend/js/pages/SettingsPage.js`; `fmtTimes` by `frontend/js/pages/DashboardPage.js`. Uses `esc` from `frontend/js/lib/dom.js`.
**If something breaks here, you'd see:** Daily run times cannot be added or removed, saved times do not show when Settings opens, or the Dashboard shows times wrongly (for example "18:30" instead of "6:30 PM").

| Line | Function / class | What it does |
|---|---|---|
| 5 | `fmtTime()` | Converts "18:30" to "6:30 PM". |
| 11 | `fmtTimes()` | Converts a list of times to one phrase, e.g. "9:30 AM, 1:00 PM and 6:30 PM". |
| 18 | `timePicker()` | Returns the HTML for the picker (chip area, a time input defaulting to 09:00 in 5-minute steps, and an "Add time" button) with the given id. |
| 27 | `bindTimePicker()` | Wires a picker on the page and returns `{get, set}`: `get()` returns the current list of times, `set(list)` loads saved times (padding "9:30" to "09:30", removing duplicates, sorting) and redraws. Enter in the time box adds the time. |
| 33 | `draw()` (inside `bindTimePicker`) | Draws the chips (or "No times yet"), wires each chip's x button to remove it, and disables "Add time" at 6 times. |
| 44 | `addTime()` (inside `bindTimePicker`) | Adds the time from the input if it is valid "HH:MM", not already there and under the limit, keeps the list sorted, and redraws. |

### `frontend/js/components/controls.js`
**What it does:** Tiny building blocks for forms, each returning an HTML string: an on/off toggle, a number stepper with - and + buttons, clickable choice chips (multi- or single-select), and a labelled field wrapper. It also has the code that wires up steppers and reads which chips are selected.
**Used by / uses:** Used by `frontend/js/components/RoleCard.js`, `frontend/js/pages/DashboardPage.js`, `frontend/js/pages/ResumesPage.js`, `frontend/js/pages/SettingsPage.js` and `frontend/js/pages/SetupPage.js`. Uses `esc` from `frontend/js/lib/dom.js`.
**If something breaks here, you'd see:** The +/- buttons on the Dashboard's daily count do nothing or let the number go out of range, job-type or work-type chips do not save, or toggles and labels look broken across several pages at once.

| Line | Function / class | What it does |
|---|---|---|
| 4 | `toggle()` | Returns a switch-style checkbox with the given id, label and on/off state. |
| 7 | `stepper()` | Returns a number box with - and + buttons, limited to `min`/`max` (default 1 to 100). |
| 15 | `bindSteppers()` | For every stepper inside `root`: the buttons add or subtract 1, typed values are clamped to the limits (an invalid value becomes the minimum), and `onChange(id, value)` is called after each change. |
| 27 | `choices()` | Returns a group of chip-style checkboxes (or radio buttons when `multi` is false) for `[value, label]` options, pre-checking the selected ones. |
| 33 | `readChoices()` | Returns the values of the checked chips in the named group. |
| 36 | `field()` | Wraps a control in a `<label class="field">` with a title and an optional grey hint. |

### `frontend/js/components/icons.js`
**What it does:** Holds all the small line-drawn icons the app uses (dashboard, resume, play, stop, mail, phone, LinkedIn and so on) as inline SVG strings, so the interface needs no icon font or network request.
**Used by / uses:** Used by almost every component and page, and by `frontend/js/lib/site.js` and `frontend/js/main.js`. Uses no other project files.
**If something breaks here, you'd see:** Icons are missing (blank space or the word "undefined" next to buttons and menu items) across the app.

| Line | Function / class | What it does |
|---|---|---|
| 2 | `svg()` | Wraps SVG path data in a standard 24x24 stroke-style `<svg>` tag that takes the text colour and is hidden from screen readers. |
| 5 | `icons` (constant) | The map of icon name to SVG string (dashboard, resume, question, jobs, profile, setup, settings, play, stop, search, eye, upload, bell, help, clock, check, alert, logout, book, more, tracker, shield, contacts, community, star, linkedin, instagram, mail, phone, copy, external, briefcase). |

### `frontend/js/lib/api.js`
**What it does:** The single way the app talks to the AutoApply server: one `api()` helper for all requests, which adds the required header, sends JSON, sends you to the sign-in page when your session expires, and turns server errors into readable messages. It also provides the toast messages at the bottom of the screen and a helper that disables a button while an action runs.
**Used by / uses:** Used by nearly every page and component, and by `frontend/js/lib/store.js` and `frontend/js/main.js`. Uses `$` from `frontend/js/lib/dom.js`.
**If something breaks here, you'd see:** Every page fails to load data, you are bounced to the sign-in page in a loop, error messages show as "Request failed (500)" without detail, toasts never appear, or buttons stay disabled after a click.

| Line | Function / class | What it does |
|---|---|---|
| 9 | `api()` | Takes a path and options. Always adds the `X-JobBot: 1` header (the server rejects requests without it). With `json`, sends it as a JSON body using POST (or the given method). On 401 it goes to `/login` and throws "Please sign in again.". On any other error it throws the server's `detail` message (or the first validation message, or "Request failed (code)"). Returns the parsed JSON (an empty object if the body is not JSON). |
| 32 | `toast()` | Shows a message in the `#toast` box, red when `error` is true, with an optional action button (for example Undo) that runs a function. Hides it after 3.2 s (6 s with an action, 7 s for errors). |
| 50 | `busy()` | Disables a button while an async function runs, shows any thrown error as an error toast, re-enables the button, and returns the function's result. |

### `frontend/js/lib/dom.js`
**What it does:** Small helpers every page uses for working with the page: short selectors, safe escaping of text before putting it into HTML (the main protection against injected scripts), turning a field name into a label, and "5 min ago" style times.
**Used by / uses:** Used by almost every page and component, plus `frontend/js/lib/api.js` and `frontend/js/main.js`. Uses no other project files.
**If something breaks here, you'd see:** Text from job posts shows raw HTML or breaks the page layout (escaping broken), labels look like `first_name`, or "Found ... ago" times are wrong everywhere.

| Line | Function / class | What it does |
|---|---|---|
| 3 | `$` / `$$` | `$(sel, root)` returns the first matching element; `$$(sel, root)` returns all matches as an array. |
| 7 | `esc()` | Replaces `& < > " '` with HTML entities so any text (null becomes empty) can be safely placed in an HTML template. |
| 10 | `pretty()` | Turns a key like `notice_period` into "Notice period". |
| 12 | `timeAgo()` | Turns an ISO date into "just now", "N min ago", "N h ago" or "N d ago"; empty string if missing. |

### `frontend/js/lib/site.js`
**What it does:** Holds the product name, tagline and the maker's contact details (email, LinkedIn, Instagram) in one place, and builds the contact rows shown on the Help page.
**Used by / uses:** Used by `frontend/js/pages/HelpPage.js`. Uses `icons` from `frontend/js/components/icons.js`.
**If something breaks here, you'd see:** The Help page's contact section is missing or shows a wrong email or LinkedIn link.

| Line | Function / class | What it does |
|---|---|---|
| 4 | `SITE` (constant) | Product name, tagline, maker's name, contact email, LinkedIn and Instagram links. |
| 14 | `item()` | Returns one contact row link with an icon, label and value (opens in a new tab unless `external` is false). |
| 20 | `contactList()` | Returns the contact list with two rows: Email (a `mailto:` link with a "AutoApply support" subject) and LinkedIn. |

### `frontend/js/lib/store.js`
**What it does:** Keeps the app's live view of the bot up to date by asking the server for `/api/state` every 2 seconds (every 30 seconds when the tab is in the background, and immediately when you return). Pages and components subscribe to it and are told only when something actually changed. If the server cannot be reached twice in a row, the state is marked offline.
**Used by / uses:** Used by `frontend/js/main.js`, `frontend/js/pages/DashboardPage.js`, `frontend/js/pages/ResumesPage.js`, `frontend/js/pages/SettingsPage.js` and `frontend/js/pages/SetupPage.js`. Uses `api` from `frontend/js/lib/api.js`.
**If something breaks here, you'd see:** The status pill is stuck (for example always "Idle" or "Server not reachable"), the Dashboard log and progress never update, the question banner never appears, or the browser makes far too many requests.

| Line | Function / class | What it does |
|---|---|---|
| 8 | `getState()` | Returns the latest state (or null before the first answer). |
| 11 | `subscribe()` | Registers a function to be called with every changed state (and immediately with the current one if there is one); returns a function that unsubscribes. |
| 19 | `refresh()` | Fetches `GET /api/state`. On failure keeps the old state but marks it `offline` after more than one failure in a row (or `{offline: true}` if there was none). Calls every subscriber only if the state differs from last time. Returns the state. |
| 40 | `startPolling()` | Starts the polling loop (default every 2 s, every 30 s when the tab is hidden) and polls immediately when the tab becomes visible again. |
| 41 | `tick()` (inside `startPolling`) | Cancels the pending timer, refreshes once, and schedules the next refresh. |

### `frontend/js/lib/theme.js`
**What it does:** Handles light and dark mode. It follows the computer's setting until you choose one with the theme button, remembers your choice in this browser, and applies a saved choice as soon as the script loads so pages do not flash the wrong colours.
**Used by / uses:** Loaded by every HTML page (`app.html`, `auth.html`, `index.html`, `about.html`, `docs.html`, `privacy.html`, `terms.html`, `404.html`); `bindToggle` is used by `frontend/js/main.js`, `frontend/js/auth.js` and those pages' inline scripts. Uses no other project files.
**If something breaks here, you'd see:** The theme button does nothing or shows the wrong icon, your choice is forgotten on reload, or the page flashes light before turning dark.

| Line | Function / class | What it does |
|---|---|---|
| 4 | `stored()` | Reads the saved theme (`jb-theme`) from localStorage; null if none or storage is blocked. |
| 8 | `current()` | Returns the theme in use: the saved one, or dark/light from the operating system's preference. |
| 14 | `apply()` | Sets `data-theme` on the `<html>` element (or removes it to follow the system). |
| 19 | `toggle()` | Switches to the opposite of the current theme, saves it and applies it; returns the new theme. |
| 30 | `bindToggle()` | Turns a button into the theme switch: shows a sun in dark mode and a moon in light mode (the theme you would switch to), sets its tooltip and label, and toggles on click. |
| 31 | `paint()` (inside `bindToggle`) | Updates the button's icon, title and aria-label for the current theme. |
| 42 | Saved-theme start-up | Applies a stored light/dark choice as soon as the module loads. |

### `frontend/js/main.js`
**What it does:** The entry point of the signed-in app (`/app`). It draws the sidebar, creates one container per page and mounts every page once, switches pages based on the `#hash` in the address bar, draws the status pill and account menu, and passes every live state update to the banner, the extension-update notice and the visible page. It also shows background task errors as toasts.
**Used by / uses:** Loaded by `frontend/app.html`. Uses `frontend/js/lib/dom.js`, `lib/api.js`, `lib/theme.js`, `lib/store.js`, `components/Sidebar.js`, `components/ExtensionUpdate.js`, `components/icons.js`, `components/JobDetails.js`, and all 12 page modules in `frontend/js/pages/`.
**If something breaks here, you'd see:** The app shows a blank page, clicking menu items does nothing or always lands on the Dashboard, the status pill never changes, the account menu or Sign out is missing, or pages never get live updates.

| Line | Function / class | What it does |
|---|---|---|
| 23 | `PAGES` (constant) | The list of page modules in menu order; each has `id`, `title`, `mount()` and optionally `onShow()`/`onState()`. |
| 29 | `navigate()` | Shows the page with the given id (unknown ids go to the dashboard), updates the `#hash`, hides the other pages, highlights the menu item, sets the page title, calls the page's `onShow()`, gives it the latest state at once, and scrolls to the top. |
| 41 | `renderStatus()` | Updates the status pill: "Server not reachable" when offline, else "Applying", "Searching", "Running" or "Idle"; shows the current task pill (hiding "Idle" beside it); and sets the sidebar badges for open questions, jobs to apply to and WhatsApp-ready contacts. |
| 65 | `renderUser()` | Runs once, when the signed-in user is first known: shows their initial in the avatar and builds the account menu (name, email, Owner tag, Settings, Help, Documentation, Sign out). Sign out calls `POST /api/auth/logout` and goes to `/login`. Owners also get the owner-only pages shown. |
| 89 | Avatar click / document click handlers | Clicking the avatar opens or closes the account menu; clicking anywhere else closes it. |
| 96 | Page mounting loop | Creates a hidden container for each page and calls its `mount(container, navigate)` once. |
| 105 | State subscription | On every state change: status pill, user menu, extension-update notice, `onState` of the visible page, and a toast for a new `task_error`. |
| 117 | Routing start-up | Listens for `hashchange`, opens the page in the hash (or the dashboard), and starts polling `/api/state` every 2 seconds. |

### `frontend/js/pages/AdminPage.js`
**What it does:** The owner-only Admin page. It lists every registered account with when they joined and were last active, how many applications and jobs they have, whether their Chrome extension is connected (and up to date), and which services they have set up. A second tab shows each account's AI requests and applications today and over 7 days, with per-account and default daily limits you can change. The owner can stop someone's bot, disable/enable or delete an account. Only counts and yes/no flags are shown, never other users' keys, passwords or resumes.
**Used by / uses:** Mounted by `frontend/js/main.js` (shown in the sidebar only for the owner). Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$`/`esc`/`timeAgo` from `frontend/js/lib/dom.js`, `icons`. Calls `GET /api/admin/users`, `PUT /api/admin/limits`, `PUT /api/admin/users/{id}/limits`, `DELETE /api/admin/users/{id}`, `POST /api/admin/users/{id}/stop`, `POST /api/admin/users/{id}/disable`.
**If something breaks here, you'd see:** The Admin table stays on "Loading..." or shows an error such as "Not allowed", search or sort do nothing, limits do not save, or Stop / Disable / Delete show an error toast.

| Line | Function / class | What it does |
|---|---|---|
| 11 | `SETUP` (constant) | The four services checked per account: AI key, Gmail, Extension, Hunter. |
| 12 | `count()` | Formats a number with thousands separators (missing counts as 0). |
| 14 | `displayName()` | Returns the account's name (or the part of the email before @); a name typed all in capitals is shown in normal capitalisation. |
| 20 | `SORTS` (constant) | The sort options (last active, newest, oldest, most applied, name A-Z) and the value each sorts by. |
| 27 | `sortBy` | The chosen sort, read from localStorage (`jb-admin-sort`), defaulting to "active" if missing or unknown. |
| 30 | `day()` | Formats a date as "4 Nov 2026", or "-" if missing. |
| 32 | `setup()` | Returns the setup cell: one dot per service (filled if connected), "All set" or "N of 4", and a tooltip listing what is not set up. |
| 41 | `extension()` | Returns the extension cell from its last check-in: "Applying now", "Not connected" (no check-in since server restart), "Connected" (seen within 5 minutes) or "Chrome closed", plus the version or a warning if it is outdated. |
| 51 | `row()` | Returns one Accounts table row: avatar, name, Owner/Disabled tags, email, joined date and sign-in method, last active and last sign-in, applied (total and today, with a tooltip splitting bot vs by hand), jobs found and HR emails, extension and setup cells, and an actions menu (Stop their bot when running, Disable/Enable, Delete; none for the owner). |
| 79 | `LIMIT_KINDS` (constant) | The two limit kinds: AI requests and applications per day. |
| 81 | `spark()` | Returns a tiny 7-day bar chart for one value (AI calls or applied), with a tooltip listing each day. |
| 87 | `used()` | Returns "N of limit" with "N left today" or "limit reached today", or "no limit" when there is none. |
| 94 | `usageRow()` | Returns one Usage table row: AI requests and applications today against the limit in force, 7-day sparklines and totals, and number boxes for the account's own limits with Save (the owner shows "Never limited"). |
| 99 | `week()` (inside `usageRow`) | Adds up one value over the 7 days. |
| 114 | `filter()` | Hides table rows in both tabs whose name/email does not contain the search text. |
| 119 | `render()` | Sorts the accounts (ties by name), fills both tables (or "No accounts yet."), fills the default-limit boxes, and re-applies the search filter. |
| 129 | `load()` | Fetches `GET /api/admin/users`, stores the accounts and default limits, draws the six summary numbers (accounts, active this week, running now, applications, applied today, HR emails sent) and renders. Shows the error in the table if it fails. |
| 149 | `limitValue()` | Reads a limit box: empty means null ("use the default"); otherwise a whole number of at least 0 (0 means no limit). |
| 151 | `saveLimits()` | For the defaults button, sends `PUT /api/admin/limits`; for an account's Save, sends `PUT /api/admin/users/{id}/limits` with that row's values. Shows a toast and reloads. |
| 167 | `act()` | Runs an account action after a confirmation for delete or disable: `DELETE /api/admin/users/{id}`, `POST .../stop`, or `POST .../disable` with `{disabled}`. Shows a toast and reloads. |
| 183 | Page object (`mount`, `onShow`) | `id: 'admin'`, `ownerOnly: true`. `mount()` builds the page (summary, Accounts / Usage and limits tabs remembered in localStorage via its inner `showTab()`, search box, sort dropdown, both tables) and wires Refresh, search, sort, and one click handler for Save-limits buttons, action buttons and closing open action menus. `onShow` reloads the data every time the page is opened. |

### `frontend/js/pages/CommunityPage.js`
**What it does:** The Community page where every signed-in user can rate AutoApply (1-5 stars), post an achievement, experience, suggestion or issue, reply to posts, and mark posts helpful. Users can edit or delete their own posts. The owner can also hide posts and replies and mark issues and suggestions as Planned or Fixed.
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$`/`$$`/`esc`/`timeAgo` from `frontend/js/lib/dom.js`, `icons`. Calls `GET /api/community`, `PUT /api/community/rating`, `POST /api/community/posts`, and `/api/community/posts/{id}` (PATCH, DELETE, `/helpful`, `/hidden`, `/status`, `/replies`) and `/api/community/replies/{id}` (DELETE, `/hidden`).
**If something breaks here, you'd see:** The feed is empty or an error toast appears on opening the page, clicking a star does not save the rating, posting or replying shows an error, or the owner's Hide/Status controls have no effect.

| Line | Function / class | What it does |
|---|---|---|
| 7 | `KINDS` / `LABEL` / `STATUS` (constants) | The four post kinds with their label, short description and placeholder text; a kind-to-label map; and the owner's status names (Planned, Fixed). |
| 17 | `stars()` | Returns five star icons with the right number filled (rounded so 4.75 shows 5). |
| 19 | `avatar()` | Returns a round avatar with the first letter of a name. |
| 21 | `ratingCard()` | Returns the rating area: average and count, a bar per star level (5 to 1), and five buttons for your own rating. |
| 39 | `postHtml()` | Returns one post: author (with a Team tag), stars, time, kind and status tags, the body, the action buttons (Helpful, Reply, Edit/Delete for your own, owner status dropdown and Hide/Show), its replies (each with Delete and owner Hide) and a hidden reply form. All text is escaped. |
| 79 | `render()` | Draws the rating card and wires the star buttons (`PUT /api/community/rating`, then redraw and "Thanks" toast), draws the post list (or an empty message for the chosen filter), binds each post, and highlights the active filter tab. |
| 94 | `bindPost()` | Wires one post's buttons: Helpful (`POST .../helpful`), Delete (after confirmation), Hide/Show, status change, Edit (swaps the body for a textarea, Save sends `PATCH`), Reply (shows the form; submit sends `POST .../replies`), and each reply's Delete and Hide. Every action reloads the feed. |
| 96 | `act()` (inside `bindPost`) | Helper that attaches a click (or change, for the status dropdown) handler to one of the post's own action buttons and runs it with the button disabled meanwhile. |
| 135 | `drawComposer()` | Highlights the chosen post kind, sets the matching placeholder, and shows a hint (issues notify the team; other posts are public to signed-in users). |
| 144 | `load()` | Fetches `GET /api/community?kind=<filter>&sort=<sort>` and renders; shows an error toast on failure. |
| 151 | Page object (`mount`, `onShow`) | `id: 'community'`. `mount()` builds the rating card, the composer (kind buttons, textarea with a 2000-character counter, Post) and the feed (filter tabs, sort), and wires them; Post sends `POST /api/community/posts`, clears the box and reloads all posts. `onShow` reloads the feed each time the page opens. |

### `frontend/js/pages/ContactsPage.js`
**What it does:** The "HR contacts" page. For every job where recruiter contacts were found, it shows a card with each email, phone number and LinkedIn profile, where it was found, and what has been done: emails already sent (with the text), a "Send mail" button for other addresses, and for phone numbers a one-click WhatsApp link with the prepared message plus a Copy button. A summary line shows how many emails were sent today against the daily cap.
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `api`/`toast` from `frontend/js/lib/api.js`, `$`/`$$`/`esc`/`timeAgo` from `frontend/js/lib/dom.js`, `icons`, and `sendMail`/`sendMailButton` from `frontend/js/components/JobDetails.js`. Calls `GET /api/contacts`, `POST /api/contacts/{job id}/email` (through `sendMail`) and `POST /api/outreach/{id}/sent`.
**If something breaks here, you'd see:** The page shows "No contacts yet" although contacts were found, an error toast on opening, the WhatsApp link opens without the message, a WhatsApp message stays "not sent yet" after you sent it, or "Send mail" does nothing.

| Line | Function / class | What it does |
|---|---|---|
| 10 | `STATUS` / `JOB_STATE` (constants) | CSS class for each message status (sent, failed, ready) and plain-English text for job statuses shown under each card's title. |
| 14 | `waLink()` | Builds a `https://wa.me/<digits>?text=<message>` link that opens WhatsApp with the prepared message. |
| 20 | `sourceUrl()` | Returns the link to where a contact was found: its saved `source_url`, or for older "LinkedIn post" contacts, a LinkedIn search for the company's hiring posts from the past month; empty otherwise. |
| 27 | `contactRow()` | Returns one table row for a contact: icon, value (or "LinkedIn profile"), the person's name and title (or a note when none is known, e.g. for hiring inboxes or numbers from posts), a link to the source, and the action: "emailed" for sent emails; "Not verified" tag, last status, Send mail and Write (mailto) for other emails; WhatsApp, Copy and status for phones; or a Profile link. |
| 58 | `load()` | Fetches `GET /api/contacts`, writes the "N of cap emails sent today; recruiter emails are on/off" summary, and builds one card per job (title, company, applied time or status, Job link, contact rows, and expandable copies of emails sent). Wires Send mail (reloads after), Copy (copies the message), and WhatsApp links (1.5 s after clicking, marks the message sent with `POST /api/outreach/{id}/sent` and reloads). Shows an error toast on failure. |
| 91 | Page object (`mount`, `onShow`, `onState`) | `id: 'contacts'`, title "HR contacts". `mount()` draws the intro and Refresh button. `onShow` loads the contacts. `onState` reloads the list when a background task (such as a recruiter look-up) has just finished while the page is open. |

### `frontend/js/pages/DashboardPage.js`
**What it does:** The home page of the app. It has Start (search + apply), Search only and Stop buttons, the daily target ring, quick controls for jobs per day and daily automatic runs, a "Get started" checklist while setup is incomplete, a notice when Chrome is signed out of LinkedIn, what the extension is doing right now, counters, the latest applications by the bot, new company-site jobs to apply to yourself, AI usage against free-tier limits, and the readable activity log.
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$`/`esc`/`timeAgo` from `frontend/js/lib/dom.js`, `JobsPage`/`findRecruiter`/`recruiterButton` from `frontend/js/pages/JobsPage.js`, `getState`/`refresh` from `frontend/js/lib/store.js`, `icons`, `bindSteppers`/`field`/`stepper`/`toggle` from `frontend/js/components/controls.js`, `fmtTimes` from `frontend/js/components/TimePicker.js`. Calls `PATCH /api/settings`, `POST /api/run/start`, `POST /api/run/stop`, `GET /api/jobs`, `GET /api/env`, `GET /api/resumes`, `GET /api/profile/meta`.
**If something breaks here, you'd see:** Start or Stop shows an error toast or the buttons stay disabled, the title says "The app server is not running", the ring or counters show 0, the checklist never disappears, "Applied by the bot" stays empty, or the Activity log stays "Nothing yet." while the bot runs.

| Line | Function / class | What it does |
|---|---|---|
| 10 | `MODE_LABEL` (constant) | Headline text for each run mode: run, discover (search only), apply. |
| 17 | `TECHNICAL` (constant) | Pattern for log lines hidden from the Activity log: form step numbers, `[llm]` lines, Python tracebacks and error names. |
| 18 | `readable()` | Filters the run log to lines a person would want to read (dropping empty and technical lines) and removes the "[Chrome] " prefix. |
| 20 | `template()` | Returns the page's HTML: LinkedIn sign-in notice, Get started checklist, hero with Start/Search only/Stop, extension line, "now" card and ring, quick controls (jobs per day stepper, daily runs toggle, Change times), stats, bot applications card, manual jobs card, AI usage card and Activity log. |
| 90 | `GUIDE` / `GO` (constants) | One-sentence explanation of each checklist step, and the button text for the page that fixes it. |
| 100 | `patch()` | Sends `PATCH /api/settings` with the given changes, shows an optional success toast, and refreshes the live state; errors become an error toast. |
| 110 | `start()` | Sends `POST /api/run/start` with `run` or `discover` (button disabled meanwhile), shows a toast and refreshes the state. |
| 118 | `bind()` | Wires the page: Start and Search only call `start()`; Stop shows "Stopping..." immediately and calls `POST /api/run/stop`; the jobs-per-day stepper saves `daily_application_cap`; the daily-runs toggle saves the schedule (default times 09:30 and 18:30 if none); Change times opens Settings; See all buttons open the Jobs page on the right tab; Hide/Show toggles the log. |
| 153 | `loadBot()` | Loads `GET /api/jobs?kind=bot&limit=100`, keeps jobs not applied by you, newest 6 first, and shows each with score, title (opens details), company, location, time and resume, plus the Find recruiter button. Clears the list on error. |
| 173 | `extensionLine()` | Shows one line about the Chrome extension: "not connected" with a link to Setup, the status while it is applying, "not seen recently" if it has not checked in for over 150 seconds, "starting within a minute" when a start is pending, or "ready". |
| 191 | `loadManual()` | Loads `GET /api/jobs?status=manual&limit=50` and shows the 5 newest (then highest scoring) company-site jobs with score, details link, "New today" tag, Find recruiter and "Open and apply". Hides the card if there are none or on error. |
| 212 | `loadChecklist()` | Loads `/api/env`, `/api/resumes` and `/api/profile/meta` together and works out six steps (AI key, Gmail allowed to send, Chrome extension seen and signed in to LinkedIn, resumes uploaded, at least one role switched on, required profile fields filled). Shows the LinkedIn signed-out notice when needed. While something is missing, shows the card with progress, the next step explained with a button to the right page, and the list of steps. Errors become a toast. |
| 259 | `syncControls()` | Keeps the jobs-per-day number, the daily-runs toggle and the "at 9:30 AM and 6:30 PM" text in step with the saved settings, without overwriting a control you are using. |
| 270 | `nowCard()` | Reads the extension's status text and shows what is happening now: "Now applying" with the job and how many form steps have passed (counted from the log), "Finding the recruiter" with the company, "Searching", or "Working" with the raw status; hidden when idle. (Its step-counting regex on line 284 had an invisible backspace byte until 4 Nov 2026; see Part 2, bugs found #1.) |
| 304 | Page object (`mount`, `onShow`, `onState`) | `id: 'dashboard'`. `mount()` draws the template and binds it. `onShow` loads the checklist, manual jobs and bot applications. `onState` (every state change): shows "The app server is not running" when offline; otherwise syncs controls, enables/disables Start, Search only and Stop (Stop also covers the extension), updates the extension line and now card, reloads bot applications when the bot's total changes, sets the headline and live activity line, the ring (applied today / cap), the six counters, the AI usage meters per model (calls / daily limit, red when exhausted), and the Activity log (keeps it scrolled to the bottom if it was). |

### `frontend/js/pages/HelpPage.js`
**What it does:** The Help page: a support card telling you how to contact the maker (email and LinkedIn), with links to the Community page and documentation, and a list of common problems with their fixes (signed out of LinkedIn, nothing being applied, emails not sent, AI quota used up, and so on).
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `SITE` and `contactList` from `frontend/js/lib/site.js`. Makes no server calls.
**If something breaks here, you'd see:** The Help page is blank or the contact details are missing.

| Line | Function / class | What it does |
|---|---|---|
| 4 | `FAQ` (constant) | The list of common questions and their answers shown on the page. |
| 14 | Page object (`mount`) | `id: 'help'`. `mount()` writes the support card (maker's name, contact list, links to Community and `/docs`) and the FAQ as expandable items. It has no `onShow`/`onState`: the content never changes. |

### `frontend/js/pages/JobsPage.js`
**What it does:** The Jobs page lists every job the bot kept, in three tabs: Easy Apply (jobs the extension will apply to, plus failed, skipped and filtered ones), Apply yourself (company-site jobs with an "Open and apply" link and AI-prepared answers), and Applied by the bot. Each row shows the match score, job, status, resume chosen and notes, with one main action and a "more" menu (retry, skip, let the bot apply, mark as applied with Undo, find recruiter, prepare answers). It also exports the "Find recruiter" button and logic used on the Dashboard.
**Used by / uses:** Mounted by `frontend/js/main.js`; `findRecruiter`, `recruiterButton` and the page's `show()` are used by `frontend/js/pages/DashboardPage.js`. Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$`/`$$`/`esc`/`timeAgo` from `frontend/js/lib/dom.js`, `icons`. Calls `GET /api/jobs`, `POST /api/jobs/{id}/status`, `/apply-next`, `/done-manually`, `/prepare`, `/undo`, and `POST`/`GET /api/contacts/{id}/find`.
**If something breaks here, you'd see:** The job table is empty or shows an error toast, the company search or sort menu does nothing, Retry/Skip/Mark as applied do nothing, Undo does not restore a job, "Find recruiter" stays on "Searching..." forever, or "Prepare answers" never shows the answers.

| Line | Function / class | What it does |
|---|---|---|
| 7 | `TABS` / `LABEL` / `FILTERED_NOTE` / `RETRY` (constants) | Each tab's explanation and status filters; readable status names; the note shown for the "Not a match" filter; and the statuses that get a Retry button (failed, needs_human, skipped, needs_answer). |
| 20 | `statusLabel()` | Returns the readable status: "Applied by you" / "Applied by bot", or the `LABEL` name. |
| 23 | `SORT_OPTIONS` (constant) | The sort choices every tab offers after its own order: Top score, Low score, Company A-Z (their values match `SORTS` in `backend/jobbot/api/routes/jobs.py`). |
| 30 | `shortResume()` | Shortens a resume file name for the chip, e.g. `Resume_SDE.docx` to "SDE". |
| 30 | Document click listener | Closes any open "more" menu when you click elsewhere or pick an item in it. |
| 39 | `recruiterButton()` | Returns "Recruiter emailed" if the recruiter has already been emailed for this job, else a "Find recruiter" button. |
| 44 | `actions()` | Returns a row's buttons by status: to-apply jobs get Find recruiter + Open and apply (more: prepare answers, mark as applied, let the bot apply if Easy Apply); "More matches" get Add to my list; queued Easy Apply jobs get Open and apply (more: let the bot apply next, mark as applied, find recruiter, skip); filtered get Apply anyway; failed/skipped/etc. get Retry; applied get the recruiter button. Every row's menu also has Open on LinkedIn. |
| 76 | `answersBlock()` | Returns the box of AI-prepared answers for a company-site job (why this company, cover note, points to mention, requirements you may not meet) with Copy buttons. |
| 77 | `copy()` (inside `answersBlock`) | Returns a Copy button carrying the text to copy. |
| 88 | `setTab()` | Switches to a tab: highlights it, fills the status filter with that tab's options (hidden on Applied by the bot, which has none), fills the sort menu (the tab's own order first: Bot order on Easy Apply, Newest on the others), shows its note, and reloads (unless told not to). The company search is kept when switching tabs. |
| 103 | `load()` | Fetches `GET /api/jobs?kind=<tab>&status=<filter>&q=<company search>&sort=<sort>` and fills the table; ignores the answer if a newer request has started since. Remembers each job's status (for Undo), shows the count (with "matching ..." when searching), and builds rows with score, title, company, status, resume chip, notes and actions; an empty list says why (no match for the search, nothing applied yet, or no jobs yet). |
| 136 | `bind()` | After drawing: adds "Show more" to long notes, and wires every action button: Retry, Skip, Let the bot apply next (`POST /apply-next`), Mark as applied (`POST /done-manually`, toast with Undo), Find recruiter, Let the bot apply / Apply anyway (`status: scored`), Add to my list (`status: manual`), and Prepare answers (`POST /prepare`, toggles the answers box and wires Copy). |
| 149 | `on()` (inside `bind`) | Helper: for every element with `data-<attr>`, calls the handler with the job id and the button on click. |
| 190 | `findRecruiter()` | Starts a recruiter search with `POST /api/contacts/{id}/find`, then polls `GET` on the same URL every 2 seconds for up to 10 minutes, showing each step next to the button. When done shows the result as a toast (error style unless sent, already or phone) and calls `onDone`; on timeout says the result will appear on the HR contacts page. |
| 197 | `reset()` (inside `findRecruiter`) | Puts the button back to its label, enables it, and removes the step text. |
| 222 | `setStatus()` | Sends `POST /api/jobs/{id}/status` with `scored` (Retry: "Queued to apply again") or `skipped` ("Job skipped" with Undo), then reloads. |
| 232 | `undoAction()` | Returns an Undo action for a toast that sends `POST /api/jobs/{id}/undo` with the status the job had when listed, then reloads; null if that status is unknown. |
| 238 | Page object (`mount`, `onShow`, `onState`, `show`) | `id: 'jobs'`. `mount()` builds the tabs, the company search box, the filter and sort menus, Refresh and the table, wires them (the search waits 250 ms after the last key), and opens the Easy Apply tab. `onShow` reloads. `onState` updates the counts on the Apply yourself and Applied by the bot tabs. `show(filter)` opens a tab from the Dashboard (`bot`, `manual`, or a status). |

### `frontend/js/pages/ProfilePage.js`
**What it does:** The Profile page, where you fill in the general facts the bot uses on application forms (personal details, education, experience and so on). Fields are grouped into section cards based on `profileSchema.js`; optional sections fold away under "More details"; education and experience are lists you can add to and remove from. A progress bar shows how many required fields are filled, and the bot only applies once they all are.
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$`/`esc`/`pretty` from `frontend/js/lib/dom.js`, `FormField` from `frontend/js/components/FormField.js`, and `FIELDS`/`SECTIONS` from `frontend/js/pages/profileSchema.js`. Calls `GET /api/profile`, `GET /api/profile/meta`, `PUT /api/profile`.
**If something breaks here, you'd see:** The Profile page is empty or shows an error toast, Save profile loses changes, required fields are not marked, or the completion bar shows the wrong percentage.

| Line | Function / class | What it does |
|---|---|---|
| 10 | `sectionCard()` | Creates an empty card with a title and optional description for one profile section. |
| 17 | `objectGrid()` | Creates a grid with one `FormField` per key of an object, using the schema spec for `<prefix>.<key>` and marking required fields; skips keys starting with `_` and fields marked hidden. |
| 28 | `listSection()` | Draws a list section (education or experience) inside a card: one fieldset per entry (titled by the schema's `itemTitle`) with a Remove button, and an "+ Add" button that adds a blank entry shaped like the first one. Only the first entry's fields count as required. |
| 29 | `reqFirst()` (inside `listSection`) | Returns the required-field set for the first entry and an empty set for the others. |
| 32 | `draw()` (inside `listSection`) | Redraws all entries and the Add button; called after adding or removing an entry. |
| 63 | `render()` | Builds the whole form: one card per known section in schema order (lists, objects, or single values), with optional sections inside a "More details" fold, then a card for any extra keys in the profile that the schema does not know. |
| 95 | `showMissing()` | Shows the completion box: "Profile N% complete" (or "Profile complete"), "X of Y required fields filled", a bar, and the names of required fields still empty. |
| 108 | `load()` | Loads the profile and its metadata together, builds the required-field set (list indexes like `[0]` removed), shows the completion box and renders. Errors become a toast. |
| 121 | Page object (`mount`, `onShow`) | `id: 'profile'`. `mount()` writes the intro, completion box, form area and a "Save profile" button that sends the whole profile with `PUT /api/profile`, updates the completion box and reports how many required fields are still empty. `onShow` reloads the profile each time the page opens. |

### `frontend/js/pages/QuestionsPage.js`
**What it does:** The Questions page. The top card lists questions from application forms that the bot could not answer, with quick-pick options, a box to answer and "Skip question". The second card lists all saved answers (question, answer, how many times used) that the bot reuses automatically, where you can update, delete, or add your own.
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$`/`$$`/`esc`/`timeAgo` from `frontend/js/lib/dom.js`. Calls `GET /api/questions`, `DELETE /api/questions/{id}`, `POST /api/answers`, `DELETE /api/answers/{id}`.
**If something breaks here, you'd see:** Open questions do not show (while the sidebar badge has a number), Save answer shows an error or the bot keeps asking the same question, or the saved-answers table is empty.

| Line | Function / class | What it does |
|---|---|---|
| 7 | `render()` | Takes `{open, saved}`. Draws each open question with company and time, option buttons that fill the answer box, Save answer, and Skip question (`DELETE /api/questions/{id}`, toast says how many jobs will be skipped). Draws the saved-answers table with an editable answer, use count, Update and Delete (`DELETE /api/answers/{id}`). |
| 43 | `save()` | Rejects an empty answer, then sends `POST /api/answers` with question and answer, redraws with the server's reply and shows a toast (including any profile fields it filled). Returns true on success. |
| 53 | `load()` | Fetches `GET /api/questions` and renders; errors become a toast. |
| 57 | Page object (`mount`, `onShow`, `onState`) | `id: 'questions'`. `mount()` builds both cards and the "Add your own" row (clears the boxes after a successful save). `onShow` loads. `onState` reloads when the number of open questions changes while the page is visible. |

### `frontend/js/pages/ResumesPage.js`
**What it does:** The "Resumes & roles" page. You upload resumes (PDF or Word, by picking or dragging); the server's AI reads each one. For every resume it shows a `RoleCard` with its search settings, plus global filters for all resumes (how recent jobs must be, title words to skip). Save checks each switched-on resume has titles, a job type, a location and a sensible experience range before saving.
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$` from `frontend/js/lib/dom.js`, `subscribe` from `frontend/js/lib/store.js`, `icons`, `field` from `frontend/js/components/controls.js`, `RoleCard` from `frontend/js/components/RoleCard.js`, `openReview` from `frontend/js/components/ResumeReview.js`. Calls `GET`/`POST /api/resumes`, `DELETE /api/resumes/{file}`, `POST /api/resumes/reparse`, `PUT /api/roles`.
**If something breaks here, you'd see:** Uploading a resume shows an error or it never appears, Save shows a validation message like "add at least one job title, or switch it off", saved settings are not used by the next search, or Delete/Re-read do nothing.

| Line | Function / class | What it does |
|---|---|---|
| 11 | `POSTED` (constant) | The "posted within" choices in hours: 1 day, 1 week, 1 month, 3 months. |
| 14 | `template()` | Returns the page HTML: the upload drop zone, the area for resume cards, the global search filters, and Re-read / Save buttons. |
| 37 | `withDefaults()` | Fills missing fields on a role from the saved defaults (empty titles, job types, experience 0-1 years, locations default India with all work types). |
| 46 | `load()` | Fetches `GET /api/resumes`, sets the global filters (an old "posted within" value is rounded up to the nearest choice), and draws one `RoleCard` per resume, creating a switched-off role for a resume that has none. Wires Resume check (updates the button's score) and Delete (after confirmation, `DELETE /api/resumes/{file}`). Errors become a toast. |
| 76 | `upload()` | Sends the chosen files to `POST /api/resumes` as a form, then checks `GET /api/resumes` every 2 seconds (up to a minute) until the AI has read each new file (or failed to), and reloads. |
| 97 | `save()` | Saves the global filters into the roles data, removes empty locations, checks each switched-on role (at least one title, job type and location; min years not above max), then sends `PUT /api/roles`. The toast says how many queued jobs no longer fit and left the queue. |
| 116 | Page object (`mount`, `onShow`) | `id: 'resumes'`. `mount()` draws the template and wires the file picker, drag-and-drop, Save, and Re-read (`POST /api/resumes/reparse`), and subscribes to the live state to reload when a background task (upload or reading) finishes while the page is visible. `onShow` loads. |

### `frontend/js/pages/SettingsPage.js`
**What it does:** The Settings page. Up front: how many jobs to apply to per day, the minimum match score, how many company-site jobs to list per Easy Apply, the daily schedule (run times, and "Start with Windows" on a local PC), and recruiter emails (on/off, per-day cap, follow-up days). Under Advanced: search size and pacing, which sources to use when looking for recruiters (WhatsApp, company website, LinkedIn posts, Hunter.io), and the AI models with their free-tier rate limits.
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$`/`$$`/`esc` from `frontend/js/lib/dom.js`, `refresh` from `frontend/js/lib/store.js`, `field`/`toggle` from `frontend/js/components/controls.js`, `bindTimePicker`/`timePicker` from `frontend/js/components/TimePicker.js`. Calls `GET`/`PUT /api/settings` and `GET`/`POST /api/system/autostart`.
**If something breaks here, you'd see:** Settings show empty boxes or an error toast, Save shows a validation error from the server or changes do not stick, daily runs do not happen at the chosen times, or the "Start with Windows" switch flips back with an error.

| Line | Function / class | What it does |
|---|---|---|
| 11 | `num()` | Returns a number input with the given id and min/max. |
| 13 | `template()` | Returns the page HTML: the Applying, Daily schedule (with the time picker and a hidden Start with Windows box) and Recruiter emails rows, the Advanced fold (search and pacing, finding recruiters, AI models with a limits table and "+ Add model"), and Save settings. |
| 77 | `drawLimits()` | Draws one editable row per AI model limit (model name, requests per minute, per day) with Remove, which reads the current rows, deletes that model and redraws. |
| 86 | `readLimits()` | Reads the limits table back into `settings.llm.limits` (rows with an empty model name are dropped; bad numbers become 1). |
| 95 | `loadAutostart()` | Fetches `GET /api/system/autostart`; shows the "Start with Windows" box only when supported, with its current state. Hides it on error (only the PC's owner can change it). |
| 106 | `load()` | Loads autostart and `GET /api/settings`, fills defaults for missing sections, and fills every input (caps, score, ratio, schedule and times, outreach on/off, cap, follow-up, run size, delay as "30-90", retries, steps, contact sources, Hunter minimum score, model names) and the limits table. Errors become a toast. |
| 139 | `save()` | Reads every input back into the settings object (delay range parsed with defaults 30-90, ratio never negative, `review_before_submit` false and `easy_apply_only` true always, schedule times from the picker, outreach options and channels, models and limits), sends `PUT /api/settings`, keeps the server's answer, shows "Settings saved" and refreshes the live state. |
| 170 | Page object (`mount`, `onShow`) | `id: 'settings'`. `mount()` draws the template, binds the time picker, and wires "+ Add model" (adds a `model-name` row with 5/min and 100/day), Save, and the Start with Windows switch (`POST /api/system/autostart`; switches back with an error toast if it fails). `onShow` loads the settings. |

### `frontend/js/pages/SetupPage.js`
**What it does:** The one-time Setup page, with a guide for each service: the AI model (provider plus Gemini and optional Groq keys), Gmail (your address, Connect Gmail, and for the app owner the Google Cloud credentials upload), the Chrome extension (download and create a connection code), Hunter.io, and Telegram phone alerts. Saved keys are never sent back to the page: it only knows whether each key is saved, and offers Test and Replace. Each section shows a status badge and a counter shows how many of the 3 required steps are done.
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$` from `frontend/js/lib/dom.js`, `getState`/`subscribe` from `frontend/js/lib/store.js`, `field` from `frontend/js/components/controls.js`, `icons`, and `Guide` from `frontend/js/components/Guide.js`. Calls `GET`/`PUT /api/env`, `POST /api/llm/test`, `GET /api/hunter/account`, `POST /api/gmail/credentials`, `POST /api/gmail/connect` or `/api/gmail/web/start`, `POST /api/telegram/find-chat`, `POST /api/telegram/test`, `POST`/`DELETE /api/ext/connect`, and links to `/api/extension.zip`.
**If something breaks here, you'd see:** Badges stay on "Checking" or an error toast appears, a saved key still shows the empty input (or "Saved" never appears), Test gives an error, Connect Gmail is greyed out ("Upload credentials.json below first"), or "Create connection code" shows no code to paste into the extension.

| Line | Function / class | What it does |
|---|---|---|
| 12 | `link()` | Returns an external link that opens in a new tab. |
| 14 | `KEY_TESTS` (constant) | How each saved key is tested with one small request: Gemini and Groq via `POST /api/llm/test?provider=...` ("Working (model)"), Hunter via `GET /api/hunter/account` (searches left this month). |
| 26 | `keyInput()` | Returns a key field: a "Saved · encrypted" line with Test (if a test exists) and Replace, a result line, and a password input with Cancel. Which part shows is set by `showKey()`. |
| 36 | `showKey()` | Shows either the "Saved" line (key saved) or the empty input (no key), hides Cancel and clears the input. |
| 46 | `section()` | Returns one setup card: title, a status badge (starts as "Checking"), the guide and the form. |
| 53 | `template()` | Returns the whole page: intro with the "N of 3" counter and video link, then the AI model, Gmail (with the owner-only credentials fold), Chrome extension, Hunter.io and Phone alerts (Telegram) sections, each with its `Guide`. |
| 160 | `setBadge()` | Sets a section's badge colour (ok, to do, or optional) and text, and marks the card done when ok. |
| 167 | `load()` | Fetches `GET /api/env` and updates everything: provider and Gmail address, saved/not saved for each key, AI badge (key for the chosen provider saved), Gmail badge (Connected / Cannot send / Not connected) and status text, owner-only credentials box, Connect Gmail disabled without credentials, extension badge (Connected / Waiting for the extension / Not connected) and Disconnect button, Hunter and Telegram badges, and the "N of 3 required steps done" counter. Errors become a toast. |
| 205 | `saveEnv()` | Sends the given keys' input values with `PUT /api/env`, shows "Saved" and reloads. |
| 214 | `bind()` | Wires every button: Replace/Cancel for keys, per-key Test (shows "Testing..." then the result or error), the Save buttons for AI, email, Hunter and Telegram, Test for the AI model and Hunter (searches and verifications left and reset date), the credentials.json upload, Connect Gmail (web version goes to `/api/gmail/web/start`; local opens a Google window via `POST /api/gmail/connect`), Telegram Connect and test message, Create connection code (`POST /api/ext/connect`, shows `<site>#<key>` once), Disconnect (`DELETE /api/ext/connect`), and Copy. |
| 215 | `click()` (inside `bind`) | Helper: attaches a click handler to the element with the given id that receives the button. |
| 294 | Page object (`mount`, `onShow`) | `id: 'setup'`. `mount()` draws the template, binds it, and subscribes to the live state to reload when a background task (such as connecting Gmail) finishes while the page is visible. `onShow` loads. |

### `frontend/js/pages/TrackerPage.js`
**What it does:** The Tracker page shows what happened after each application. It has headline numbers (applications, reply rate, interviews, offers, rejections), the 30-day activity chart, a "Reply detection" card that can watch your Gmail for replies from companies you applied to and move cards automatically, a results-by-resume table, and a drag-and-drop board with columns Applied, Replied, Interview, Offer and Rejected. Each card can have notes and, at the interview stage, an "Interview prep" button.
**Used by / uses:** Mounted by `frontend/js/main.js`. Uses `activityChart`/`bindActivityChart` from `frontend/js/components/ActivityChart.js`, `api`/`busy`/`toast` from `frontend/js/lib/api.js`, `$`/`$$`/`esc`/`timeAgo` from `frontend/js/lib/dom.js`. Job titles and "Interview prep" open the panel in `frontend/js/components/JobDetails.js` via `data-details`. Calls `GET /api/tracker`, `POST /api/tracker/{id}`, `POST /api/tracker/replies`, `POST /api/tracker/replies/check`.
**If something breaks here, you'd see:** The board is empty or an error toast appears, a dragged card jumps back with an error, notes are not kept, the reply rate or per-resume numbers do not update after a move, or Reply detection stays "Waiting for Gmail permission" / shows "last check failed".

| Line | Function / class | What it does |
|---|---|---|
| 7 | `STAGE_LABEL` / `STAGE_HINT` (constants) | Display name and one-line hint for each stage column. |
| 15 | `shortResume()` | Shortens a resume file name, e.g. `Resume_SDE.docx` to "SDE". |
| 17 | `card()` | Returns one draggable job card: title (opens details), company, applied time and resume, "HR emailed" and "From email" chips, a stage dropdown, Interview prep (interview stage only), a Note button and a hidden notes box. |
| 36 | `renderBoard()` | Draws one column per stage with its count, hint and cards (filtered by the chosen resume), or "No jobs yet", then binds the board. |
| 49 | `renderDetection()` | Draws the Reply detection card in one of three states: Off (Turn on, disabled without Gmail credentials), waiting for Gmail permission (Allow in Google / Turn off), or On (last checked time, every 2 hours, last error; Check now / Turn off), plus recently detected replies. Turn on/off sends `POST /api/tracker/replies` (and follows a Google redirect if returned); Check now sends `POST /api/tracker/replies/check` and reloads after 15 seconds. |
| 91 | `renderStats()` | Draws the activity chart, the five headline numbers, the per-resume table (applied, replies, reply rate bar, interviews and rate, offers, HR emailed) and the resume filter dropdown. |
| 95 | `stat()` (inside `renderStats`) | Returns one headline number box. |
| 112 | `save()` | Updates a job's stage or notes on screen first, then sends `POST /api/tracker/{id}` with stage and notes. On error puts the job back as it was, shows a toast and redraws; after a stage change refreshes the numbers. |
| 128 | `refreshStats()` | Re-fetches `GET /api/tracker` and redraws only the numbers and per-resume table (not the board). |
| 135 | `moveTo()` | Moves a job to another stage (if different): saves, redraws the board and shows a toast (with a hint to use Interview prep when moved to Interview). |
| 143 | `bindBoard()` | Wires drag start/end on cards, the stage dropdown, the Note button (shows/hides notes) and saving notes on change, and drag over/leave/drop on columns (drop calls `moveTo`). |
| 163 | `load()` | Fetches `GET /api/tracker`, clears the resume filter if that resume no longer appears, and draws stats, reply detection and the board. Errors become a toast. |
| 175 | Page object (`mount`, `onShow`) | `id: 'tracker'`. `mount()` builds the layout (stats, chart, detection card, per-resume table, pipeline with resume filter) and redraws the board when the filter changes. `onShow` loads. |

### `frontend/js/pages/profileSchema.js`
**What it does:** Describes how each profile field should appear on the Profile page: its label, input type (text, number, dropdown, dropdown with "Other", multi-choice, date, yes/no and so on), choices, units and help text, and the order and grouping of sections. It holds no logic; fields not listed here still appear as plain text boxes, and which fields are required comes from the server.
**Used by / uses:** `FIELDS` and `SECTIONS` are used by `frontend/js/pages/ProfilePage.js` (which passes each spec to `frontend/js/components/FormField.js`). Uses no other project files.
**If something breaks here, you'd see:** A profile field shows as a plain text box instead of a dropdown, has the wrong label or choices, appears in the wrong section, or a hidden field (like full name) shows up.

| Line | Function / class | What it does |
|---|---|---|
| 6 | `YES_NO` (constant) | The Yes / No choices used by several dropdowns. |
| 7 | `COUNTRIES` (constant) | Common countries offered for the address country (you can still type another via "Other"). |
| 8 | `STATES` (constant) | Indian states offered for the address state. |
| 11 | `SECTIONS` (constant) | The ordered list of profile sections: personal, address, work preferences, work authorization, education and experience (lists, with how to title each entry), and the optional experience totals, diversity questions and other. |
| 23 | `FIELDS` (constant) | The display spec for each field, keyed by `section.field` (for example `work_preferences.notice_period_days` is a number in days with a hint; `personal.full_name` is hidden because it is built from the name parts). |


---

### Test files (what each one checks)

Run one file with `..\.venv\Scripts\python.exe -m unittest tests.<file_name_without_.py> -v` from `backend/`.
When a feature breaks, the matching test file is the fastest way to reproduce it.

| File | Tests | What it checks |
|---|---|---|
| `backend/tests/helpers.py` | — | `temp_db()`: gives a test a throwaway workspace folder and its own `jobs.db`, so tests never touch your real data (the scheduler is switched off in `tests/__init__.py`) |
| `tests/test_admin.py` | 1 | Admin page is owner-only, shows activity but no secrets; disabling signs a user out; delete removes their data |
| `tests/test_answers.py` | 3 | A reworded question reuses the saved answer (and remembers the new wording); a different question never does |
| `tests/test_auth.py` | 2 | Sign-up with a code, sign-in, reset, users isolated from each other, lockout after wrong passwords |
| `tests/test_badges.py` | 3 | Menu counts: Jobs = every job not applied yet; Questions = each unanswered question once |
| `tests/test_community.py` | 2 | Community shared between accounts; names without emails; only authors edit; owner moderation and limits |
| `tests/test_contact_sources.py` | 5 | Every contact keeps the page it came from; a number in a post belongs to its author; notes greet by name |
| `tests/test_contacts.py` | 15 | Pulling emails/phones out of text; whole-word role addresses; only hiring inboxes; the stricter domain filter (note: `StricterFilterTest` sits below the `if __name__ == "__main__"` block, so it only runs under the full suite) |
| `tests/test_counts.py` | 2 | The bot's daily cap counts only its own Easy Apply applications; totals count everything |
| `tests/test_daily.py` | 9 | Scheduled runs need nobody signed in; not-ready accounts skipped once with a reason; company-site quota; note wording |
| `tests/test_enhancements.py` | 11 | Old-extension warning, deeper search when nothing is new, Follow-company boxes, one follow-up email |
| `tests/test_extension.py` | 26 | The extension key works only on `/api/ext/`; the queue; Start/Stop reach the extension; the server-side Easy Apply agent; the Jobs page's company search and sort on every tab |
| `tests/test_filters.py` | 6 | "N years of experience" detection; title pre-filter; seniority words only for junior searches; LinkedIn search filters |
| `tests/test_gmail_client.py` | 3 | One Gmail connection per thread; waits and retries on Google's rate limit; read emails not downloaded again |
| `tests/test_job_ai_help.py` | 2 | Resume fit and interview prep are kept on the job, rewritten only on request, only for your own jobs; Apply anyway |
| `tests/test_job_details.py` | 1 | Job details and Undo: own jobs only, never undoing the bot's applications |
| `tests/test_limits.py` | 1 | Owner-set daily limits: default and per account; AI stops at the limit; owner never limited |
| `tests/test_linkedin_search.py` | 8 | Public search without sign-in; "Global" means worldwide; wider time window; parsing cards and job pages |
| `tests/test_llm_limits.py` | 4 | Daily limit then Groq fallback; model chain; a daily 429 marks a model exhausted; Stop ends a wait at once |
| `tests/test_outreach_job_ref.py` | 7 | Every email/WhatsApp note names the job and its ID; subject and short role |
| `tests/test_parallel_runs.py` | 1 | Several accounts search at once; Stop stops only your own |
| `tests/test_places.py` | 3 | Places learned from searches; removing Worldwide or lowering experience takes jobs out of the queue |
| `tests/test_profile.py` | 8 | Required profile fields; filling from a resume only fills empty fields; per-resume daily limits |
| `tests/test_profile_sync.py` | 4 | Answers fill matching empty profile fields, converted (pay, notice, dates, yes/no); never overwrite yours |
| `tests/test_readiness.py` | 1 | Start refuses until AI key, resume, profile (and extension) are set, naming the first missing step |
| `tests/test_replies.py` | 5 | Reply detection: narrow Gmail queries, matching emails to jobs, cards only move forward, each email once |
| `tests/test_resume_review.py` | 6 | Resume check counts real jobs, drops made-up "before" lines, honest format checks, saved until the file changes |
| `tests/test_review_fixes.py` | 8 | A role's resume is never a path (security); one broken account doesn't stop others; posts keep author and link |
| `tests/test_safekeep.py` | 3 | Overwritten header rebuilt; worse damage restored from the daily copy; damaged file never replaces a good copy |
| `tests/test_schedule.py` | 1 | Missed scheduled times caught up the same day, never twice |
| `tests/test_security.py` | 8 | Owner-only Google credentials; code-email limits; no account probing; reset signs out others; headers; safe uploads; no file outside your resumes folder can be read |
| `tests/test_server.py` | 1 | The owner's first sign-up code is logged on a new server (nobody else's) |
| `tests/test_sessions.py` | 4 | "Keep me signed in": 30-day sessions renewed on use; browser-only sessions |
| `tests/test_snapshot_fields.py` | 1 | The snapshot marks number-only fields, their limits and their errors |
| `tests/test_upload_names.py` | 2 | Resume names in any language; odd characters can't break saving; no hidden files |
| `tests_e2e/fakes.py` | — | Fake AI (speaks Ollama's API) and fake LinkedIn (public search, job pages, an Easy Apply form) |
| `tests_e2e/harness.py` | — | Starts a real AutoApply server on a free port with throwaway data, plus a real browser |
| `tests_e2e/test_e2e.py` | 15 | Every page in a real browser: public pages, sign-up, every page loads, desktop and phone width |
| `tests_e2e/test_extension_e2e.py` | 1 | The real extension in real Chrome applies to a queued job on the fake Easy Apply form |
| `tests_e2e/test_user_flow_e2e.py` | 1 | A new user from sign-up to recruiter email |
| `tests_e2e/test_docker.py` | 3 | The Docker image builds, serves the site, runs the virtual screen, and opens Chrome on it |

---

## Part 5 — Files that are not code

These have no functions, but a wrong value in them breaks things just as easily.

### Settings and templates

| File | What it is | If it's wrong, you'd see |
|---|---|---|
| [.env.example](../.env.example) | List of app-wide settings (`OWNER_EMAIL`, `PUBLIC_URL`, `DATABASE_URL`, `JWT_SECRET`, `SECRET_KEY`, `RESEND_*`, `GOOGLE_CLIENT_*`, `HOST`, `PORT`, `JOBBOT_WEB_ONLY`). Copy to `.env` and fill in. | No admin page (wrong `OWNER_EMAIL`), signed out on every visit (`PUBLIC_URL` https vs http), "no email sender" |
| [backend/jobbot/templates/settings.json](../backend/jobbot/templates/settings.json) | Starting settings for a new account: min score, daily cap, retries, delays, AI model chains and per-model limits, outreach options, schedule | Wrong model name → 404 from Gemini; limits too high → quota errors |
| [backend/jobbot/templates/roles.json](../backend/jobbot/templates/roles.json) | Starting role (titles, places, job types, experience) for a new resume | Searches find nothing |
| [backend/jobbot/templates/profile.json](../backend/jobbot/templates/profile.json) | Empty profile with every field a form may ask | Forms ask you questions the profile should answer |
| `storage/users/<id>/config/*.json` | Each user's own copy of the three files above (created by `create_workspace()`), edited from the website | Same as above, for one user only |
| `storage/users/<id>/secrets.enc` | That user's keys, encrypted | "key is not set" although it was entered → the server's `SECRET_KEY` changed |
| `storage/app/` | Accounts database, `jwt.key`, `master.key`, Gmail app credentials, `limits.json`, `backups/` | Deleting `jwt.key` signs everyone out; deleting `master.key` makes every saved key unreadable |
| [backend/requirements.txt](../backend/requirements.txt) | Python packages to install | `ModuleNotFoundError` on start |

### Website pages and styles (`frontend/`)

| File | What it is |
|---|---|
| `index.html` | Public landing page (what AutoApply is, Get started) |
| `auth.html` + `js/auth.js` | Sign in, create account, forgot password (one page, three forms) |
| `app.html` + `js/main.js` | The signed-in app shell: sidebar + an empty area where each page module draws itself |
| `docs.html` | User documentation (`/docs`) |
| `about.html`, `privacy.html`, `terms.html` | About you, privacy policy, terms (privacy/terms were needed for Google sign-in) |
| `404.html` | "Page not found" |
| `robots.txt` | Tells search engines what to index |
| `css/tokens.css` | **All colours, spacing, fonts as variables**, light and dark. Change a colour here, it changes everywhere |
| `css/layout.css` | Page structure: sidebar, main area, grid, phone layout (`@media`) |
| `css/components.css` | Buttons, cards, tables, forms, badges, toasts, menus — every reusable piece |
| `css/site.css` | Public pages (landing, about, auth) |
| `css/docs.css` | The documentation page |
| `img/`, `media/` | Your photo, the setup video and its poster |

### Chrome extension (`extension/`)

| File | What it is |
|---|---|
| `manifest.json` | The extension's identity card: name, **version** (bump it on every change so the Dashboard can warn about old copies), permissions (`storage`, `tabs`, `scripting`, `alarms`, `declarativeNetRequestWithHostAccess`), access to `linkedin.com` only, which file is the background worker |
| `popup.html`, `popup.css` | The small window when you click the extension icon (connect with a code, status, Stop) |
| `icons/` | 16/32/48/128 px icons |

### Deployment and CI

| File | What it is | If it's wrong |
|---|---|---|
| [Dockerfile](../Dockerfile) | Recipe for the server image: Python 3.11, Chrome, virtual screen, `TZ=Asia/Kolkata`, health check | Build fails / times wrong / Chrome missing |
| [docker-compose.yml](../docker-compose.yml) | Runs two containers: `app` (AutoApply) and `caddy` (HTTPS); the `jobbot-data` volume keeps all data | Data lost on rebuild if the volume is removed |
| [deploy/Caddyfile](../deploy/Caddyfile) | Caddy config: your address → `app:8000`, automatic HTTPS | Site not reachable / certificate errors |
| [deploy/entrypoint.sh](../deploy/entrypoint.sh) | What the container runs on start: the virtual screen (`Xvfb :99`, which the server's Chrome needs), then `python app.py` | Container restarts in a loop |
| [deploy/install.sh](../deploy/install.sh) | One-command setup of a fresh Ubuntu server: Docker, swap, `.env`, secrets | |
| [start.bat](../start.bat) | Windows: create `.venv`, install, start, open the browser | |
| [.github/workflows/tests.yml](../.github/workflows/tests.yml) | GitHub Actions: run all tests and the Docker test on every push; upload screenshots | Red cross on GitHub commits |
| `.gitignore`, `.dockerignore`, `.gitattributes` | What git/Docker must skip (secrets, storage, venv); line-ending rules | Secrets uploaded to GitHub; huge Docker builds |

### Documentation

| File | What it is |
|---|---|
| [README.md](../README.md) | What AutoApply does, how to install, configuration, layout |
| [docs/DESIGN.md](../docs/DESIGN.md) | Architecture and design decisions — the best single read before an interview |
| [docs/SETUP.md](../docs/SETUP.md) | Getting each key and service |
| [docs/DEPLOY.md](../docs/DEPLOY.md) | Running daily and hosting on a server |
