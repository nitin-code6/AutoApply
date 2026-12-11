"""Sessions (JWT in an HttpOnly cookie), sign-in rate limiting, and the auth middleware.

The middleware runs before every /api request: it reads the session cookie, loads the user, and switches
the request to that user's workspace, so every route only ever sees the signed-in user's data.
"""
import json
import os
import secrets
import time
from collections import defaultdict, deque
from http.cookies import SimpleCookie

import jwt

from jobbot.core import accounts, config

COOKIE = "jb_session"
# "Keep me signed in": 30 days, extended on each visit once it is a few days old.
# Otherwise the cookie lasts until the browser closes, and the session for one day at most.
REMEMBER_DAYS = 30
BROWSER_SESSION_HOURS = 24
RENEW_AFTER_DAYS = 3
SESSION_DAYS = REMEMBER_DAYS
PUBLIC_API = ("/api/auth/",)
EXTENSION_API = "/api/ext/"  # the Chrome extension signs in with its own key (Authorization: Bearer ...)
EXTENSION_DAYS = 365
CSRF_HEADER = b"x-jobbot"  # our own pages send it; other sites cannot add custom headers to a form post


def _jwt_secret() -> str:
    env = os.getenv("JWT_SECRET")
    if env:
        return env
    key = config.APP_DATA / "jwt.key"
    if not key.exists():
        config.APP_DATA.mkdir(parents=True, exist_ok=True)
        key.write_text(secrets.token_urlsafe(48), encoding="utf-8")
    return key.read_text(encoding="utf-8").strip()


def make_token(user_id: int, purpose: str = "session", minutes: int = SESSION_DAYS * 24 * 60, **extra) -> str:
    now = int(time.time())
    return jwt.encode({"sub": str(user_id), "typ": purpose, "iat": now, "exp": now + minutes * 60, **extra},
                      _jwt_secret(), algorithm="HS256")


def read_token(token: str, purpose: str = "session") -> dict | None:
    try:
        data = jwt.decode(token, _jwt_secret(), algorithms=["HS256"])
    except jwt.PyJWTError:
        return None
    return data if data.get("typ") == purpose else None


def secure_cookies() -> bool:
    return os.getenv("PUBLIC_URL", "").startswith("https://")


def session_token(user_id: int, remember: bool) -> str:
    if remember:
        return make_token(user_id, minutes=REMEMBER_DAYS * 24 * 60, rem=1)
    return make_token(user_id, minutes=BROWSER_SESSION_HOURS * 60)


def session_cookie_header(user_id: int, remember: bool) -> str:
    """The Set-Cookie value, also used by the middleware to extend a remembered session."""
    parts = [f"{COOKIE}={session_token(user_id, remember)}", "Path=/", "HttpOnly", "SameSite=lax"]
    if remember:
        parts.append(f"Max-Age={REMEMBER_DAYS * 86400}")
    if secure_cookies():
        parts.append("Secure")
    return "; ".join(parts)


def set_session_cookie(response, user_id: int, remember: bool = True):
    response.headers.append("set-cookie", session_cookie_header(user_id, remember))


def clear_session_cookie(response):
    response.delete_cookie(COOKIE, path="/")


# ---------- sign-in rate limiting (per email and per IP) ----------

_failures: dict[str, deque] = defaultdict(deque)
WINDOW, MAX_FAILURES = 15 * 60, 8


def too_many_failures(*keys: str) -> bool:
    now = time.time()
    for key in keys:
        q = _failures[key]
        while q and now - q[0] > WINDOW:
            q.popleft()
        if len(q) >= MAX_FAILURES:
            return True
    return False


def too_many(key: str, limit: int, window: int) -> bool:
    now = time.time()
    q = _failures[key]
    while q and now - q[0] > window:
        q.popleft()
    return len(q) >= limit


def record(key: str):
    _failures[key].append(time.time())


def record_failure(*keys: str):
    for key in keys:
        _failures[key].append(time.time())


# ---------- middleware ----------

def _cookie(scope, name: str) -> str | None:
    for k, v in scope.get("headers", []):
        if k == b"cookie":
            jar = SimpleCookie()
            jar.load(v.decode("latin-1"))
            if name in jar:
                return jar[name].value
    return None


def session_from_scope(scope):
    """(user, token data) for the request's session cookie, or (None, None)."""
    token = _cookie(scope, COOKIE)
    data = read_token(token) if token else None
    user = accounts.get_user(int(data["sub"])) if data else None
    if user is None or user.disabled:  # a disabled account is signed out everywhere
        return None, None
    if data.get("iat", 0) < (user.sessions_after or 0):  # signed out by a password reset
        return None, None
    return user, data


