"""Sign up (email code + password), sign in, password reset, Google sign-in, sign out."""
import os
import secrets
from urllib.parse import urlencode

import requests
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from pydantic import BaseModel

from jobbot.core import accounts
from jobbot.integrations import mailer
from jobbot.api import security

router = APIRouter(prefix="/api/auth", tags=["auth"])

GOOGLE_AUTH = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN = "https://oauth2.googleapis.com/token"


def _public_url() -> str:
    return os.getenv("PUBLIC_URL", "http://127.0.0.1:8000").rstrip("/")


def _google_ready() -> bool:
    return bool(os.getenv("GOOGLE_CLIENT_ID") and os.getenv("GOOGLE_CLIENT_SECRET"))


DISABLED = "This account has been disabled. Contact the site owner if you think this is a mistake."


def _signed_in(user: accounts.User, remember: bool = True) -> JSONResponse:
    if user.disabled:
        raise HTTPException(403, DISABLED)
    accounts.update_user(user.id, last_login_at=accounts._now())
    response = JSONResponse({"ok": True, "user": user.public()})
    security.set_session_cookie(response, user.id, remember)
    return response


def _valid_email(email: str) -> str:
    email = accounts.normalize_email(email)
    if "@" not in email or "." not in email.split("@")[-1] or len(email) > 254:
        raise HTTPException(400, "Enter a valid email address.")
    return email


@router.get("/config")
def auth_config():
    return {"google": _google_ready(), "app_name": mailer.APP_NAME}


@router.get("/status")
def status(request: Request):
    """Whether this browser is signed in, for the public pages (answers normally either way, so no error is logged)."""
    return {"signed_in": security.user_from_scope(request.scope) is not None}


@router.get("/me")
def me(request: Request):
    user = security.user_from_scope(request.scope)
    if user is None:
        raise HTTPException(401, "Please sign in.")
    return user.public()


class SignupStart(BaseModel):
    email: str
    name: str = ""


CODE_EMAILS_PER_HOUR = 10


def _limit_code_emails(request: Request):
    """At most CODE_EMAILS_PER_HOUR code emails per visitor, so nobody can use this site to spam addresses."""
    ip = request.client.host if request.client else "?"
    if security.too_many(f"code:{ip}", CODE_EMAILS_PER_HOUR, 3600):
        raise HTTPException(429, "Too many codes requested from this network. Try again in an hour.")
    security.record(f"code:{ip}")


@router.post("/signup/start")
def signup_start(body: SignupStart, request: Request):
    email = _valid_email(body.email)
    existing = accounts.find_by_email(email)
    if existing and existing.password_hash:
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    _limit_code_emails(request)
    try:
        code = accounts.issue_code(email, "signup")
        mailer.send_code(email, code, "signup")
    except accounts.CodeError as e:
        raise HTTPException(429, str(e))
    except mailer.NotConfigured as e:
        raise HTTPException(503, str(e))
    except Exception as e:
        raise HTTPException(503, f"Could not send the code: {e}")
    return {"ok": True, "sent_to": email}


class SignupVerify(BaseModel):
    email: str
    code: str
    name: str = ""
    password: str


@router.post("/signup/verify")
def signup_verify(body: SignupVerify):
    email = _valid_email(body.email)
    problem = accounts.password_problem(body.password)
    if problem:
        raise HTTPException(400, problem)
    try:
        accounts.check_code(email, "signup", body.code)
    except accounts.CodeError as e:
        raise HTTPException(400, str(e))
    user = accounts.find_by_email(email)
    if user is None:
        user = accounts.create_user(email, body.name, body.password)
    elif not user.password_hash:  # signed up with Google before; add a password
        user = accounts.update_user(user.id, password_hash=accounts.hash_password(body.password),
                                    name=user.name or body.name)
    else:
        raise HTTPException(409, "An account with this email already exists. Sign in instead.")
    return _signed_in(user)


class Login(BaseModel):
    email: str
    password: str
    remember: bool = True  # "Keep me signed in"


@router.post("/login")
def login(body: Login, request: Request):
    email = accounts.normalize_email(body.email)
    ip = request.client.host if request.client else "?"
    # Counted per email from this address (and per address), so someone guessing elsewhere never locks you out
    if security.too_many_failures(f"e:{email}|{ip}", f"i:{ip}"):
        raise HTTPException(429, "Too many attempts. Wait 15 minutes or reset your password.")
    user = accounts.find_by_email(email)
    if user is None or not accounts.check_password(body.password, user.password_hash):
        security.record_failure(f"e:{email}|{ip}", f"i:{ip}")
        if user is not None and not user.password_hash:
            raise HTTPException(400, "This account uses Google sign-in. Use Continue with Google.")
        raise HTTPException(401, "Email or password is not correct.")
    return _signed_in(user, body.remember)


@router.post("/logout")
def logout():
    response = JSONResponse({"ok": True})
    security.clear_session_cookie(response)
    return response


class ResetStart(BaseModel):
    email: str


