"""Community: ratings and posts every signed-in user can read, with public replies and Helpful votes.

Unlike jobs and resumes (one workspace per user), this is shared, so it lives next to the accounts (same database).
Authors are shown as first name and last initial, never by email. The owner can hide posts or replies and mark an
issue or suggestion as planned or fixed; a hidden post is visible only to the owner and its author. Issues are always
private the same way (with their replies and screenshot): they are between the person who reported them and the owner.
"""
import re
from datetime import datetime, timedelta, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, delete, func, select
from sqlalchemy.orm import Mapped, mapped_column

from jobbot.core import accounts
from jobbot.core.accounts import Base, User

KINDS = ("achievement", "experience", "suggestion", "issue")
PRIVATE_KINDS = ("issue",)  # seen only by the author and the owner
STATUSES = ("", "planned", "fixed")
POST_MAX, REPLY_MAX = 2000, 1000
POSTS_PER_DAY, REPLIES_PER_DAY = 10, 50


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Rating(Base):
    __tablename__ = "community_ratings"
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), primary_key=True)
    stars: Mapped[int] = mapped_column(Integer)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Post(Base):
    __tablename__ = "community_posts"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), index=True)
    kind: Mapped[str] = mapped_column(String(20))
    body: Mapped[str] = mapped_column(Text)
    status: Mapped[str] = mapped_column(String(20), default="")
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    edited_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class Reply(Base):
    __tablename__ = "community_replies"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    post_id: Mapped[int] = mapped_column(Integer, ForeignKey("community_posts.id"), index=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"))
    body: Mapped[str] = mapped_column(Text)
    hidden: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Vote(Base):
    __tablename__ = "community_votes"
    post_id: Mapped[int] = mapped_column(Integer, ForeignKey("community_posts.id"), primary_key=True)
    user_id: Mapped[int] = mapped_column(Integer, ForeignKey("users.id"), primary_key=True)


class CommunityError(ValueError):
    pass


_ready = False


def _session():
    global _ready
    if not _ready:
        Base.metadata.create_all(accounts.engine(), tables=[Rating.__table__, Post.__table__, Reply.__table__, Vote.__table__])
        _ready = True
    return accounts.session()


def display_name(user: User | None) -> str:
    """'Riya S.' from 'Riya Sharma'. Only name words are used: anything that looks like an email, a phone number or a
    link (someone may have typed one into the name box) is left out."""
    if user is None:
        return "Former user"
    parts = [w.strip(".,-'") for w in (user.name or "").split()
             if not re.search(r"[@/\\:\d]|^www\.|\.(com|in|org|net|io)$", w, re.I)]
    parts = [w for w in parts if w and any(ch.isalpha() for ch in w)]
    if not parts:
        return "AutoApply user"
    return parts[0].capitalize() + (f" {parts[-1][0].upper()}." if len(parts) > 1 else "")


def _clean(text: str, limit: int, what: str) -> str:
    text = (text or "").strip()
    if len(text) < 3:
        raise CommunityError(f"Write a little more in your {what}.")
    if len(text) > limit:
        raise CommunityError(f"Keep your {what} under {limit} characters.")
    return text


def _iso(dt: datetime | None) -> str | None:
    return accounts._aware(dt).isoformat() if dt else None


def _today_count(s, model, user_id: int) -> int:
    since = _now() - timedelta(days=1)
    return s.scalar(select(func.count()).select_from(model).where(model.user_id == user_id, model.created_at >= since)) or 0


# ---------- ratings ----------

def rate(user: User, stars: int):
    if stars not in range(1, 6):
        raise CommunityError("Choose 1 to 5 stars.")
    with _session() as s:
        row = s.get(Rating, user.id)
        if row:
            row.stars, row.updated_at = stars, _now()
        else:
            s.add(Rating(user_id=user.id, stars=stars))
        s.commit()


def rating_summary(user: User) -> dict:
    with _session() as s:
        rows = s.scalars(select(Rating.stars)).all()
        mine = s.get(Rating, user.id)
    return {"average": round(sum(rows) / len(rows), 1) if rows else None, "count": len(rows),
            "mine": mine.stars if mine else None, "spread": {n: rows.count(n) for n in range(5, 0, -1)}}


# ---------- posts and replies ----------

def add_post(user: User, kind: str, body: str) -> int:
    if kind not in KINDS:
        raise CommunityError("Choose what kind of post this is.")
    body = _clean(body, POST_MAX, "post")
    with _session() as s:
        if not user.is_owner and _today_count(s, Post, user.id) >= POSTS_PER_DAY:
            raise CommunityError(f"You can add up to {POSTS_PER_DAY} post{'' if POSTS_PER_DAY == 1 else 's'} a day. Try again tomorrow.")
        post = Post(user_id=user.id, kind=kind, body=body)
        s.add(post)
        s.commit()
        return post.id


def can_see(user: User, post: Post | None) -> bool:
    """Every post, except hidden ones and issues, which only their author and the owner see."""
    return post is not None and (user.is_owner or post.user_id == user.id
                                 or not (post.hidden or post.kind in PRIVATE_KINDS))


def _own_post(s, user: User, post_id: int, owner_ok: bool = False) -> Post:
    post = s.get(Post, post_id)
    if not can_see(user, post):
        raise LookupError("Post not found")
    if post.user_id != user.id and not (owner_ok and user.is_owner):
        raise PermissionError("Only the author can change this post.")
    return post


def edit_post(user: User, post_id: int, body: str):
    body = _clean(body, POST_MAX, "post")
    with _session() as s:
        post = _own_post(s, user, post_id)
        post.body, post.edited_at = body, _now()
        s.commit()


# ---------- an issue's screenshot (private like the issue) ----------

SHOT_TYPES = {".jpg": "image/jpeg", ".png": "image/png"}
SHOT_MAX = 5 * 1024 * 1024
_SHOT_START = {b"\xff\xd8\xff": ".jpg", b"\x89PNG\r\n\x1a\n": ".png"}


def _shots_dir():
    from jobbot.core import config
    return config.APP_DATA / "community"


def screenshot(post_id: int):
    for ext in SHOT_TYPES:
        path = _shots_dir() / f"{post_id}{ext}"
        if path.is_file():
            return path
    return None


def add_screenshot(user: User, post_id: int, data: bytes):
    """The author attaches one picture (a real JPG or PNG, up to 5 MB) to their own issue."""
    if len(data) > SHOT_MAX:
        raise CommunityError("The screenshot is larger than 5 MB.")
    ext = next((e for start, e in _SHOT_START.items() if data.startswith(start)), None)
    if ext is None:
        raise CommunityError("Attach a JPG or PNG picture.")
    with _session() as s:
        post = _own_post(s, user, post_id)
        if post.kind not in PRIVATE_KINDS:
            raise CommunityError("Screenshots can be added to issues only.")
    old = screenshot(post_id)
    if old is not None:
        old.unlink()
    _shots_dir().mkdir(parents=True, exist_ok=True)
    (_shots_dir() / f"{post_id}{ext}").write_bytes(data)


def screenshot_for(user: User, post_id: int):
    """The screenshot's path, for the author and the owner only."""
    with _session() as s:
        post = s.get(Post, post_id)
        if not can_see(user, post):
            raise LookupError("Not found")
    path = screenshot(post_id)
    if path is None:
        raise LookupError("Not found")
    return path


def delete_post(user: User, post_id: int):
    with _session() as s:
        _own_post(s, user, post_id, owner_ok=True)
        shot = screenshot(post_id)
        if shot is not None:
            shot.unlink()
        s.execute(delete(Vote).where(Vote.post_id == post_id))
        s.execute(delete(Reply).where(Reply.post_id == post_id))
        s.execute(delete(Post).where(Post.id == post_id))
        s.commit()


def add_reply(user: User, post_id: int, body: str) -> int:
    body = _clean(body, REPLY_MAX, "reply")
    with _session() as s:
        post = s.get(Post, post_id)
        if not can_see(user, post) or (post.hidden and not user.is_owner):
            raise LookupError("Post not found")
        if not user.is_owner and _today_count(s, Reply, user.id) >= REPLIES_PER_DAY:
            raise CommunityError(f"You can add up to {REPLIES_PER_DAY} replies a day. Try again tomorrow.")
        reply = Reply(post_id=post_id, user_id=user.id, body=body)
        s.add(reply)
        s.commit()
        return reply.id


def delete_reply(user: User, reply_id: int):
    with _session() as s:
        reply = s.get(Reply, reply_id)
        if reply is None:
            raise LookupError("Reply not found")
        if reply.user_id != user.id and not user.is_owner:
            raise PermissionError("Only the author can delete this reply.")
        s.delete(reply)
        s.commit()


def toggle_vote(user: User, post_id: int) -> bool:
    """Marks a post helpful (or takes it back). True when the user now finds it helpful."""
    with _session() as s:
        post = s.get(Post, post_id)
        if not can_see(user, post) or post.hidden:
            raise LookupError("Post not found")
        if post.user_id == user.id:
            raise CommunityError("You can't mark your own post as helpful.")
        vote = s.get(Vote, (post_id, user.id))
        if vote:
            s.delete(vote)
        else:
            s.add(Vote(post_id=post_id, user_id=user.id))
        s.commit()
        return vote is None


# ---------- the owner's controls ----------

def set_status(post_id: int, status: str):
    if status not in STATUSES:
        raise CommunityError("Unknown status.")
    with _session() as s:
        post = s.get(Post, post_id)
        if post is None:
            raise LookupError("Post not found")
        if post.kind not in ("issue", "suggestion"):
            raise CommunityError("Only issues and suggestions have a status.")
        post.status = status
        s.commit()


def set_hidden(model, item_id: int, hidden: bool):
    with _session() as s:
        item = s.get(model, item_id)
        if item is None:
            raise LookupError("Not found")
        item.hidden = hidden
        s.commit()


# ---------- reading ----------

def feed(user: User, kind: str = "", sort: str = "new") -> list[dict]:
    with _session() as s:
        q = select(Post)
        if kind in KINDS:
            q = q.where(Post.kind == kind)
        if not user.is_owner:  # hidden posts and issues: only their author (and the owner) see them
            q = q.where(((Post.hidden.is_(False)) & (Post.kind.not_in(PRIVATE_KINDS))) | (Post.user_id == user.id))
        posts = s.scalars(q.order_by(Post.created_at.desc()).limit(300)).all()
        ids = [p.id for p in posts]
        votes, voted, replies = {}, set(), {}
        if ids:
            for pid, n in s.execute(select(Vote.post_id, func.count()).where(Vote.post_id.in_(ids)).group_by(Vote.post_id)):
                votes[pid] = n
            voted = set(s.scalars(select(Vote.post_id).where(Vote.post_id.in_(ids), Vote.user_id == user.id)))
            rq = select(Reply).where(Reply.post_id.in_(ids))
            if not user.is_owner:
                rq = rq.where((Reply.hidden.is_(False)) | (Reply.user_id == user.id))
            for r in s.scalars(rq.order_by(Reply.created_at)):
                replies.setdefault(r.post_id, []).append(r)
        people = {u.id: u for u in s.scalars(select(User).where(
            User.id.in_({p.user_id for p in posts} | {r.user_id for rs in replies.values() for r in rs})))}
    with _session() as s:
        stars = dict(s.execute(select(Rating.user_id, Rating.stars)).all())

    def who(uid):
        u = people.get(uid)
        return {"author": display_name(u), "team": bool(u and u.is_owner), "mine": uid == user.id}

    out = [{"id": p.id, "kind": p.kind, "body": p.body, "status": p.status, "hidden": p.hidden,
            "private": p.kind in PRIVATE_KINDS, "screenshot": screenshot(p.id) is not None,
            "created_at": _iso(p.created_at), "edited": p.edited_at is not None, "helpful": votes.get(p.id, 0),
            "voted": p.id in voted, "stars": stars.get(p.user_id), **who(p.user_id),
            "replies": [{"id": r.id, "body": r.body, "hidden": r.hidden, "created_at": _iso(r.created_at), **who(r.user_id)}
                        for r in replies.get(p.id, [])]} for p in posts]
    if sort == "helpful":
        out.sort(key=lambda p: -p["helpful"])  # stable: newest first among equals
    return out
