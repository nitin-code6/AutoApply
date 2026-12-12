"""Resumes (upload, delete, re-read) and the role settings attached to each resume."""
import json
import re
import unicodedata
import zipfile
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, UploadFile

from jobbot.ai import llm, resume_parser, resume_review, scorer
from jobbot.core import accounts, config, db
from jobbot.api.state import background, ensure_idle, spawn

router = APIRouter(prefix="/api", tags=["resumes"])


def _roles() -> dict:
    return json.loads((config.CONFIG_DIR / "roles.json").read_text(encoding="utf-8"))


MAX_RESUME_BYTES = 5 * 1024 * 1024
_RESERVED = {"con", "prn", "aux", "nul", *(f"com{i}" for i in range(1, 10)), *(f"lpt{i}" for i in range(1, 10))}


def safe_name(raw: str) -> str:
    """A file name that works on every system: letters in any language, digits, "-", "_", "." and brackets are kept,
    everything else (spaces, < > : " / \ | ? *) becomes "_". Never hidden, never a reserved Windows name."""
    name = Path(raw or "").name
    stem, ext = name.rsplit(".", 1) if "." in name else (name, "")
    ext = f".{ext}" if ext else ""
    keep = "".join(ch if unicodedata.category(ch)[0] in "LMN" or ch in "-_.()" else "_" for ch in stem)
    stem = re.sub(r"_+", "_", keep).strip("._") or "Resume"
    if stem.lower() in _RESERVED:
        stem += "_resume"
    return stem[:80] + ext.lower()


@router.get("/resumes")
def list_resumes():
    index, reviews = resume_parser.load_index(), resume_review.load_reviews()
    conn = db.connect()
    try:
        today, total = db.applied_today_by_resume(conn, by="bot"), db.applied_by_resume(conn)
    finally:
        conn.close()
    out = []
    for file in config.resume_files():
        info = index.get(file.name, {})
        out.append({"file": file.name, "size": file.stat().st_size, "role": info.get("role"),
                    "summary": info.get("summary"), "skills": info.get("skills", [])[:20],
                    "suggested_titles": info.get("suggested_titles", []), "parse_error": info.get("error"),
                    "applied_today": today.get(file.name, 0), "applied_total": total.get(file.name, 0),
                    "review_score": (reviews.get(file.name) or {}).get("score")
                    if (reviews.get(file.name) or {}).get("mtime") == file.stat().st_mtime else None})
    return {"resumes": out, "roles": _roles(), "auto_senior_words": list(scorer.AUTO_SENIOR_WORDS)}


@router.post("/resumes")
async def upload_resumes(files: list[UploadFile] = File(...)):
    ensure_idle("change resumes")
    saved = []
    for f in files:
        name = Path(f.filename or "").name
        if not name.lower().endswith((".pdf", ".docx")):
            raise HTTPException(400, f"{name}: only PDF or DOCX files")
        data = await f.read(MAX_RESUME_BYTES + 1)
        if len(data) > MAX_RESUME_BYTES:
            raise HTTPException(400, f"{name}: larger than 5 MB")
        if not data.startswith(b"%PDF" if name.lower().endswith(".pdf") else b"PK"):
            raise HTTPException(400, f"{name}: this is not a real PDF or Word file")
        dest = config.RESUME_DIR / safe_name(name)
        dest.write_bytes(data)
        saved.append(dest)

    def process():
        resume_parser.build_index()
    background("Reading the uploaded resumes", process)
    return {"ok": True, "files": [p.name for p in saved]}


@router.get("/resumes/{name}/file")
def download_resume(name: str):
    """One of your resumes, to attach when you apply yourself."""
    from fastapi.responses import FileResponse
    file = next((f for f in config.resume_files() if f.name == Path(name).name), None)
    if file is None:
        raise HTTPException(404, "not found")
    return FileResponse(file, filename=file.name)


@router.get("/resumes/{name}/view")
def view_resume(name: str):
    """A resume to read in the app, without downloading it. A PDF opens in the browser's own viewer (inside the
    app's panel, so only this site may frame it); a Word file comes back as safe HTML. Nothing in the file changes."""
    from fastapi.responses import FileResponse
    from jobbot.core import docview
    file = _resume(name)
    if file.suffix.lower() == ".pdf":
        return FileResponse(file, media_type="application/pdf", headers={
            "content-disposition": f'inline; filename="{file.name}"',
            "x-frame-options": "SAMEORIGIN",
            "content-security-policy": "default-src 'none'; frame-ancestors 'self'; object-src 'self'; style-src 'unsafe-inline'"})
    try:
        return {"kind": "html", "name": file.name, "html": docview.docx_html(file)}
    except (zipfile.BadZipFile, KeyError, ValueError) as e:
        raise HTTPException(422, f"This file can't be shown here: {e}. Download it instead.")


