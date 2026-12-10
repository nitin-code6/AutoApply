"""Gmail: sends your notes to recruiters from your own address, and (only if you turn on reply detection)
reads recruiter replies for the application tracker.

A normal connection asks only for permission to send (plus your address). Read access is asked for separately,
when you switch on reply detection on the Tracker page.
"""
import base64
import html
import re
import threading
import time

from jobbot.core import config
from jobbot.core.config import APP_DATA

READ_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SEND_SCOPE = "https://www.googleapis.com/auth/gmail.send"
EMAIL_SCOPE = "https://www.googleapis.com/auth/userinfo.email"
SCOPES = [SEND_SCOPE, EMAIL_SCOPE, "openid"]  # asked for on (re)connect: send only, plus which address it is
CREDENTIALS = APP_DATA / "credentials.json"  # the Google Cloud app (one per installation)


def token_path():
    """The current user's Gmail login."""
    return config.workspace() / "token.json"

# One Gmail connection per thread and user: Google's client (httplib2) is not safe to share between threads. A shared
# one was used at once by the reply check, Check now and recruiter emails; they closed its connection under each other
# ("'NoneType' object has no attribute 'close'"), and a connection closed twice frees its file number, which another
# file can get and then receive that connection's bytes (how accounts.db was overwritten on 27 Oct 2026).
_services = threading.local()  # .by_user: workspace -> (login version, connection)
_login_version: dict = {}      # workspace -> bumped when the Gmail login changes, so every thread reconnects


def _forget():
    key = str(config.workspace())
    _login_version[key] = _login_version.get(key, 0) + 1

def authorize(interactive: bool = True, scopes: list[str] | None = None):
    """Returns Gmail credentials, running the browser login once if needed."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    creds = None
    if token_path().exists():
        creds = Credentials.from_authorized_user_file(str(token_path()))  # keep the scopes that were granted
    if creds and creds.valid:
        return creds
    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
            token_path().write_text(creds.to_json())
            return creds
        except Exception:
            creds = None
    if not interactive:
        raise RuntimeError("Gmail login expired: click Connect Gmail on the Setup page")
    if not CREDENTIALS.exists():
        raise RuntimeError(f"Missing {CREDENTIALS}. See SETUP.md step 3.")
    flow = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), scopes or SCOPES)
    creds = flow.run_local_server(port=0)
    token_path().write_text(creds.to_json())
    return creds


def web_ready() -> bool:
    """Gmail can be connected in the user's own browser: a Google "Web application" client is configured
    (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET, the same one used for Google sign-in)."""
    import os
    return bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))


def _web_flow(redirect_uri: str, read: bool):
    import os
    from google_auth_oauthlib.flow import Flow
    config_ = {"web": {"client_id": os.getenv("GOOGLE_CLIENT_ID"), "client_secret": os.getenv("GOOGLE_CLIENT_SECRET"),
                       "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                       "token_uri": "https://oauth2.googleapis.com/token"}}
    return Flow.from_client_config(config_, SCOPES + ([READ_SCOPE] if read else []), redirect_uri=redirect_uri,
                                   autogenerate_code_verifier=False)


def web_auth_url(redirect_uri: str, read: bool, state: str) -> str:
    url, _ = _web_flow(redirect_uri, read).authorization_url(
        access_type="offline", prompt="consent", include_granted_scopes="false", state=state)
    return url


def web_finish(redirect_uri: str, read: bool, code: str) -> str:
    """Exchanges the code from Google, saves the current user's Gmail login and returns the address."""
    from googleapiclient.discovery import build
    flow = _web_flow(redirect_uri, read)
    flow.fetch_token(code=code)
    creds = flow.credentials
    token_path().parent.mkdir(parents=True, exist_ok=True)
    token_path().write_text(creds.to_json())
    _forget()
    address = build("oauth2", "v2", credentials=creds, cache_discovery=False).userinfo().get().execute()["email"]
    account_file().parent.mkdir(parents=True, exist_ok=True)
    account_file().write_text(address, encoding="utf-8")
    return address


def account_file():
    return config.DATA_DIR / "gmail_account.txt"


def connect_account(read: bool = False) -> str:
    """Runs the Google login (opens your browser) and returns the connected address.
    read=True also asks for read access (reply detection)."""
    from googleapiclient.discovery import build
    creds = authorize(interactive=True, scopes=SCOPES + ([READ_SCOPE] if read else []))
    _forget()
    try:
        address = build("oauth2", "v2", credentials=creds, cache_discovery=False).userinfo().get().execute()["email"]
    except Exception as e:
        if "has not been used in project" in str(e) or "accessNotConfigured" in str(e):
            project = re.search(r"project=(\d+)", str(e))
            url = ("https://console.developers.google.com/apis/api/gmail.googleapis.com/overview"
                   + (f"?project={project.group(1)}" if project else ""))
            raise RuntimeError(f"Gmail API is switched off in your Google Cloud project. Open {url}, click "
                               f"Enable, wait 1-2 minutes, then click Connect Gmail again.") from None
        raise
    account_file().parent.mkdir(parents=True, exist_ok=True)
    account_file().write_text(address, encoding="utf-8")
    return address


