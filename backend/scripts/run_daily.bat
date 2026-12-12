@echo off
rem For Windows Task Scheduler, if you prefer it over the in-app schedule. Runs search + apply once
rem for the owner's workspace.
cd /d "%~dp0.."
if not exist ..\storage\users\owner\data mkdir ..\storage\users\owner\data
"..\.venv\Scripts\python.exe" -m jobbot run >> ..\storage\users\owner\data\run.log 2>&1
