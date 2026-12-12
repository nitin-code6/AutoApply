"""Profile (facts used on forms) and settings (limits, schedule, browser mode)."""
import re

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import FileResponse

from jobbot.core import accounts, config, db

router = APIRouter(prefix="/api", tags=["preferences"])



@router.get("/profile")
def get_profile():
    return config.load_profile()


@router.get("/profile/meta")
def profile_meta():
    """Which fields are required and which of them are still empty."""
    return {"required": [p for p, _ in config.PROFILE_REQUIRED] + ["photo"], "missing": config.profile_missing()}


MAX_PHOTO_BYTES = 5 * 1024 * 1024
_PHOTO_START = {b"\xff\xd8\xff": ".jpg", b"\x89PNG\r\n\x1a\n": ".png"}


@router.get("/profile/photo")
def get_photo():
    path = config.profile_photo()
    if path is None:
        raise HTTPException(404, "No profile photo yet.")
    return FileResponse(path, media_type=config.PHOTO_TYPES[path.suffix], headers={"Cache-Control": "no-cache"})


@router.post("/profile/photo")
async def upload_photo(file: UploadFile = File(...)):
    """A clear headshot for forms that ask for a photo: a real JPG or PNG (checked by its content), up to 5 MB."""
    data = await file.read(MAX_PHOTO_BYTES + 1)
    if len(data) > MAX_PHOTO_BYTES:
        raise HTTPException(400, "The photo is larger than 5 MB. Choose a smaller one.")
    ext = next((e for start, e in _PHOTO_START.items() if data.startswith(start)), None)
    if ext is None:
        raise HTTPException(400, "Choose a JPG or PNG photo.")
    old = config.profile_photo()
    if old is not None:
        old.unlink()
    (config.workspace() / f"photo{ext}").write_bytes(data)
    conn = db.connect()
    try:
        retried = db.retry_photo_jobs(conn)  # jobs that stopped on a photo question go back in the queue
    finally:
        conn.close()
    return {"ok": True, "missing": config.profile_missing(), "retried": retried}


@router.delete("/profile/photo")
def delete_photo():
    path = config.profile_photo()
    if path is not None:
        path.unlink()
    return {"ok": True, "missing": config.profile_missing()}


@router.put("/profile")
def put_profile(body: dict):
    config.tidy_profile(body)
    config.save_json("profile.json", body)
    return {"ok": True, "missing": config.profile_missing(body)}


@router.get("/settings")
def get_settings():
    return config.load_settings()


def _validate(s: dict):
    for key in ("daily_application_cap", "min_match_score", "agent_max_steps"):
        if not isinstance(s.get(key), int) or s[key] < 0:
            raise HTTPException(400, f"{key} must be a whole number")
    if not 1 <= s["daily_application_cap"] <= 100:
        raise HTTPException(400, "Jobs per day must be between 1 and 100")
    if "remove_after_days" in s and (not isinstance(s["remove_after_days"], int) or not 0 <= s["remove_after_days"] <= 90):
        raise HTTPException(400, "Remove jobs after must be between 0 (never) and 90 days")
    if "auto_apply" in s and not isinstance(s["auto_apply"], bool):
        raise HTTPException(400, "Apply automatically must be on or off")
    if "skip_unpaid" in s and not isinstance(s["skip_unpaid"], bool):
        raise HTTPException(400, "Skip unpaid jobs must be on or off")
    if "hourly_check" in s and not isinstance(s["hourly_check"], bool):
        raise HTTPException(400, "Check for new jobs every hour must be on or off")
    for t in s.get("schedule", {}).get("times", []):
        if not re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", t):
            raise HTTPException(400, f"Schedule time {t!r} must look like 09:30")


def _new_schedule_skips_past_times(before: dict, after: dict):
    """Turning daily runs on, or adding a time, never starts a run at once for a time already passed today: the
    catch-up of missed times is for a PC that was asleep, not for a schedule you have just set."""
    old, new = before.get("schedule") or {}, after.get("schedule") or {}
    if not new.get("enabled"):
        return
    added = set(new.get("times") or []) - set(old.get("times") or []) if old.get("enabled") else set(new.get("times") or [])
    if not added:
        return
    from jobbot.api import scheduler
    user = accounts.current_user.get(None)
    if user is not None:
        scheduler.cover_due_slots(user.id, why="that time had already passed when the schedule was set; the next one runs as usual")


def _drop_unpaid(settings: dict):
    """Switched on: unpaid jobs already waiting leave the queue now, not at the next search."""
    from jobbot import pipeline
    conn = db.connect()
    try:
        pipeline.drop_unpaid(conn, settings)
    finally:
        conn.close()


@router.put("/settings")
def put_settings(body: dict):
    _validate(body)
    # Reply detection is switched on the Tracker page; a Settings page loaded earlier (another tab) must not turn
    # it back off with the value it loaded.
    before = config.load_settings()
    body["reply_detection"] = bool(before.get("reply_detection"))
    config.save_json("settings.json", body)
    _new_schedule_skips_past_times(before, body)
    _drop_unpaid(body)
    return body


@router.patch("/settings")
def patch_settings(body: dict):
    """Changes a few settings at once (used by the dashboard quick controls)."""
    s = config.load_settings()
    before = {k: (dict(v) if isinstance(v, dict) else v) for k, v in s.items()}
    for k, v in body.items():
        if isinstance(v, dict) and isinstance(s.get(k), dict):
            s[k] = {**s[k], **v}
        else:
            s[k] = v
    _validate(s)
    config.save_json("settings.json", s)
    _new_schedule_skips_past_times(before, s)
    if "skip_unpaid" in body:
        _drop_unpaid(s)
    return s