def user_from_scope(scope):
    return session_from_scope(scope)[0]


def extension_token(user) -> str:
    """A key for the user's Chrome extension. Making a new one (or removing it) cancels the old one."""
    key = secrets.token_urlsafe(12)
    config.set_env({"EXTENSION_KEY": key, "EXTENSION_SEEN": ""})  # "Connected" once the extension uses it
    return make_token(user.id, purpose="extension", minutes=EXTENSION_DAYS * 24 * 60, kid=key)


def extension_from_scope(scope):
    """The user for an /api/ext/ request carrying the extension's key, or None."""
    auth = next((v.decode("latin-1") for k, v in scope.get("headers", []) if k == b"authorization"), "")
    if not auth.lower().startswith("bearer "):
        return None
    data = read_token(auth[7:].strip(), purpose="extension")
    user = accounts.get_user(int(data["sub"])) if data else None
    if user is None or user.disabled or data.get("iat", 0) < (user.sessions_after or 0):
        return None
    token = config.set_workspace(user.workspace())
    try:
        current = config.secret("EXTENSION_KEY")
    finally:
        config._workspace.reset(token)
    return user if current and secrets.compare_digest(current, str(data.get("kid", ""))) else None


def needs_renewal(data: dict) -> bool:
    """A remembered session that is a few days old gets a fresh 30 days, so active users stay signed in."""
    return bool(data.get("rem")) and time.time() - data.get("iat", 0) > RENEW_AFTER_DAYS * 86400


async def _json(send, status: int, body: dict):
    raw = json.dumps(body).encode()
    await send({"type": "http.response.start", "status": status,
                "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(raw)).encode())]})
    await send({"type": "http.response.body", "body": raw})


async def _redirect(send, location: str):
    await send({"type": "http.response.start", "status": 302, "headers": [(b"location", location.encode())]})
    await send({"type": "http.response.body", "body": b""})


class AuthMiddleware:
    """Signed-in users only for /api/* (except /api/auth/*) and the app page; sets the user's workspace."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        path = scope["path"]
        origin = next((v for k, v in scope.get("headers", []) if k == b"origin"), b"")
        if path.startswith(EXTENSION_API) and origin.startswith(b"chrome-extension://"):
            # The Chrome extension calls from its own origin. Its key (not a cookie) signs every request in.
            cors = [(b"access-control-allow-origin", origin), (b"vary", b"Origin")]
            if scope["method"] == "OPTIONS":
                await send({"type": "http.response.start", "status": 204, "headers": cors + [
                    (b"access-control-allow-methods", b"GET, POST"),
                    (b"access-control-allow-headers", b"authorization, content-type"),
                    (b"access-control-max-age", b"600")]})
                return await send({"type": "http.response.body", "body": b""})
            outer_send = send

            async def send(message):
                if message["type"] == "http.response.start":
                    message = {**message, "headers": [*message.get("headers", []), *cors]}
                await outer_send(message)
        protected_api = path.startswith("/api/") and not path.startswith(PUBLIC_API) and path != "/api/docs"
        app_page = path in ("/app", "/app.html")
        if not (protected_api or app_page):
            return await self.app(scope, receive, send)

        from_extension = path.startswith(EXTENSION_API) and path != EXTENSION_API + "connect"
        if from_extension:  # the extension's key only; it never uses the site's sign-in cookie
            user, data = extension_from_scope(scope), {}
        else:
            user, data = session_from_scope(scope)
        if user is None:
            if app_page:
                return await _redirect(send, "/login")
            return await _json(send, 401, {"detail": "Please sign in."})
        if protected_api and not from_extension and scope["method"] not in ("GET", "HEAD", "OPTIONS"):
            if not any(k == CSRF_HEADER for k, _ in scope.get("headers", [])):
                return await _json(send, 403, {"detail": "Request blocked (missing app header)."})

        ws = user.workspace()
        if not (ws / "config" / "settings.json").exists():  # e.g. an account created before its files existed
            config.create_workspace(ws)
        ws_token = config.set_workspace(ws)
        user_token = accounts.current_user.set(user)
        if data and needs_renewal(data):
            renewed = session_cookie_header(user.id, remember=True).encode("latin-1")
            inner_send = send

            async def send(message):
                if message["type"] == "http.response.start":
                    message = {**message, "headers": [*message.get("headers", []), (b"set-cookie", renewed)]}
                await inner_send(message)
        try:
            await self.app(scope, receive, send)
        finally:
            accounts.current_user.reset(user_token)
            config._workspace.reset(ws_token)
