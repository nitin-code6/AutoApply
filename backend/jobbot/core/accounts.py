"""User accounts and one-time email codes.

Stored with SQLAlchemy: a local SQLite file by default (data/accounts.db), or Postgres when DATABASE_URL is
set (e.g. on Render). Each account has its own workspace folder for resumes, settings, jobs and logins.
"""
import hashlib
import hmac
import os
import secrets
import shutil
import threading
from contextvars import ContextVar
from datetime import datetime, timedelta, timezone
from pathlib import Path

import bcrypt
from sqlalchemy import Boolean, DateTime, Integer, String, create_engine, delete, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

from jobbot.core import config

CODE_TTL = timedelta(minutes=10)
CODE_MAX_ATTEMPTS = 5
CODE_RESEND_AFTER = timedelta(seconds=60)
CODES_PER_HOUR = 5


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _aware(dt: datetime | None) -> datetime | None:
    """SQLite returns naive datetimes; treat them as UTC."""
    return dt.replace(tzinfo=timezone.utc) if dt is not None and dt.tzinfo is None else dt


class Base(DeclarativeBase):
    pass


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), unique=True, index=True)
    name: Mapped[str] = mapped_column(String(120), default="")
    password_hash: Mapped[str | None] = mapped_column(String(100), nullable=True)
    google_sub: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True)
    is_owner: Mapped[bool] = mapped_column(Boolean, default=False)
    disabled: Mapped[bool] = mapped_column(Boolean, default=False)  # set by the owner on the Admin page
    sessions_after: Mapped[int] = mapped_column(Integer, default=0)  # sessions issued before this (unix time) are void
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    last_login_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def workspace(self) -> Path:
        """storage/users/owner for the owner, storage/users/<id> for everyone else."""
        return config.OWNER_WORKSPACE if self.is_owner else config.USERS_DIR / str(self.id)

    def public(self) -> dict:
        return {"id": self.id, "email": self.email, "name": self.name, "is_owner": self.is_owner,
                "has_password": bool(self.password_hash), "google": bool(self.google_sub),
                "disabled": bool(self.disabled)}


class EmailCode(Base):
    __tablename__ = "email_codes"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email: Mapped[str] = mapped_column(String(254), index=True)
    purpose: Mapped[str] = mapped_column(String(20))  # signup | reset
    code_hash: Mapped[str] = mapped_column(String(64))
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    used: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "")
    if url.startswith("postgres://"):  # Render's style -> SQLAlchemy with psycopg 3
        url = "postgresql+psycopg://" + url[len("postgres://"):]
    elif url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    if url:
        return url
    config.APP_DATA.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{config.APP_DATA / 'accounts.db'}"


_engine = None
_engine_lock = threading.Lock()


def engine():
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                url = _database_url()
                eng = create_engine(url, pool_pre_ping=True,
                                    connect_args={"check_same_thread": False} if url.startswith("sqlite") else {})
                Base.metadata.create_all(eng)
                _migrate(eng)
                _engine = eng  # only shared once its tables exist
    return _engine


def _migrate(eng):
    """Adds columns introduced after the first version, so existing databases keep working."""
    have = {c["name"] for c in inspect(eng).get_columns("users")}
    for col, kind in (("disabled", "BOOLEAN DEFAULT FALSE"), ("sessions_after", "INTEGER DEFAULT 0")):
        if col not in have:
            with eng.begin() as conn:
                conn.execute(text(f"ALTER TABLE users ADD COLUMN {col} {kind}"))


def session() -> Session:
    return Session(engine(), expire_on_commit=False)


# ---------- current user (set per request by the auth middleware) ----------

current_user: ContextVar[User | None] = ContextVar("current_user", default=None)


def owner_email() -> str:
    """The person who runs this installation; their account uses the original data folders."""
    with config.using_workspace(config.ROOT):
        return (os.getenv("OWNER_EMAIL") or config.secret("APPLY_EMAIL")).strip().lower()


# ---------- users ----------

def normalize_email(email: str) -> str:
    return (email or "").strip().lower()


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt(rounds=12)).decode()


def check_password(password: str, hashed: str | None) -> bool:
    if not hashed:
        return False
    try:
        return bcrypt.checkpw(password.encode(), hashed.encode())
    except ValueError:
        return False


def password_problem(password: str) -> str | None:
    if len(password) < 8:
        return "Use at least 8 characters."
    if len(password.encode()) > 72:  # bcrypt refuses longer passwords (72 bytes; accented letters use 2 or more)
        return "Use at most 72 characters."
    if password.isdigit() or password.isalpha():
        return "Use a mix of letters and numbers."
    return None


