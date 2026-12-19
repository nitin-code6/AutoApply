# Running and deploying AutoApply

AutoApply has two parts:

- **The website and accounts.** Can run anywhere.
- **The bot.** It searches LinkedIn's public job listings (no LinkedIn login) and scores jobs, here. Easy Apply runs in
  each user's own Chrome through the AutoApply extension, with the LinkedIn login they already use.

Pick the setup that matches what you want.

| You want | Use |
|---|---|
| The bot to apply for you every day | [1. Run daily on your PC](#1-run-daily-on-your-pc) |
| Friends to sign up and use the bot on your PC | [2. Public link with Cloudflare Tunnel](#2-public-link-with-cloudflare-tunnel-recommended) |
| Anyone can open it from a link, sign up and use it | [3. Web version on a server (Azure for Students)](#3-web-version-on-a-server-azure-for-students) |

## 1. Run daily on your PC

1. Start the app with `start.bat` and sign in.
2. **Settings → Daily schedule:** turn on **Run every day** and enter times, for example `09:30, 18:30`.
   **Check for new jobs every hour** (8:00 to 22:00) is on by default and catches jobs soon after they are posted.
3. Turn on **Start with Windows**. AutoApply then starts hidden when you sign in to Windows.
4. Keep the PC on (or set Windows to wake for the scheduled times). Runs missed while it was asleep are caught up within 6 hours.

Logs from the hidden server are in `storage/app/server.log`.

## 2. Public link with Cloudflare Tunnel (recommended)

This publishes the app running on your PC at a public https address, for free. Everything works, including the bot,
because it is the same server.

1. Install cloudflared:
   ```bash
   winget install --id Cloudflare.cloudflared
   ```
2. Quick test (temporary random address):
   ```bash
   cloudflared tunnel --url http://127.0.0.1:8000
   ```
3. For a permanent address on your own domain, follow
   [Cloudflare's guide to locally-managed tunnels](https://developers.cloudflare.com/cloudflare-one/connections/connect-networks/do-more-with-tunnels/local-management/create-local-tunnel/)
   and install it as a Windows service so it starts with the PC.
4. In `.env` set:
   ```
   PUBLIC_URL=https://your-address
   OWNER_EMAIL=you@gmail.com
   ```
   For Google sign-in, add `https://your-address/api/auth/google/callback` as a redirect URI in Google Cloud.
5. Restart AutoApply.

Notes: accounts share one browser, so their runs take turns; the PC must stay on.

## 3. Web version on a server (Azure for Students)

The web version lets anyone open AutoApply from a link, sign up and use everything, with you as admin. It runs in Docker on
a Linux server: Chrome runs on a virtual screen (for recruiter look-ups), Gmail is connected in the user's own browser, and Caddy serves it over https with a free certificate.

Any Ubuntu server with 4 GB of memory works. These steps use **Azure for Students** ($100 free credit a year, no card).

### Step 1: create the server

1. Sign in at [portal.azure.com](https://portal.azure.com) with your student account.
2. Search **Virtual machines** → **Create → Azure virtual machine**.
3. **Basics**:
   - Subscription: **Azure for Students**. Resource group: **Create new** → `jobbot`.
   - Virtual machine name: `jobbot`. Region: **(Asia Pacific) Central India**.
   - Image: **Ubuntu Server 22.04 LTS - x64 Gen2**.
   - Size: **Standard_B2ats_v2** (2 vCPUs, 1 GiB) is free for 12 months (750 hours a month), enough for you and a
     few users; the installer adds swap space so Chrome fits. For more users pick **Standard_B1ms** (2 GiB, about
     $15 a month from the credit) or **Standard_B2s** (4 GiB, about $30 a month).
   - Authentication type: **SSH public key**. Username: `azureuser`. Key pair name: `jobbot-key`.
   - Public inbound ports: **Allow selected ports** → tick **SSH (22)**, **HTTP (80)** and **HTTPS (443)**.
4. **Disks**: OS disk size **64 GiB**, type **Premium SSD** (a 64 GiB P6 disk is free for 12 months).
5. **Review + create** → **Create** → **Download private key and create resource**. Keep the downloaded
   `jobbot-key.pem`; it is the only way to log in.
6. When it finishes, click **Go to resource** and copy the **Public IP address**.

To make the credit last: on the VM page, **Auto-shutdown** stays off (the bot needs to run daily), and you can pick a
smaller size later under **Size**.

### Step 2: connect to the server

On your PC, in PowerShell:

```bash
ssh -i $HOME\Downloads\jobbot-key.pem azureuser@YOUR_PUBLIC_IP
```

If Windows says the key file is too open: right-click it → Properties → Security → Advanced → **Disable inheritance**
→ remove everyone except your own user.

### Step 3: install AutoApply

On the server:

```bash
git clone https://github.com/nitin-code6/AutoApply.git && cd job-bot && bash deploy/install.sh
```

It installs Docker, asks for your email (the owner account) and a domain (press Enter to use a free address like
`20-1-2-3.sslip.io`), creates the settings with new secret keys, and starts AutoApply. The first build takes 5 to 10
minutes. At the end it prints the address of your site.

### Step 4: create your owner account

1. Open the address it printed and click **Get started** with your owner email.
2. The server has no email sender yet, so your code is in the server log:
   ```bash
   sudo docker compose logs app | grep owner
   ```
   Only the owner's code is ever written there.
3. Finish sign-up. Your account has the **Admin** page. Under **Usage and limits** you can cap AI requests and
   applications per day for everyone, or per account.

### Step 5: Google sign-in and Gmail (so everyone can sign up)

Sign-up codes for other people are sent from your Gmail, and every user connects their own Gmail, through one Google
"Web application" login:

1. In [Google Cloud Console](https://console.cloud.google.com), open your `job-bot` project (Gmail API already enabled).
2. **Google Auth Platform → Clients → Create client → Web application**:
   - Authorised JavaScript origins: `https://YOUR_SITE`
   - Authorised redirect URIs: `https://YOUR_SITE/api/auth/google/callback` and `https://YOUR_SITE/api/gmail/web/callback`
3. **Audience**: make sure the app is **In production** (Publish app).
4. Put the client id and secret in the server's settings:
   ```bash
   nano ~/job-bot/.env
   ```
   Fill `GOOGLE_CLIENT_ID=` and `GOOGLE_CLIENT_SECRET=`, save (Ctrl+O, Enter, Ctrl+X), then restart:
   ```bash
   cd ~/job-bot && sudo docker compose up -d
   ```
5. In the site, **Setup → Gmail → Connect Gmail**: Google opens in your browser; allow sending. From now on sign-up
   codes go out from your Gmail to whatever address people enter, and "Continue with Google" works too.

Google lets up to 100 people connect Gmail before the app needs Google's review; they see an "unverified app" screen
and click **Advanced → Go to job-bot**.

### Step 6: the Chrome extension

Each user opens **Setup → Chrome extension**, downloads the extension, loads it in Chrome (`chrome://extensions`,
Developer mode, Load unpacked) and connects it with the code from Setup. Easy Apply then runs in their own Chrome with
the LinkedIn login they already use; the server never signs in to LinkedIn.

### Updating and looking after it

```bash
cd ~/job-bot && bash deploy/install.sh          # update to the newest version (settings and data are kept)
sudo docker compose logs -f app                  # live log
sudo docker compose restart app                  # restart
```

All data (accounts, resumes, logins, jobs) lives in the Docker volume `job-bot_jobbot-data`, which survives updates and
restarts. A free https certificate is renewed automatically.

- **Backups.** Every database is copied once a day to `/data/app/backups` (7 days kept) and checked on every start; a
  damaged file is repaired or restored from those copies. They are on the same disk, so also copy them somewhere else
  (for example Google Drive with rclone) to survive losing the server.
- **Faster updates.** The first build installs Chrome and the Python packages; later builds reuse that step unless
  `backend/requirements.txt` or `backend/constraints.txt` changes. Don't run `docker builder prune`: it deletes that
  saved step and the next update installs everything again.
- **Package versions.** The image installs the exact versions in `backend/constraints.txt` (what runs live), so a
  rebuild never brings in an untested release. To upgrade one, change its version there, run the tests, then deploy.
- **A download warning** such as `SSLEOFError ... Retrying` during a build is usually a short network blip; the build
  retries on its own. If every retry fails on the same address, it is the handshake, not the network: the image already
  limits OpenSSL to the classic key exchanges (`/etc/ssl/jobbot-openssl.cnf`), because a newer base image's
  post-quantum handshake timed out on this server.

### Your own domain (later)

Buy a domain, add an **A record** pointing to the server's IP, then in `~/job-bot/.env` set `SITE_ADDRESS=yourdomain.com`
and `PUBLIC_URL=https://yourdomain.com`, run `sudo docker compose up -d`, and add the new address to the Google client's
origins and redirect URIs.

Other servers work the same way: on Oracle Cloud's free server (needs a card for verification) or any VPS, open ports
80 and 443, then run the same install command.

## Updating the PC version

```bash
git pull
```
Then restart AutoApply (close it and run `start.bat`). New Python packages, if any, are installed automatically.
