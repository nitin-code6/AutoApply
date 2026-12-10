"""New application questions on Telegram: sent when the Chrome extension meets one, answered by replying.

The answer is saved exactly like one typed on the Questions page: it is reused on every future form, fills the
matching profile field, and the job that stopped on it goes back in line for the extension.
"""
import json

import requests

from jobbot.core import config, db
from jobbot.integrations import notify

STATE = "telegram_questions.json"  # {"offset": next Telegram update id, "messages": {message_id: question}}


def _state() -> dict:
    try:
        return json.loads((config.workspace() / "config" / STATE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"offset": None, "messages": {}}


def _save(state: dict):
    f = config.workspace() / "config" / STATE
    f.parent.mkdir(parents=True, exist_ok=True)
    state["messages"] = dict(list(state["messages"].items())[-50:])  # the latest questions are enough
    state["answers"] = dict(list(state.get("answers", {}).items())[-50:])
    f.write_text(json.dumps(state), encoding="utf-8")


def send(question: str, options: list, job: dict) -> bool:
    """Sends the question to the user's Telegram (when connected). Options become tap-to-answer buttons."""
    api, chat = notify._tg()
    if not api:
        return False
    text = (f"New question for {job.get('title')} at {job.get('company')}:\n\n{question}\n\n"
            "Reply to this message with your answer (or tap an option). It is saved and reused on every form, "
            "and the bot then applies to this job.")
    data = {"chat_id": chat, "text": text[:4000]}
    if options:
        keyboard = [[{"text": str(o)[:60]}] for o in options[:12]]
        data["reply_markup"] = json.dumps({"keyboard": keyboard, "one_time_keyboard": True, "resize_keyboard": True})
    try:
        r = requests.post(f"{api}/sendMessage", data=data, timeout=20).json()
    except requests.RequestException:
        return False
    if not r.get("ok"):
        return False
    state = _state()
    state["messages"][str(r["result"]["message_id"])] = question
    _save(state)
    return True


def collect() -> int:
    """Reads Telegram replies to the questions sent and saves them as answers. Returns how many were saved."""
    api, chat = notify._tg()
    state = _state()
    if not api or not state["messages"]:
        return 0
    params = {"timeout": 0}
    if state.get("offset"):
        params["offset"] = state["offset"]
    try:
        updates = requests.get(f"{api}/getUpdates", params=params, timeout=15).json().get("result", [])
    except requests.RequestException:
        return 0
    def say(text: str, keyboard_off: bool = False):
        try:
            requests.post(f"{api}/sendMessage", timeout=20, data={
                "chat_id": chat, "text": text, **({"reply_markup": json.dumps({"remove_keyboard": True})} if keyboard_off else {})})
        except requests.RequestException:
            pass

    conn = db.connect()
    saved = 0
    state.setdefault("answers", {})  # your Telegram message id -> the question it answered (an edit changes it)
    try:
        open_now = {q["question"] for q in db.open_questions(conn, distinct=False)}  # every wording sent to Telegram
        for u in updates:
            state["offset"] = u["update_id"] + 1
            edited = "edited_message" in u
            msg = u.get("edited_message") or u.get("message") or {}
            text = (msg.get("text") or "").strip()
            if str(msg.get("chat", {}).get("id")) != str(chat) or not text or text.startswith("/"):
                continue
            mine = str(msg.get("message_id", ""))
            replied = str((msg.get("reply_to_message") or {}).get("message_id", ""))
            # An edit corrects the answer it first gave. A reply to a question message answers (or changes the
            # answer to) that question, even one answered already. A plain message, or a tapped option, answers
            # the latest question still open.
            question = (state["answers"].get(mine) if edited else None) or state["messages"].get(replied) or next(
                (q for q in reversed(list(state["messages"].values())) if q in open_now), None)
            if not question:
                if not edited:
                    say("No question is waiting right now. New ones from job forms will appear here.")
                continue
            db.save_answer(conn, question, text)
            from jobbot.core import profile_sync
            profile_sync.fill_from_answer(question, text)
            open_now.discard(question)
            state["answers"][mine] = question
            saved += 1
            print(f"[telegram] answer {'changed' if edited else 'saved'} for {question!r}")
            say(f"{'Changed to' if edited else 'Saved'}: {text}\nThis answer is used on every form that asks it, and the job "
                "is back in line for the bot (now if it is running, otherwise on the next run).", keyboard_off=True)
    finally:
        conn.close()
        _save(state)
    return saved
