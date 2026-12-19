#!/bin/sh
# Starts the virtual screen (Chrome needs one for some sites), then the app.
set -e
mkdir -p "$JOBBOT_STORAGE"
rm -f /tmp/.X99-lock
Xvfb :99 -screen 0 1366x900x24 -nolisten tcp &
sleep 1
cd /app/backend
exec python app.py --no-browser
