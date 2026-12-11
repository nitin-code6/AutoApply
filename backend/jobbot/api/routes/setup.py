"""Setup: API keys, application email, Gmail connection, Telegram, the Chrome extension download."""
import json

import os
import secrets

import requests
from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import RedirectResponse
from pydantic import BaseModel

from jobbot.ai import llm
from jobbot.core import accounts, config
from jobbot.integrations import gmail
from jobbot.api import security
from jobbot.api.state import app_state, background

router = APIRouter(prefix="/api", tags=["setup"])

ENV_KEYS = {"APPLY_EMAIL", "LLM_PROVIDER", "GEMINI_API_KEY", "GROQ_API_KEY", "TELEGRAM_BOT_TOKEN",
            "TELEGRAM_CHAT_ID", "OLLAMA_MODEL", "HUNTER_API_KEY"}
SECRET_KEYS = {"GEMINI_API_KEY", "GROQ_API_KEY", "TELEGRAM_BOT_TOKEN", "HUNTER_API_KEY"}


@router.get("/extension.zip")
def extension_zip():
    """The Chrome extension, zipped, to load in Chrome (Developer mode -> Load unpacked)."""
    import io
    import zipfile
    from fastapi.responses import Response
    folder = config.PROJECT / "extension"
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for f in sorted(folder.rglob("*")):
            if f.is_file():
                # Files at the top: Windows' "Extract All" already makes a job-bot-extension folder for them.
                z.write(f, f.relative_to(folder).as_posix())
    return Response(buf.getvalue(), media_type="application/zip",
                    headers={"Content-Disposition": 'attachment; filename="job-bot-extension.zip"'})


@router.get("/env")
def get_env():
    env = config.read_env()
    # Secret keys never leave the server: the page only learns whether each one is saved.
    out = {k: env.get(k, "") for k in ENV_KEYS - SECRET_KEYS}
    out["keys_saved"] = {k: bool(env.get(k)) for k in SECRET_KEYS}
    out["LLM_PROVIDER"] = out["LLM_PROVIDER"] or "gemini"
    out["gmail_web"] = gmail.web_ready()  # connect in the user's own browser
    out["gmail_credentials"] = gmail.CREDENTIALS.exists() or out["gmail_web"]
    out["gmail_account"] = gmail.connected_account()
    out["gmail_can_send"] = gmail.can_send()
    out["gmail_can_read"] = gmail.can_read()
    from jobbot.core import linkedin_notice
    out["linkedin_signin_needed"] = linkedin_notice.reason()  # set when the extension found Chrome signed out
    from jobbot.api.routes.extension import connected
    out["extension_connected"] = connected()  # a code exists: Easy Apply is left to the extension
    out["extension_seen"] = connected() and bool(config.secret("EXTENSION_SEEN"))  # and the extension has used it  # set when an Easy Apply run found LinkedIn signed out
    user = accounts.current_user.get()
    out["is_owner"] = bool(user and user.is_owner)
    return out


class EnvUpdate(BaseModel):
    values: dict[str, str]


@router.put("/env")
def put_env(body: EnvUpdate):
    updates = {}
    for k, v in body.values.items():
        if k not in ENV_KEYS:
            raise HTTPException(400, f"unknown setting {k}")
        v = v.strip()
        if k in SECRET_KEYS and not v:
            continue  # empty field: keep the saved key
        updates[k] = v
    if updates:
        config.set_env(updates)
        if updates.get("GEMINI_API_KEY"):
            llm.set_key_bad(False)  # a new key: give it a chance
    return get_env()


@router.delete("/env/{key}")
def delete_key(key: str):
    """Deletes one saved key (Gemini, Groq, Hunter or Telegram) from your account."""
    if key not in SECRET_KEYS:
        raise HTTPException(400, f"{key} is not a key that can be deleted")
    config.delete_secret(key)
    if key == "GEMINI_API_KEY":
        llm.set_key_bad(False)
    if key == "TELEGRAM_BOT_TOKEN":
        config.set_env({"TELEGRAM_CHAT_ID": ""})  # the chat belonged to that bot
    return get_env()


@router.post("/llm/test")
def llm_test(provider: str = ""):
    """Sends one tiny request with the saved key (provider: gemini or groq; empty = the one in use)."""
    prov = provider or llm.provider()
    if prov not in ("gemini", "groq", "ollama"):
        raise HTTPException(400, "Unknown AI provider.")
    key = {"gemini": "GEMINI_API_KEY", "groq": "GROQ_API_KEY"}.get(prov)
    if key and not config.secret(key):
        raise HTTPException(400, "No key saved yet. Paste it and click Save first.")
    try:
        reply = llm.ask_json("Reply with JSON only.", 'Return {"ok": true}', purpose="scoring", prov=prov)
        return {"ok": True, "reply": reply, "provider": prov, "model": llm.model_for("scoring", prov)}
    except Exception as e:
        raise HTTPException(400, f"The key did not work: {str(e)[:300]}")