def get_user(user_id: int) -> User | None:
    with session() as s:
        return s.get(User, user_id)


def find_by_email(email: str) -> User | None:
    with session() as s:
        return s.scalar(select(User).where(User.email == normalize_email(email)))


def create_user(email: str, name: str = "", password: str | None = None, google_sub: str | None = None) -> User:
    email = normalize_email(email)
    with session() as s:
        user = User(email=email, name=name.strip()[:120], google_sub=google_sub,
                    password_hash=hash_password(password) if password else None,
                    is_owner=bool(email) and email == owner_email())
        s.add(user)
        s.commit()
        s.refresh(user)
    ws = user.workspace()
    config.create_workspace(ws)  # starting settings; never overwrites existing files (the owner's on your PC)
    if not user.is_owner:
        with config.using_workspace(ws):
            config.set_env({"APPLY_EMAIL": email})
    return user


def update_user(user_id: int, **fields) -> User:
    with session() as s:
        user = s.get(User, user_id)
        for k, v in fields.items():
            setattr(user, k, v)
        s.commit()
        s.refresh(user)
        return user


def all_users() -> list[User]:
    with session() as s:
        return list(s.scalars(select(User).order_by(User.id)))


def delete_user(user_id: int):
    """Removes an account, its sign-up codes and its whole workspace. The owner's account cannot be deleted."""
    with session() as s:
        user = s.get(User, user_id)
        if user is None:
            return
        if user.is_owner:
            raise ValueError("The owner's account cannot be deleted.")
        ws = user.workspace()
        s.execute(delete(EmailCode).where(EmailCode.email == user.email))
        s.delete(user)
        s.commit()
    if ws.is_dir() and ws.parent == config.USERS_DIR and ws != config.OWNER_WORKSPACE:
        shutil.rmtree(ws, ignore_errors=True)
    if ws.parent == config.USERS_DIR and ws != config.OWNER_WORKSPACE:
        from jobbot.core import safekeep
        safekeep.forget(ws.name)  # its daily database copies go too: nothing of the account is kept


# ---------- one-time email codes ----------

def _hash_code(email: str, code: str) -> str:
    return hmac.new(_code_secret(), f"{email}:{code}".encode(), hashlib.sha256).hexdigest()


def _code_secret() -> bytes:
    key = config.APP_DATA / "code.key"
    if not key.exists():
        config.APP_DATA.mkdir(parents=True, exist_ok=True)
        key.write_bytes(secrets.token_bytes(32))
    return key.read_bytes()


class CodeError(Exception):
    pass


def issue_code(email: str, purpose: str) -> str:
    """Creates a 6-digit code (rate limited). Returns the plain code to send by email."""
    email = normalize_email(email)
    now = _now()
    with session() as s:
        recent = list(s.scalars(select(EmailCode).where(EmailCode.email == email,
                                                          EmailCode.created_at > now - timedelta(hours=1))))
        same = [r for r in recent if r.purpose == purpose]
        if same and now - _aware(max(r.created_at for r in same)) < CODE_RESEND_AFTER:
            raise CodeError("A code was just sent. Wait a minute before asking for another.")
        if len(recent) >= CODES_PER_HOUR:
            raise CodeError("Too many codes requested. Try again in an hour.")
        for old in same:
            old.used = True  # only the newest code of this kind works
        code = f"{secrets.randbelow(1_000_000):06d}"
        s.add(EmailCode(email=email, purpose=purpose, code_hash=_hash_code(email, code), expires_at=now + CODE_TTL))
        s.commit()
    return code


def check_code(email: str, purpose: str, code: str) -> bool:
    """True once for the right, unexpired code; counts wrong attempts."""
    email = normalize_email(email)
    code = (code or "").strip()
    with session() as s:
        row = s.scalar(select(EmailCode).where(EmailCode.email == email, EmailCode.purpose == purpose,
                                               EmailCode.used.is_(False)).order_by(EmailCode.id.desc()))
        if row is None or _aware(row.expires_at) < _now():
            raise CodeError("This code has expired. Ask for a new one.")
        if row.attempts >= CODE_MAX_ATTEMPTS:
            raise CodeError("Too many wrong attempts. Ask for a new code.")
        if not hmac.compare_digest(row.code_hash, _hash_code(email, code)):
            row.attempts += 1
            s.commit()
            raise CodeError("That code is not correct.")
        row.used = True
        s.commit()
        return True