@router.delete("/resumes/{name}")
def delete_resume(name: str):
    ensure_idle("change resumes")
    file = config.RESUME_DIR / Path(name).name
    if not file.exists():
        raise HTTPException(404, "not found")
    file.unlink()
    roles = _roles()
    roles["roles"] = [r for r in roles["roles"] if r.get("resume") != file.name]
    config.save_json("roles.json", roles)
    resume_review.forget(file.name)
    index = resume_parser.load_index()
    index.pop(file.name, None)
    resume_parser.index_path().write_text(json.dumps(index, indent=2, ensure_ascii=False), encoding="utf-8")
    return list_resumes()


# (user id, resume) -> {"state": "running" | "failed", "error"} while a resume check runs or after it failed
_reviews: dict[tuple[int, str], dict] = {}


def _resume(name: str) -> Path:
    file = next((f for f in config.resume_files() if f.name == Path(name).name), None)
    if file is None:
        raise HTTPException(404, "Resume not found")
    return file


@router.get("/places")
def place_suggestions():
    """Cities and regions from the jobs you have found (most common first), for the Locations box. Countries come
    from the browser itself, so nothing here is a fixed list."""
    from collections import Counter
    from jobbot.core import places
    conn = db.connect()
    try:
        rows = conn.execute("SELECT location FROM jobs WHERE COALESCE(location, '') <> ''").fetchall()
    finally:
        conn.close()
    seen = Counter()
    for (location,) in rows:
        first = re.split(r"[,/(]", location)[0]
        name = " ".join(w for w in first.split() if w.lower() not in places.GENERIC).strip(" -")
        if len(name) > 2:
            seen[name] += 1
    return {"places": [n for n, _ in seen.most_common(300)]}


@router.get("/resumes/{name}/review")
def get_review(name: str):
    """The resume check: running, failed, done (with the review), or none yet."""
    file = _resume(name)
    job = _reviews.get((accounts.current_user.get().id, file.name), {})
    if job.get("state") == "running":
        return {"state": "running"}
    found = resume_review.saved(file.name)
    if found:
        return {"state": "done", "review": found}
    if job.get("state") == "failed":
        return {"state": "failed", "error": job["error"]}
    return {"state": "none"}


@router.post("/resumes/{name}/review")
def start_review(name: str):
    """Checks a resume with the AI in the background (about 20 seconds)."""
    file = _resume(name)
    key = (accounts.current_user.get().id, file.name)
    if _reviews.get(key, {}).get("state") == "running":
        return {"ok": True}
    _reviews[key] = {"state": "running"}

    def work():
        try:
            resume_review.review(file.name)
            _reviews.pop(key, None)
        except llm.QuotaExhausted as e:
            _reviews[key] = {"state": "failed", "error": "Gemini is busy right now. Try again in a few minutes."
                             if isinstance(e, llm.Busy) else "The AI's free daily limit is used up. Try again tomorrow."}
        except (llm.LLMError, ValueError) as e:
            _reviews[key] = {"state": "failed", "error": str(e)}
        except Exception as e:
            print(f"Resume check for {file.name} failed: {e}")
            _reviews[key] = {"state": "failed", "error": "The check could not finish. Try again in a minute."}
    spawn(work)
    return {"ok": True}


@router.post("/resumes/reparse")
def reparse():
    background("Re-reading resumes", lambda: resume_parser.build_index(force=True))
    return {"ok": True}


@router.put("/roles")
def put_roles(body: dict):
    path = config.CONFIG_DIR / "roles.json"
    old = path.read_text(encoding="utf-8")
    config.save_json("roles.json", body)
    try:
        roles = config.load_roles()
    except Exception as e:  # anything that does not load is never kept: the last good roles stay
        path.write_text(old, encoding="utf-8")
        raise HTTPException(400, str(e) if isinstance(e, config.ConfigError) else f"These role settings are not valid: {e}")
    from jobbot import pipeline
    conn = db.connect()
    try:
        dropped = pipeline.drop_outside_places(conn, roles)
    finally:
        conn.close()
    return {**list_resumes(), "dropped": dropped}