def _granted() -> list[str]:
    if not token_path().exists():
        return []
    import json
    return json.loads(token_path().read_text(encoding="utf-8")).get("scopes", [])


def can_send() -> bool:
    """True if the saved Gmail login includes permission to send email."""
    return SEND_SCOPE in _granted()


def can_read() -> bool:
    """True if the saved Gmail login includes read access (needed for reply detection)."""
    return READ_SCOPE in _granted()


def _execute(request, tries: int = 5):
    """Runs a Gmail request; when Google says "too many requests" (per-minute quota), waits and tries again."""
    from googleapiclient.errors import HttpError
    for attempt in range(tries):
        try:
            return request.execute()
        except HttpError as e:
            limited = e.resp.status == 429 or (e.resp.status == 403 and "rateLimitExceeded" in str(e))
            if not limited or attempt == tries - 1:
                raise
            time.sleep(min(60, 4 * 2 ** attempt))


def search(query: str, max_results: int = 50, skip=None) -> list[dict]:
    """Messages matching a Gmail search, newest first: id, from, subject, received (epoch seconds), text.
    skip(message_id) -> True leaves out a message without downloading it (one already read)."""
    out = []
    res = _execute(_gmail().users().messages().list(userId="me", q=query, maxResults=max_results))
    for ref in res.get("messages", []):
        if skip and skip(ref["id"]):
            continue
        msg = _execute(_gmail().users().messages().get(userId="me", id=ref["id"], format="full"))
        headers = {h["name"].lower(): h["value"] for h in msg["payload"].get("headers", [])}
        plain, rich = _body_text(msg["payload"])
        text = plain or re.sub(r"<[^>]+>", " ", html.unescape(rich))
        out.append({"id": ref["id"], "thread_id": msg.get("threadId"), "from": headers.get("from", ""),
                    "subject": headers.get("subject", ""), "received": int(msg.get("internalDate", 0)) / 1000,
                    "text": re.sub(r"\s+", " ", text).strip()})
    return out


def build_email(to: str, subject: str, body: str, attachments: list | None = None, sender: str = "",
                html: str | None = None, in_reply_to: str = "", sender_name: str = ""):
    """A plain-text email with optional file attachments (e.g. the resume). It carries its own Message-ID, so a
    later follow-up can answer it (in_reply_to: that Message-ID)."""
    import mimetypes
    from email.message import EmailMessage
    from email.utils import make_msgid
    from pathlib import Path
    msg = EmailMessage()
    msg["To"] = to
    from email.utils import formataddr
    msg["From"] = formataddr((sender_name, sender)) if sender_name and sender else sender
    if sender_name:  # an automatic account email (a code), not a person writing: mail apps file it as such
        msg["Auto-Submitted"] = "auto-generated"
    msg["Subject"] = subject
    msg["Message-ID"] = make_msgid(domain=(sender.split("@")[-1] if "@" in sender else None))
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
        msg["References"] = in_reply_to
    msg.set_content(body)
    if html:  # designed version; email apps that cannot show it use the plain text above
        msg.add_alternative(html, subtype="html")
    for path in attachments or []:
        path = Path(path)
        mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        maintype, subtype = mime.split("/", 1)
        msg.add_attachment(path.read_bytes(), maintype=maintype, subtype=subtype, filename=path.name)
    return msg


def send_email(to: str, subject: str, body: str, attachments: list | None = None, html: str | None = None,
               thread_id: str = "", in_reply_to: str = "", sender_name: str = "") -> dict:
    """Sends the email from the connected Gmail; thread_id + in_reply_to send it as a reply in that thread.
    Returns {"id", "thread_id", "message_id"}: where it went, for a later follow-up."""
    import base64
    if not can_send():
        raise RuntimeError("Gmail sending is not allowed yet: click Connect Gmail again on the Setup page")
    msg = build_email(to, subject, body, attachments, sender=connected_account(), html=html, in_reply_to=in_reply_to,
                      sender_name=sender_name)
    raw = base64.urlsafe_b64encode(msg.as_bytes()).decode()
    payload = {"raw": raw, **({"threadId": thread_id} if thread_id else {})}
    sent = _gmail().users().messages().send(userId="me", body=payload).execute()
    return {"id": sent.get("id", ""), "thread_id": sent.get("threadId", ""),
            "message_id": _header(sent.get("id", ""), "Message-ID") or msg["Message-ID"]}


