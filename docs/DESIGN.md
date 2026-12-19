# AutoApply design

How AutoApply is built and why. Read this with the [README](../README.md): the README says what AutoApply does and how to
run it; this document explains how every part works and fits together. For using the app, see `/docs` in the app and
[SETUP.md](SETUP.md).

## Contents

- [Goals and constraints](#goals-and-constraints)
- [The system at a glance](#the-system-at-a-glance)
- [A day in the life of a job](#a-day-in-the-life-of-a-job)
- [Server](#server)
- [Accounts, workspaces and privacy](#accounts-workspaces-and-privacy)
- [Searching and scoring](#searching-and-scoring)
- [Applying: the Chrome extension](#applying-the-chrome-extension)
- [Asking the user](#asking-the-user)
- [Recruiter outreach](#recruiter-outreach)
- [Resume check](#resume-check)
- [Tracker and reply detection](#tracker-and-reply-detection)
- [Community](#community)
- [AI usage](#ai-usage)
- [Scheduling and Stop](#scheduling-and-stop)
- [Frontend](#frontend)
- [Data model](#data-model)
- [Deployment](#deployment)
- [Testing](#testing)
- [Trade-offs](#trade-offs)

## Goals and constraints

- **Free to run.** Gemini's free tier, the user's own Gmail, Hunter.io's free plan, SQLite. No paid service is required.
- **Quality over volume.** Apply only to jobs that fit a resume; never invent facts; ask the user once for anything unknown.
- **Any field.** Nothing is tied to tech: titles, scoring and outreach work for engineering, finance, sales, design and more.
- **The server never signs in to LinkedIn.** Searching uses LinkedIn's public job pages. Applying happens in the user's
  own Chrome, with the LinkedIn login they already use, through the AutoApply extension. No LinkedIn password or session
  ever reaches the server.
- **Hands-off, but never intrusive.** Runs daily on a schedule; the extension works in its own minimized window; the user
  is interrupted only for questions it has never seen.
- **Multi-user and private.** Many people use one installation; their data never mixes.

## The system at a glance

```
 ┌──────────────── User's computer ────────────────┐        ┌──────────────────── Server (Docker) ─────────────────────┐
 │                                                  │        │                                                          │
 │  Browser: the AutoApply website                    │ https  │  Caddy (https)  ──>  FastAPI app (backend/jobbot)        │
 │  (index · auth · app · docs)  ──── /api ─────────┼───────>│                       │                                  │
 │                                                  │        │   routes/   auth, resumes, jobs, tracker, community ...  │
 │  Chrome + AutoApply extension                      │        │   pipeline  search ─> filter ─> score ─> queue           │
 │   - signed in to LinkedIn (the user's own login) │ /api/  │   remote_agent   decides every Easy Apply step           │
 │   - opens queued jobs, shows each page to the   ─┼─ ext ─>│   outreach  finds recruiters, sends Gmail                │
 │     server, does what it says, reports back      │        │   scheduler daily runs, reply checks, Telegram answers   │
 │                                                  │        │                                                          │
 └──────────────────────────────────────────────────┘        │   storage/  accounts DB (shared) + one folder per user   │
                                                             └──────┬──────────────┬──────────────┬──────────────┬──────┘
                                                                    │              │              │              │
                                                              LinkedIn public   Gemini / Groq   Gmail API     Hunter.io,
                                                              job pages         (AI)            (send, read)  Telegram
```

Three pieces:

1. **The server** (`backend/`): a FastAPI app. It serves the website, keeps accounts and data, searches and scores jobs,
   decides every answer on an application form, finds recruiters and sends emails.
2. **The website** (`frontend/`): plain HTML, CSS and ES modules served by the same app. No build step.
3. **The Chrome extension** (`extension/`): runs in each user's own Chrome. It is the only part that touches LinkedIn
   while signed in. It does not decide anything: it shows each page to the server and carries out the server's actions.

## A day in the life of a job

```
 09:30  Scheduler: Nitin's daily search is due
          │
          ▼
 Search LinkedIn's public listings for each resume's titles and places  (linkedin_public.search, f_AL = Easy Apply)
          │   card: "Data Analyst · Acme · Pune"  job id 4001
          ▼
 Read the public job page: description, Easy Apply or company site?    (linkedin_public.get_job)
          │
          ▼
 Rules filter: too senior? years required? duplicate? closed?           (pipeline.discover, ai.scorer)
          │
          ▼
 AI score against every resume: 88/100, best resume Resume_Analyst.docx (ai.scorer)
          │
          ├── company-site job ──> "Apply yourself" tab, with the resume and prepared answers
          │
          ▼  Easy Apply job: status scored, waits in the queue (best score first, failed last)
 Extension check-in (every minute): "start" ──> /api/ext/next returns job 4001
          │
          ▼
 Extension opens the job in its own window, clicks Easy Apply, snapshots the form
          │   [3] input {"label": "Mobile phone number"}  [4] select {"label": "Email address"} ...
          ▼
 Server (remote_agent): AI picks actions from the profile, resume and saved answers
          │   fill [3] "98765 43210" · select [4] · upload resume · click "Next"
          ▼
 Extension carries them out, snapshots again ... until "Your application was sent"
          │
          ▼
 /api/ext/finish: status applied, applied_by bot
          │
          ▼
 Extension reads "Meet the hiring team" and the company's website link ──> /api/ext/contacts
          │
          ▼
 Outreach: careers@acme.example found (info@ skipped) ──> short note + resume from the user's Gmail
          │
          ▼
 Tracker card "Applied" ── reply detection later moves it to Replied / Interview / Offer
```

## Server

`backend/jobbot/`:

| Package | What lives there |
|---|---|
| `api/` | `app.py` (FastAPI app, static files, routes), `security.py` (auth middleware, rate limits), `headers.py` (CSP and security headers), `state.py` (per-user run state, background tasks, the one shared browser), `scheduler.py`, `routes/` (one module per area) |
| `core/` | `config.py` (settings, paths, workspaces, encrypted secrets), `accounts.py` (users, email codes), `db.py` (each user's jobs database), `runtime.py` (Activity log, Stop), `community.py` (shared posts and ratings), `profile_sync.py`, `linkedin_notice.py`, `places.py` (place words learned from jobs), `safekeep.py` (daily database copies and repair), `limits.py` (the owner's daily limits per account) |
| `ai/` | `llm.py` (Gemini, Groq, Ollama with rate limits), `resume_parser.py`, `scorer.py`, `resume_review.py`, `prepare.py` (per-job help: answers for company-site jobs, resume fit, interview prep), `replies.py` (reply detection) |
| `automation/` | `linkedin_public.py` (public search and job pages), `linkedin.py` (URL helpers), `remote_agent.py` (Easy Apply decisions for the extension), `agent.py` (the form-filling rules and the messages the Easy Apply agent sends the AI), `snapshot.py` (turns a page into a compact element list), `contacts.py` and `outreach.py` (recruiters and emails), `browser.py` (the server's own Chrome, used only to read company websites for recruiter contacts) |
| `integrations/` | `gmail.py`, `hunter.py`, `mailer.py` (sign-up codes), `notify.py` (alerts) and `telegram_questions.py` |
| `pipeline.py` | One run: search, filter, score, then hand Easy Apply jobs to the extension |

Request flow: `AuthMiddleware` reads the session cookie (or the extension's bearer token on `/api/ext/*`), sets the
current user and their workspace in a `ContextVar`, and every path the code uses (`config.DATA_DIR`, `RESUME_DIR`, ...)
resolves inside that workspace. Background threads start through `state.spawn()`, which copies that context.

## Accounts, workspaces and privacy

- **Accounts** (`core/accounts.py`, SQLAlchemy): SQLite by default, Postgres when `DATABASE_URL` is set. Tables: `users`
  (email, name, bcrypt hash, Google id, owner and disabled flags) and `email_codes` (an HMAC of each 6-digit code, expiry,
  attempts). The Community tables live here too, because they are shared.
- **Workspaces.** Each account owns `storage/users/<id>` (the owner's is `storage/users/owner`) with `config/` (profile,
  roles, settings), `resumes/` (files, `index.json`, `reviews.json`), `data/jobs.db`, `secrets.enc` (keys, Fernet
  encrypted) and the Gmail token.
- **Sign-in.** Email and a 6-digit code (cool-downs, expiry, attempt limits), or Google OAuth. Sessions are HS256 JWTs in an
  HttpOnly, SameSite=Lax cookie (Secure on https). Non-GET `/api` requests need the `X-JobBot` header (CSRF). Failed
  sign-ins are rate limited.
- **Roles.** The account matching `OWNER_EMAIL` is the owner: Admin page, Community moderation, Gmail app credentials.
- **Daily limits** (`core/limits.py`, `app/limits.json`, next to the accounts database so no account can change its own):
  a default and per-account values for AI requests and applications, 0 = none. `llm._acquire` stops an account's AI
  requests at its limit (`LimitReached`, counted across models in its `llm_usage`), and `config.daily_cap()` lowers the
  bot's daily cap wherever it is read, without changing the account's own setting. The owner is never limited.
- **The extension's key** is a separate token (`typ=extension`), valid only on `/api/ext/*`, revoked by creating a new
  connection code or disconnecting.

## Searching and scoring

- **Search** (`automation/linkedin_public.py`): LinkedIn's guest endpoints. `seeMoreJobPostings/search` returns result
  cards for a title, place, job type, experience level, work mode and time window (`f_TPR`: 1 day to 3 months). `f_AL=true`
  asks for Easy Apply jobs only, so Easy Apply is searched first, then everything else. `jobPosting/{id}` gives the
  description and whether it is Easy Apply (`apply-link-onsite`) or a company site (`offsite`). Requests back off when
  LinkedIn slows down.
- **Rules first, they are free** (`pipeline.discover`, `ai/scorer.py`): seniority words (only when the role is for under
  3 years), years required (also read from the title), the user's blocklist, duplicates (normalised title and company),
  closed posts.
- **AI score** (`ai/scorer.py`): jobs are scored in batches against every resume summary: a 0-100 match, the best resume
  and a one-line reason. A field-neutral prompt; degree and field mismatches score lower.
- **Queue order:** priority (Let the bot apply next), then never-failed before failed, then score.
- **The queue follows your settings** (`pipeline.drop_outside_places`, `core/places.py`): when a resume's places or
  experience change, waiting jobs that no longer fit leave the queue. What a place looks like is learned from the
  jobs its own searches returned (no fixed country or city lists), so it works for any country. The extension only
  takes jobs whose resume is switched on and still exists.

## Applying: the Chrome extension

`extension/` is a Manifest V3 extension with access to `linkedin.com` only.

- **Connecting.** Setup creates a connection code (the extension token). The user pastes it into the extension's page.
- **Check-in** (`background.js`): every minute (Chrome alarm) and after every step, `POST /api/ext/heartbeat` reports what
  it is doing and receives "start" or "stop". The Dashboard's Start, the daily schedule and "Run automatically every day"
  all work through this, so the website and the extension always agree.
- **Applying one job:** `POST /api/ext/next` returns the next job and a session. The extension opens the job in its own
  window (minimized unless the user chooses to watch), clicks Easy Apply (`page.js`), and sends a snapshot of the dialog
  (`snapshot.js`: numbered inputs, selects, radios, buttons with labels and values) to `POST /api/ext/step`.
- **The server decides** (`automation/remote_agent.py`): the AI returns actions (fill, select, check, upload resume,
  click), using only the profile, the chosen resume and saved answers; pay and notice questions use figures the user
  entered (`config.pay_facts`). An expected salary of 0 marks it undisclosed: text fields get "Negotiable", choices the
  negotiable option, number-only fields 0. "Can you join immediately?" is always Yes. The extension executes them and snapshots again, until LinkedIn confirms the application.
- **Finishing:** `POST /api/ext/finish` records applied, failed, external (moved to Apply yourself) or signed out (a
  Dashboard notice). Then the extension reads the hiring team and company website for outreach (`/api/ext/contacts`).
- **Speed:** form steps use the fast "form" model chain first (`llm.models_for("form")`) with a short prompt.
- **Daily limits** are enforced on the server: the overall cap and each resume's own limit count only the bot's
  applications (`applied_by='bot'`).

## Asking the user

When a form asks something the profile and saved answers cannot answer, the question is saved (`questions` table), shown
on the Questions page, and sent to Telegram with the options as buttons if connected. The job is skipped for now. Answers
(from the page or a Telegram reply, collected by the scheduler) are saved in `answers`, also copied into the profile when
they fit a profile field, and reused on every later form. `db.same_question()` matches wording variants without merging
questions that differ in meaning; when it finds nothing, `ai/answers.py` asks the AI whether a saved question asks for
exactly the same fact and saves the new wording, so the next form needs no AI. **Skip question** (`DELETE
/api/questions/{id}`, `db.dismiss_question`) closes a question in every wording without saving anything; jobs that
stopped on it are skipped, since their form cannot be sent without it.

## Recruiter outreach

`automation/contacts.py` collects contacts in order: the job post, the hiring team (profile, contact info and posts, read
by the extension in the user's Chrome), the company website (found through LinkedIn's public company page), then
Hunter.io (verified emails only). `is_job_contact()` keeps hiring inboxes and people and skips general inboxes such as
info@, support@ or sales@. Addresses are never guessed. `outreach.after_apply()` writes a short note (AI), attaches the
job's resume, adds the signature (LinkedIn always; GitHub and portfolio only if filled) and sends it from the user's Gmail,
once per job and within a daily limit. Phone numbers get a ready WhatsApp message instead. Find recruiter on a company-site
job runs the same search in the background and reports progress.

- **Which job.** The note names the role, the company and the job ID (the company's own ID from the description, else
  the LinkedIn ID from the job link); if the AI leaves them out, a "Role: ..., Job ID: ..." line is added, and the email
  subject is given the title.
- **Who.** The extension (1.0.2+) reads hiring posts one by one (`JOBBOT_POSTS`: link, author, author's title, text), so
  a number or address found in a post is tied to the person who posted it. Notes greet a known person by first name.
- **Where from.** Every contact keeps `source_url`, the page it was found on (job post, profile, contact info, post,
  company site), shown as a link on HR contacts.

## Resume check

`ai/resume_review.py`: one AI request reads the resume like a recruiter, with the user's target titles and the 12
best-matching jobs AutoApply found for it. The AI writes the verdict, strengths, top fixes, rewrites and candidate missing
skills; everything countable is counted in code so numbers are real:

- a rewrite is kept only if its original line is really in the resume (contact lines never),
- a missing skill is kept only if the resume does not mention it and the user's jobs do; the count is how many of them,
- format checks (email, phone, LinkedIn link, length, lines with numbers) are measured, and blended into the format score.

The review is saved in `resumes/reviews.json` and reused until the file changes. It never edits the resume.

## Tracker and reply detection

Applied jobs carry a stage (applied, replied, interview, offer, rejected), its time and source (you or email), and notes.
With reply detection on, `ai/replies.py` runs narrow Gmail searches (LinkedIn application senders, recruiter domains,
company names, recent days only), matches emails to applications and asks the AI to classify them. Cards only move
forward; each email is read once (`reply_scans`); unrelated emails never reach the AI. Turning it on asks Google for read
access: through `credentials.json` on a PC, through Google sign-in (`/api/gmail/web/start?read=true`) on the web
version, which returns to the Tracker.

**Per-job AI help** (`ai/prepare.py`, `POST /api/jobs/{id}/prepare|fit|interview`, `?refresh=1` to write again). Each is
written from the job description, the resume picked for the job and the profile, never inventing facts, and is kept in
its own column on the job (`prepared`, `fit`, `interview`) so the AI runs once per job. Fit lists matched and missing
requirements, keywords to add and resume edits. Interview prep (offered on Interview cards) gives a company brief, what
will be tested, likely questions with answer hints from the resume, questions to ask and topics to revise.

## Community

`core/community.py` and `routes/community.py`: ratings (one per user, 1 to 5), posts (Achievement, Experience,
Suggestion, Issue), public replies and Helpful votes, shared by every signed-in user. Authors appear as first name and last
initial built only from name words (`display_name`), never an email, surname, number or account id. Only authors edit;
authors or the owner delete. The owner hides posts or replies and marks issues and suggestions Planned or Fixed; new
issues reach the owner on Telegram. Daily post and reply limits stop floods.

## AI usage

`ai/llm.py` wraps Gemini (Groq and Ollama as alternatives) with a fallback chain of free models per purpose (scoring,
agent, form), per-model requests-per-minute and per-day limits recorded in SQLite so the free tier is never exceeded, an
automatic switch to Groq when every Gemini model is used up, tolerant JSON parsing (`ask_json`), and waits that Stop can
interrupt.

## Scheduling and Stop

`api/scheduler.py` checks every 30 seconds for every active account: daily search slots that are due (caught up within
6 hours, never repeated after a restart), hourly checks for jobs just posted (on unless switched off, 8:00 to 22:00, one
account at a time, longest wait first), reply detection every 2 hours, and Telegram answers. Stop is cooperative:
`runtime.in_run` marks a run, and `runtime.wait()` and `check_stop()` end it promptly at the next step; the extension
hears "stop" on its next check-in. The server uses `TZ=Asia/Kolkata`, so times match the user's clock.

## Frontend

- Plain HTML, CSS and ES modules, no build step. `js/lib/` (api client, store, theme, site details), `js/components/`
  (sidebar, form fields, role card, resume check panel, icons), `js/pages/` (one module per page with `mount`, `onShow`
  and `onState`). `lib/store.js` polls `/api/state` every 2 seconds for run status, the extension's state and the log.
- `css/tokens.css` defines the light and dark themes (system setting or the toggle), the shared contact rows and icons;
  `layout.css` and `components.css` style the app; `site.css` the public pages; `docs.css` the documentation.
- One indigo accent, red only for errors; Inter for text; no decorative animation; every page works at phone width.

## Data model

Shared (accounts database): `users`, `email_codes`, `community_ratings`, `community_posts`, `community_replies`,
`community_votes`.

Per user (`data/jobs.db`):

| Table | Holds |
|---|---|
| `jobs` | Every job found: score, best resume, apply type, status (scored, applied, manual, needs_answer, failed...), who applied (bot or you), priority, tracker stage and notes, and the AI help kept for it (prepared answers, resume fit, interview prep) |
| `answers` / `questions` | Saved answers and questions waiting for the user |
| `contacts` / `outreach` | Recruiter contacts found (with the page each came from) and messages sent |
| `reply_scans` | Gmail messages already checked |
| `llm_usage` | AI requests per model per day |

**Keeping it safe** (`core/safekeep.py`). On every start and once a day, each database (accounts and every `jobs.db`)
is checked and copied to `app/backups/` (one copy a day, 7 kept; a damaged file never replaces a good copy). An
overwritten header is rebuilt exactly: the first 24 bytes are SQLite's fixed header, and the page size follows from the
file size and the page count stored right after them. This happened on the server once, when a closed network
connection's file number had been reused for `accounts.db` and the connection's closing message landed in it. Worse
damage is restored from the newest good copy. The damaged file is always kept next to it.

## Deployment

`Dockerfile` builds the app with Chrome (used headless on the server only for company websites). `docker-compose.yml` runs
it with Caddy, which serves https with a free automatic certificate. `deploy/install.sh` sets up a fresh Ubuntu server
(Docker, `.env`, secrets) in one command; data lives in a Docker volume (`/data`). Updating is `git pull` and
`docker compose up -d --build`. See [DEPLOY.md](DEPLOY.md). On Windows, `start.bat` runs the same app locally.

## Testing

`backend/scripts/test_all.py` runs four suites:

- **Unit tests** (`backend/tests`): every module, in a throwaway storage folder with the scheduler off, so they never
  touch real data.
- **End-to-end** (`backend/tests_e2e`): a real server and a real Chrome against stand-ins for the AI (Ollama's API) and
  LinkedIn (`fakes.py`), so nothing reaches the internet.
- **Chrome extension:** loads the real extension and applies to a stand-in Easy Apply form end to end.
- **New user, start to finish:** sign-up to recruiter email, every page's wording, no console errors, and every page at
  phone width.

GitHub Actions runs them on every push.

## Trade-offs

- **Applying in the user's Chrome, not on the server.** LinkedIn trusts the user's own browser and login, and no session
  is ever stored on the server. The cost: Chrome must be open for applications to go out (searching does not need it).
- **The server decides, the extension only acts.** All logic, prompts and limits stay in one place and update without
  reinstalling the extension; each form step is a round trip.
- **Polling instead of WebSockets.** Simpler, and fast enough for a dashboard and a one-minute check-in.
- **SQLite per workspace.** Zero setup and easy to delete per account; accounts and Community can use Postgres when hosted.
- **Public search pages.** No login and no ban risk for searching, but only what LinkedIn shows publicly.
