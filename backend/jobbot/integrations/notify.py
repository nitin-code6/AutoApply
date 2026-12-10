"""Alerts: every message is printed (so it shows in the Activity log) and, when Telegram is connected, sent there.

New application questions go to Telegram through telegram_questions.py, which uses _tg() from here.
"""
import os

import requests

from jobbot.core import config


def _tg():
    token, chat = config.secret("TELEGRAM_BOT_TOKEN"), config.secret("TELEGRAM_CHAT_ID")
    return (f"https://api.telegram.org/bot{token}", chat) if token and chat else (None, None)



def alert(message: str, screenshot_path: str | None = None):
    """Sends a message (with optional screenshot). Always prints it too."""
    print(f"[ALERT] {message}")
    api, chat = _tg()
    if not api:
        return
    try:
        if screenshot_path and os.path.exists(screenshot_path):
            with open(screenshot_path, "rb") as f:
                requests.post(f"{api}/sendPhoto", data={"chat_id": chat, "caption": message[:1000]},
                              files={"photo": f}, timeout=30)
            if len(message) > 1000:
                requests.post(f"{api}/sendMessage", data={"chat_id": chat, "text": message[:4000]}, timeout=30)
        else:
            requests.post(f"{api}/sendMessage", data={"chat_id": chat, "text": message[:4000]}, timeout=30)
    except requests.RequestException as e:
        print(f"[telegram] failed to send: {e}")