def _header(gmail_id: str, name: str) -> str:
    """One header of a message as Gmail stored it (Gmail may replace the Message-ID it was given). Needs read
    access; without it the caller keeps what it set."""
    if not gmail_id or not can_read():
        return ""
    try:
        msg = _execute(_gmail().users().messages().get(userId="me", id=gmail_id, format="metadata",
                                                         metadataHeaders=[name]))
    except Exception:
        return ""
    return next((h["value"] for h in msg.get("payload", {}).get("headers", []) if h["name"].lower() == name.lower()), "")


def find_sent(to: str, subject: str) -> dict | None:
    """An email sent earlier to `to` with exactly this subject (the first one, if there are several), as
    {"thread_id", "message_id"}; None when it is not in Sent."""
    words = re.sub(r'["\\]', " ", subject or "").strip()
    if not to or not words:
        return None
    res = _execute(_gmail().users().messages().list(userId="me", q=f'in:sent to:{to} subject:"{words}"', maxResults=10))
    for ref in reversed(res.get("messages", [])):  # oldest first: the first email, not a later reply
        msg = _execute(_gmail().users().messages().get(userId="me", id=ref["id"], format="metadata",
                                                         metadataHeaders=["Subject", "Message-ID"]))
        headers = {h["name"].lower(): h["value"] for h in msg.get("payload", {}).get("headers", [])}
        if headers.get("subject", "").strip().lower() == subject.strip().lower() and headers.get("message-id"):
            return {"thread_id": msg.get("threadId", ""), "message_id": headers["message-id"]}
    return None


FREE_MAIL = {"gmail.com", "googlemail.com", "yahoo.com", "yahoo.co.in", "outlook.com", "hotmail.com", "live.com",
             "icloud.com", "rediffmail.com", "proton.me", "protonmail.com", "aol.com", "zoho.com"}


def heard_back(thread_id: str, recipient: str, since_iso: str) -> bool:
    """True when anyone answered the first email: a message in its thread from someone other than you, or any email
    since then from that person or from their company's domain (a colleague answering, or a new thread). Facts from
    Gmail only: what they wrote does not matter ("thanks", "forwarding your resume", an auto-reply all count)."""
    from datetime import datetime
    me = (connected_account() or "").lower()
    if thread_id:
        thread = _execute(_gmail().users().threads().get(userId="me", id=thread_id, format="metadata",
                                                          metadataHeaders=["From"]))
        for msg in thread.get("messages", []):
            sender = next((h["value"] for h in msg.get("payload", {}).get("headers", []) if h["name"].lower() == "from"), "")
            if "SENT" not in msg.get("labelIds", []) and (not me or me not in sender.lower()):
                return True
    address = (recipient or "").strip().lower()
    if "@" not in address:
        return False
    after = int(datetime.fromisoformat(since_iso).timestamp())
    domain = address.rsplit("@", 1)[1]
    who = f"from:{address}" if domain in FREE_MAIL else f"from:(@{domain})"
    found = _execute(_gmail().users().messages().list(userId="me", q=f"{who} after:{after} -in:sent", maxResults=1))
    return bool(found.get("messages"))


def connected_account() -> str:
    if token_path().exists() and account_file().exists():
        return account_file().read_text(encoding="utf-8").strip()
    return ""


def _gmail():
    """The current user's Gmail connection (one per user, never shared between accounts)."""
    key = str(config.workspace())
    mine = _services.__dict__.setdefault("by_user", {})
    version, service = mine.get(key, (None, None))
    if service is None or version != _login_version.get(key, 0):
        from googleapiclient.discovery import build
        import httplib2
        from google_auth_httplib2 import AuthorizedHttp
        # A time limit on every request: without one, a request Google never answers keeps a check running forever.
        http = AuthorizedHttp(authorize(interactive=False), http=httplib2.Http(timeout=60))
        service = build("gmail", "v1", http=http, cache_discovery=False)
        mine[key] = (_login_version.get(key, 0), service)
    return service


def _body_text(payload: dict) -> tuple[str, str]:
    """Returns (plain_text, html) for a Gmail message payload."""
    plain, rich = [], []

    def walk(part):
        data = part.get("body", {}).get("data")
        mime = part.get("mimeType", "")
        if data:
            text = base64.urlsafe_b64decode(data + "==").decode("utf-8", "replace")
            (rich if mime == "text/html" else plain).append(text)
        for p in part.get("parts", []) or []:
            walk(p)

    walk(payload)
    return "\n".join(plain), "\n".join(rich)
