"""Finds your Telegram chat ID. Put TELEGRAM_BOT_TOKEN in .env, message your bot, then run this."""
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import requests  # noqa: E402

from jobbot.core import config  # noqa: E402,F401  (loads .env)

token = os.getenv("TELEGRAM_BOT_TOKEN")
if not token:
    sys.exit("Set TELEGRAM_BOT_TOKEN in .env first.")

r = requests.get(f"https://api.telegram.org/bot{token}/getUpdates", timeout=20).json()
if not r.get("ok"):
    sys.exit(f"Telegram error: {r.get('description')}. Check the token.")
chats = {}
for u in r["result"]:
    chat = (u.get("message") or {}).get("chat")
    if chat:
        chats[chat["id"]] = chat.get("first_name") or chat.get("title") or ""
if not chats:
    sys.exit("No messages found. Open your bot in Telegram, press Start, send 'hi', then run this again.")
for cid, name in chats.items():
    print(f"TELEGRAM_CHAT_ID={cid}   ({name})")
cid = next(iter(chats))
requests.post(f"https://api.telegram.org/bot{token}/sendMessage",
              data={"chat_id": cid, "text": "AutoApply connected."}, timeout=20)
print("Sent a test message. Copy the TELEGRAM_CHAT_ID line into .env.")