@router.post("/reset/start")
def reset_start(body: ResetStart, request: Request):
    email = _valid_email(body.email)
    _limit_code_emails(request)
    user = accounts.find_by_email(email)
    if user is not None:  # same answer either way, so nobody can probe which emails have accounts
        try:
            mailer.send_code(email, accounts.issue_code(email, "reset"), "reset")
        except accounts.CodeError:
            pass  # a code was sent moments ago; saying so would reveal that the account exists
        except Exception as e:
            print(f"Reset code not sent to {email}: {e}")
    return {"ok": True}


class ResetVerify(BaseModel):
    email: str
    code: str
    password: str


@router.post("/reset/verify")
def reset_verify(body: ResetVerify):
    email = _valid_email(body.email)
    problem = accounts.password_problem(body.password)
    if problem:
        raise HTTPException(400, problem)
    try:
        accounts.check_code(email, "reset", body.code)
    except accounts.CodeError as e:
        raise HTTPException(400, str(e))
    user = accounts.find_by_email(email)
    if user is None:
        raise HTTPException(400, "That code is not correct.")
    import time
    # New password: every session issued before now (other devices, a stolen cookie) stops working.
    user = accounts.update_user(user.id, password_hash=accounts.hash_password(body.password),
                                sessions_after=int(time.time()))
    return _signed_in(user)


# ---------- Google sign-in (OpenID Connect, authorization code flow) ----------

@router.get("/google/start")
def google_start():
    if not _google_ready():
        raise HTTPException(404, "Google sign-in is not set up on this server.")
    state = secrets.token_urlsafe(24)
    params = {"client_id": os.getenv("GOOGLE_CLIENT_ID"), "redirect_uri": f"{_public_url()}/api/auth/google/callback",
              "response_type": "code", "scope": "openid email profile", "state": state, "prompt": "select_account"}
    response = RedirectResponse(f"{GOOGLE_AUTH}?{urlencode(params)}")
    response.set_cookie("jb_oauth_state", security.make_token(0, "oauth_state", minutes=10, state=state),
                        max_age=600, httponly=True, samesite="lax", secure=security.secure_cookies(), path="/")
    return response


@router.get("/google/callback")
def google_callback(request: Request, code: str = "", state: str = "", error: str = ""):
    if error or not code:
        return RedirectResponse("/login?error=google_cancelled")
    saved = security.read_token(request.cookies.get("jb_oauth_state", ""), "oauth_state")
    if not saved or not secrets.compare_digest(saved.get("state", ""), state):
        return RedirectResponse("/login?error=google_state")
    r = requests.post(GOOGLE_TOKEN, timeout=20, data={
        "code": code, "client_id": os.getenv("GOOGLE_CLIENT_ID"), "client_secret": os.getenv("GOOGLE_CLIENT_SECRET"),
        "redirect_uri": f"{_public_url()}/api/auth/google/callback", "grant_type": "authorization_code"})
    if r.status_code != 200:
        return RedirectResponse("/login?error=google_token")
    from google.auth.transport import requests as google_requests
    from google.oauth2 import id_token
    try:
        info = id_token.verify_oauth2_token(r.json()["id_token"], google_requests.Request(), os.getenv("GOOGLE_CLIENT_ID"))
    except Exception:
        return RedirectResponse("/login?error=google_verify")
    if not info.get("email_verified"):
        return RedirectResponse("/login?error=google_unverified")
    email, sub, name = accounts.normalize_email(info["email"]), info["sub"], info.get("name", "")
    with accounts.session() as s:
        user = s.query(accounts.User).filter((accounts.User.google_sub == sub) | (accounts.User.email == email)).first()
    if user is None:
        user = accounts.create_user(email, name, google_sub=sub)
    elif not user.google_sub:
        user = accounts.update_user(user.id, google_sub=sub)
    if user.disabled:
        return RedirectResponse("/login?error=disabled")
    accounts.update_user(user.id, last_login_at=accounts._now())
    response = RedirectResponse("/app")
    response.delete_cookie("jb_oauth_state", path="/")
    security.set_session_cookie(response, user.id)
    return response


class DeleteAccount(BaseModel):
    email: str


@router.post("/delete-account")
def delete_account(body: DeleteAccount, request: Request):
    """Settings > Danger zone: deletes your own account and everything in it (resumes, jobs, keys, history).
    You type your email to confirm. The owner's account is never deleted this way."""
    if not request.headers.get(security.CSRF_HEADER.decode()):  # only our own page can ask (never a form on another site)
        raise HTTPException(403, "Open Settings in AutoApply to delete your account.")
    user = security.user_from_scope(request.scope)
    if user is None:
        raise HTTPException(401, "Please sign in.")
    if body.email.strip().lower() != user.email.lower():
        raise HTTPException(400, "Type your email address exactly as shown to confirm.")
    if user.is_owner:
        raise HTTPException(400, "This is the owner's account; it cannot be deleted from Settings.")
    from jobbot.api import state
    from jobbot.core import limits, runtime
    if state.state_for(user.id)["running"]:
        runtime.stop_for(user.id).set()
        raise HTTPException(409, "Your bot was running and is stopping now. Try again in a few seconds.")
    accounts.delete_user(user.id)
    limits.set_user(user.id, dict.fromkeys(limits.KINDS))  # an id used again later starts on the default
    response = JSONResponse({"ok": True})
    security.clear_session_cookie(response)
    return response
