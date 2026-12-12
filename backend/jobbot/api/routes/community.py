"""Community page: ratings, posts (achievements, experiences, suggestions, issues), public replies and Helpful votes.
Shared by every signed-in user; the owner moderates."""
from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from jobbot.core import accounts, community, config
from jobbot.integrations import notify

router = APIRouter(prefix="/api/community", tags=["community"])


class Stars(BaseModel):
    stars: int


class NewPost(BaseModel):
    kind: str
    body: str


class Text(BaseModel):
    body: str


class Status(BaseModel):
    status: str


class Hidden(BaseModel):
    hidden: bool


def _me() -> accounts.User:
    return accounts.current_user.get()


def _owner() -> accounts.User:
    user = _me()
    if not user.is_owner:
        raise HTTPException(403, "Only the site owner can do this.")
    return user


def _run(fn, *args):
    try:
        return fn(*args)
    except community.CommunityError as e:
        raise HTTPException(400, str(e))
    except LookupError as e:
        raise HTTPException(404, str(e))
    except PermissionError as e:
        raise HTTPException(403, str(e))


@router.get("")
def overview(kind: str = "", sort: str = "new"):
    user = _me()
    return {"rating": community.rating_summary(user), "posts": community.feed(user, kind, sort),
            "is_owner": user.is_owner, "limits": {"post": community.POST_MAX, "reply": community.REPLY_MAX}}


@router.put("/rating")
def rate(body: Stars):
    _run(community.rate, _me(), body.stars)
    return {"rating": community.rating_summary(_me())}


@router.post("/posts")
def add_post(body: NewPost):
    user = _me()
    post_id = _run(community.add_post, user, body.kind, body.body)
    if body.kind == "issue" and not user.is_owner:  # the owner hears about problems straight away
        with config.using_workspace(config.OWNER_WORKSPACE):
            notify.alert(f"New issue on the Community page from {community.display_name(user)}:\n\n{body.body.strip()[:600]}")
    return {"id": post_id}


@router.patch("/posts/{post_id}")
def edit_post(post_id: int, body: Text):
    _run(community.edit_post, _me(), post_id, body.body)
    return {"ok": True}


@router.delete("/posts/{post_id}")
def delete_post(post_id: int):
    _run(community.delete_post, _me(), post_id)
    return {"ok": True}


@router.post("/posts/{post_id}/replies")
def add_reply(post_id: int, body: Text):
    return {"id": _run(community.add_reply, _me(), post_id, body.body)}


@router.delete("/replies/{reply_id}")
def delete_reply(reply_id: int):
    _run(community.delete_reply, _me(), reply_id)
    return {"ok": True}


@router.post("/posts/{post_id}/helpful")
def helpful(post_id: int):
    return {"voted": _run(community.toggle_vote, _me(), post_id)}


@router.put("/posts/{post_id}/status")
def set_status(post_id: int, body: Status):
    _owner()
    _run(community.set_status, post_id, body.status)
    return {"ok": True}


@router.post("/posts/{post_id}/screenshot")
async def add_screenshot(post_id: int, file: UploadFile = File(...)):
    """One picture for your own issue; only you and the owner can see it."""
    data = await file.read(community.SHOT_MAX + 1)
    _run(community.add_screenshot, _me(), post_id, data)
    return {"ok": True}


@router.get("/posts/{post_id}/screenshot")
def get_screenshot(post_id: int):
    path = _run(community.screenshot_for, _me(), post_id)
    return FileResponse(path, media_type=community.SHOT_TYPES[path.suffix], headers={"Cache-Control": "private, no-cache"})


@router.put("/posts/{post_id}/hidden")
def hide_post(post_id: int, body: Hidden):
    _owner()
    _run(community.set_hidden, community.Post, post_id, body.hidden)
    return {"ok": True}


@router.put("/replies/{reply_id}/hidden")
def hide_reply(reply_id: int, body: Hidden):
    _owner()
    _run(community.set_hidden, community.Reply, reply_id, body.hidden)
    return {"ok": True}
