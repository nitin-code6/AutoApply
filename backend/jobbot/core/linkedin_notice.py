"""Remembers when LinkedIn needs signing in again, so the Dashboard can say so until the user signs in."""
import json
from datetime import datetime

from jobbot.core import config


def _file():
    return config.workspace() / "config" / "linkedin_signin.json"


def need(reason: str):
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"reason": reason, "at": datetime.now().isoformat(timespec="seconds")}), encoding="utf-8")


def clear():
    _file().unlink(missing_ok=True)


def reason() -> str:
    try:
        return json.loads(_file().read_text(encoding="utf-8")).get("reason", "")
    except (OSError, ValueError):
        return ""
