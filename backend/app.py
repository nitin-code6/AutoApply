"""Starts the AutoApply web app at http://127.0.0.1:8000 and opens it in your browser.

--no-browser   start without opening a tab (used by "Start with Windows", which runs this hidden)
If the app is already running, this just opens it.

HOST and PORT can be set in the environment (on a server, HOST=0.0.0.0).
"""
import os
import socket
import sys
import threading
import webbrowser

import uvicorn

from jobbot.core import config, runtime

HOST = os.getenv("HOST", "127.0.0.1")
PORT = int(os.getenv("PORT", "8000"))
URL = f"http://127.0.0.1:{PORT}"


def already_running() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def main():
    open_browser = "--no-browser" not in sys.argv
    if already_running():
        if open_browser:
            webbrowser.open(URL)
        return
    if sys.stdout is None:  # started hidden (pythonw): keep the output in a log file
        config.APP_DATA.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = open(config.APP_DATA / "server.log", "a", encoding="utf-8", buffering=1)
    sys.stdout = runtime.Tee(sys.stdout)
    from jobbot.api.app import create_app

    app = create_app()
    if open_browser:
        threading.Timer(1.5, lambda: webbrowser.open(URL)).start()
    print(f"AutoApply running at {URL}  (close this window to stop)")
    uvicorn.run(app, host=HOST, port=PORT, log_level="warning", proxy_headers=True, forwarded_allow_ips="*")


if __name__ == "__main__":
    main()
