# Setup guide

Everything here is free. The Setup page in the app explains each step next to the field it belongs to; this
page is the same guide in one place.

## 1. Start the app

Double-click **`start.bat`** in the project folder. The first time it installs Python packages (a few minutes),
then opens **http://127.0.0.1:8000**.

By hand, from the project folder:

```
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
copy .env.example .env
cd backend
..\.venv\Scripts\python.exe app.py
```

## 2. Create your account

- **Email and password:** enter your email, type the 6-digit code that arrives in that inbox, then choose a
  password (8+ characters, letters and numbers).
- **Google:** click *Continue with Google* (needs `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, see step 8).

The account whose email matches `OWNER_EMAIL` in `.env` gets the owner's workspace (`storage/users/owner`).

## 3. Gemini API key (2 min)

1. Open https://aistudio.google.com and sign in with any Google account.
2. Click **Get API key**, then **Create API key**. No card is needed.
3. Paste it on the Setup page and click **Test**. The key is stored encrypted and never shown again; the page
   only says that it is saved.

## 4. Gmail (15 min, once per installation)

Gmail is used only to send your notes to recruiters from your address. Easy Apply needs no email login.

1. Open https://console.cloud.google.com and create a project named `job-bot`.
2. Search **Gmail API** and click **Enable**.
3. **Google Auth Platform**: Get started, app name `job-bot`, audience **External**, then Create.
4. **Audience**: add your Gmail under *Test users*, then **Publish app** so the login does not expire.
5. **Clients**: Create client, type **Desktop app**, then **Download JSON**.
6. The owner uploads that file on the Setup page (it is saved as `storage/app/credentials.json`).
7. Every user then clicks **Connect Gmail** and allows sending email (the inbox is never read).

## 5. Chrome extension (Easy Apply)

AutoApply never signs in to LinkedIn. It searches LinkedIn's public job listings, and Easy Apply runs in your own Chrome,
with the LinkedIn login you already use there:

1. On **Setup → Chrome extension**, click **Download extension** and unzip it.
2. In Chrome open `chrome://extensions`, switch on **Developer mode**, click **Load unpacked** and choose the
   unzipped `job-bot-extension` folder (the one with `manifest.json` inside). Pin AutoApply from the puzzle-piece menu.
3. Click the AutoApply icon: a AutoApply tab opens. On Setup click **Create connection code**, then **Copy**, paste it in
   that tab and click **Connect**.
4. Press **Start** on the Dashboard, or turn on **Run every day** in Settings (hourly checks for new jobs are on by default): the extension then applies by
   itself while Chrome is open. Keep that Chrome signed in to linkedin.com.

AutoApply still decides what to fill (profile, saved answers, AI) and keeps the daily limit; new questions appear on the
site as usual. "Apply now" on a job puts it first in line for the extension.

## 6. Hunter.io and Telegram (optional)

- **Hunter.io** finds recruiter emails for top matches. Sign up at https://hunter.io (25 free searches a month),
  copy the key from *API* in your dashboard and paste it on the Setup page.
- **Telegram** sends you a message when the bot needs you. Create a bot with **@BotFather**, paste the token,
  send the bot any message, then click **Find chat**.

## 7. Resumes, roles and profile

- **Resumes:** upload each resume and choose its job titles, job types, experience and locations.
- **Profile:** fill in the facts used on forms (notice period, expected salary, and so on).
- **Settings:** daily limit, minimum match score, the daily schedule, and **Check for new jobs every hour** (on by default): a
  small search each hour from 8:00 to 22:00 for jobs just posted.

Then click **Start** on the Dashboard.

## 8. Sign in with Google (optional)

1. In the same Google Cloud project, **Clients**, Create client, type **Web application**.
2. Authorised redirect URI: `http://127.0.0.1:8000/api/auth/google/callback` (or your public URL).
3. Put the client id and secret in `.env` as `GOOGLE_CLIENT_ID` and `GOOGLE_CLIENT_SECRET`, then restart.

## 9. Sending sign-up codes

Codes go to the address the person typed. They are sent through Resend when `RESEND_API_KEY` and `RESEND_FROM`
are set (Resend needs a verified domain to deliver to other people), otherwise from the owner's connected Gmail.

## 10. Deploying the accounts database

Set `DATABASE_URL` to a Postgres URL (Neon works), and set long random values for
`JWT_SECRET` and `SECRET_KEY`. Without `DATABASE_URL` accounts are kept in `storage/app/accounts.db`.

## Where things are

| Path | What it is |
|---|---|
| `storage/app/accounts.db` | accounts and sign-up codes (SQLite) |
| `storage/app/*.key` | encryption and signing keys |
| `storage/app/backups` | daily copies of every database (last 7 days) |
| `storage/users/<account>/config` | roles, profile, settings |
| `storage/users/<account>/resumes` | resumes and their summaries |
| `storage/users/<account>/data` | jobs database and the log of every application |
| `storage/users/<account>/secrets.enc` | that account's API keys, encrypted |

## Help

Contact Nitin Kumar at nitbit710@gmail.com or https://linkedin.com/in/nitbit07.