@router.get("/hunter/account")
def hunter_account():
    """Hunter plan and this month's usage (does not use any credits)."""
    from jobbot.integrations import hunter
    try:
        return hunter.account()
    except hunter.HunterError as e:
        raise HTTPException(400, str(e))


@router.post("/gmail/credentials")
async def gmail_credentials(file: UploadFile = File(...)):
    """The installation's Google client (one file for every account): only the owner may change it."""
    user = accounts.current_user.get()
    if not (user and user.is_owner):
        raise HTTPException(403, "Only the site owner can change the Google credentials.")
    data = await file.read(200_000)
    try:
        parsed = json.loads(data)
        assert "installed" in parsed or "web" in parsed
    except Exception:
        raise HTTPException(400, "This is not an OAuth client JSON file from Google Cloud.")
    gmail.CREDENTIALS.write_bytes(data)
    gmail.token_path().unlink(missing_ok=True)
    return get_env()


def _gmail_redirect() -> str:
    return f"{os.getenv('PUBLIC_URL', 'http://127.0.0.1:8000').rstrip('/')}/api/gmail/web/callback"


@router.get("/gmail/web/start")
def gmail_web_start(read: bool = False):
    """Connect Gmail in your own browser (web version). Read access only for reply detection."""
    if not gmail.web_ready():
        raise HTTPException(400, "Gmail sign-in is not set up on this server (GOOGLE_CLIENT_ID / GOOGLE_CLIENT_SECRET).")
    read = read or bool(config.load_settings().get("reply_detection"))
    state = secrets.token_urlsafe(24)
    response = RedirectResponse(gmail.web_auth_url(_gmail_redirect(), read, state))
    response.set_cookie("jb_gmail_state", security.make_token(0, "gmail_state", minutes=10, state=state, read=read),
                        max_age=600, httponly=True, samesite="lax", secure=security.secure_cookies(), path="/")
    return response


@router.get("/gmail/web/callback")
def gmail_web_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    saved = security.read_token(request.cookies.get("jb_gmail_state", ""), "gmail_state")
    back = "/app#tracker" if saved and saved.get("read") else "/app#setup"  # read access is asked from the Tracker
    if error or not code or not saved or saved.get("state") != state:
        return RedirectResponse(back)
    try:
        address = gmail.web_finish(_gmail_redirect(), bool(saved.get("read")), code)
        if not config.secret("APPLY_EMAIL"):
            config.set_env({"APPLY_EMAIL": address})
    except Exception as e:
        app_state["task_error"] = f"Gmail: {e}"
    response = RedirectResponse(back)
    response.delete_cookie("jb_gmail_state", path="/")
    return response


class GmailConnect(BaseModel):
    read: bool = False  # also allow reading recruiter replies (reply detection)


@router.post("/gmail/connect")
def gmail_connect(body: GmailConnect | None = None):
    # Keep read access when reply detection is on, so reconnecting never switches it off silently.
    read = bool(body and body.read) or bool(config.load_settings().get("reply_detection"))
    if config.SERVER_MODE:
        raise HTTPException(400, "On the web version, connect Gmail with the button (it opens Google in this browser).")
    if not gmail.CREDENTIALS.exists():
        raise HTTPException(400, "Upload credentials.json first.")
    # A saved login is reused; the Google window only opens when there is none (uploading a new
    # credentials.json clears it) or when it lacks a permission that is needed now.
    if not gmail.can_send() or (read and not gmail.can_read()):
        gmail.token_path().unlink(missing_ok=True)

    def connect():
        address = gmail.connect_account(read=read)
        print(f"Gmail connected: {address}")
        if not config.secret("APPLY_EMAIL"):
            config.set_env({"APPLY_EMAIL": address})
    background("Connecting Gmail — finish the Google login in the tab that opened", connect)
    return {"ok": True}


@router.post("/telegram/test")
def telegram_test():
    from jobbot.integrations import notify
    if not (config.secret("TELEGRAM_BOT_TOKEN") and config.secret("TELEGRAM_CHAT_ID")):
        raise HTTPException(400, "Save the bot token and connect first.")
    notify.alert("Test message from AutoApply: alerts are working.")
    return {"ok": True}


@router.post("/telegram/find-chat")
def telegram_find_chat():
    token = config.secret("TELEGRAM_BOT_TOKEN")
    if not token:
        raise HTTPException(400, "Save the bot token first.")
    r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20).json()
    if not r.get("ok"):
        raise HTTPException(400, f"Telegram: {r.get('description')}")
    chats = [u["message"]["chat"]["id"] for u in r["result"] if u.get("message")]
    if not chats:
        raise HTTPException(400, "No messages yet. Open your bot in Telegram, press Start, send 'hi', then retry.")
    config.set_env({"TELEGRAM_CHAT_ID": str(chats[-1])})
    requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
                  data={"chat_id": chats[-1], "text": "AutoApply connected."}, timeout=20)
    return get_env()
