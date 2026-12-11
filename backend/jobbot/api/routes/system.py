"""This PC: start AutoApply automatically when Windows signs in, so scheduled runs happen without opening the site.

Owner only, because it changes the computer the app runs on. It adds (or removes) one shortcut in the user's
Windows Startup folder that starts the server hidden, with no window and no browser tab.
"""
import os
import subprocess
import sys
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from jobbot.core import config
from jobbot.api.routes.admin import require_owner

router = APIRouter(prefix="/api/system", tags=["system"], dependencies=[Depends(require_owner)])

SHORTCUT_NAME = "AutoApply.lnk"


def _startup_dir() -> Path | None:
    appdata = os.getenv("APPDATA")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup" if appdata else None


def _shortcut() -> Path | None:
    d = _startup_dir()
    return d / SHORTCUT_NAME if d else None


def _pythonw() -> Path:
    exe = Path(sys.executable)
    quiet = exe.with_name("pythonw.exe")
    return quiet if quiet.exists() else exe


@router.get("/autostart")
def autostart_status():
    supported = sys.platform == "win32" and _shortcut() is not None
    return {"supported": supported, "enabled": bool(supported and _shortcut().exists())}


class Autostart(BaseModel):
    enabled: bool


@router.post("/autostart")
def set_autostart(body: Autostart):
    if not autostart_status()["supported"]:
        raise HTTPException(400, "Starting with the computer is only available on Windows.")
    link = _shortcut()
    if not body.enabled:
        link.unlink(missing_ok=True)
        return autostart_status()
    link.parent.mkdir(parents=True, exist_ok=True)
    values = {"LINK": str(link), "TARGET": str(_pythonw()), "WORKDIR": str(config.BACKEND)}
    script = (
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut($env:LINK); "
        "$s.TargetPath = $env:TARGET; $s.Arguments = 'app.py --no-browser'; "
        "$s.WorkingDirectory = $env:WORKDIR; $s.WindowStyle = 7; "
        "$s.Description = 'AutoApply: runs scheduled job applications'; $s.Save()"
    )
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                            env={**os.environ, **values}, capture_output=True, text=True, timeout=30)
    if result.returncode != 0 or not link.exists():
        raise HTTPException(500, f"Could not create the startup shortcut: {result.stderr.strip()[:300]}")
    return autostart_status()
