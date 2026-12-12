"""Questions the bot could not answer, and your saved answers that it reuses."""
import json

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from jobbot.core import db, profile_sync

router = APIRouter(prefix="/api", tags=["questions"])


@router.get("/questions")
def questions():
    conn = db.connect()
    try:
        return {"open": [dict(r) | {"options": json.loads(r["options"] or "[]")} for r in db.open_questions(conn)],
                "saved": [dict(r) for r in db.all_answers(conn)]}
    finally:
        conn.close()


class Answer(BaseModel):
    question: str
    answer: str


@router.post("/answers")
def save_answer(body: Answer):
    if not body.question.strip() or not body.answer.strip():
        raise HTTPException(400, "Question and answer are both needed.")
    conn = db.connect()
    try:
        db.save_answer(conn, body.question, body.answer)
    finally:
        conn.close()
    filled = profile_sync.fill_from_answer(body.question, body.answer)
    return {**questions(), "profile_filled": filled}


@router.delete("/questions/{question_id}")
def skip_question(question_id: int):
    """Not worth answering: closed without saving anything; the jobs waiting on it are skipped."""
    conn = db.connect()
    try:
        skipped = db.dismiss_question(conn, question_id)
    finally:
        conn.close()
    return {**questions(), "jobs_skipped": skipped}


@router.delete("/answers/{answer_id}")
def delete_answer(answer_id: int):
    conn = db.connect()
    try:
        db.delete_answer(conn, answer_id)
    finally:
        conn.close()
    return questions()
