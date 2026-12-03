"""Daily limits the site owner sets on the Admin page: AI calls and applications per account. 0 means no limit.

Kept next to the accounts database (not in an account's workspace), so no account can change its own. One default
applies to every account; an account can have its own value instead. The owner's own account is never limited.
"""
import json
import threading

from jobbot.core import config

KINDS = ("ai_calls", "applications")
_lock = threading.Lock()


def _file():
    return config.APP_DATA / "limits.json"


def load() -> dict:
    """{"default": {"ai_calls": n, "applications": n}, "users": {"<id>": {kind: n}}}"""
    try:
        data = json.loads(_file().read_text(encoding="utf-8"))
        default = data.get("default") or {}
        return {"default": {k: max(0, int(default.get(k) or 0)) for k in KINDS},
                "users": {str(u): {k: max(0, int(v)) for k, v in (vals or {}).items() if k in KINDS and v is not None}
                          for u, vals in (data.get("users") or {}).items()}}
    except (OSError, ValueError, TypeError, AttributeError):  # missing, damaged or edited into another shape
        return {"default": {k: 0 for k in KINDS}, "users": {}}


def _save(data: dict):
    f = _file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
    tmp.replace(f)


def set_default(values: dict):
    with _lock:
        data = load()
        data["default"].update({k: max(0, int(values[k] or 0)) for k in KINDS if k in values})
        _save(data)


def set_user(user_id: int, values: dict):
    """values: {kind: n} sets the account's own limit; {kind: None} goes back to the default."""
    with _lock:
        data = load()
        own = data["users"].setdefault(str(user_id), {})
        for k in KINDS:
            if k in values:
                if values[k] is None:
                    own.pop(k, None)
                else:
                    own[k] = max(0, int(values[k]))
        if not own:
            data["users"].pop(str(user_id), None)
        _save(data)


def for_user(user_id) -> dict:
    """The limits in force for one account: {kind: n}, 0 = no limit."""
    data = load()
    return {**data["default"], **data["users"].get(str(user_id), {})}


def current() -> dict:
    """The limits for the account whose workspace is in use. The owner's workspace has none."""
    ws = config.workspace()
    if ws == config.OWNER_WORKSPACE or not ws.name.isdigit():
        return {k: 0 for k in KINDS}
    return for_user(ws.name)
