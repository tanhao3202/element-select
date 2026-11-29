@echo off
setlocal
rem Start Chrome with CDP debugging port for Playwright attach (path A).
rem Chrome 136+ ignores --remote-debugging-port on the default profile,
rem so a dedicated --user-data-dir is mandatory.

set CHROME=C:\Program Files\Google\Chrome\Application\chrome.exe
if not exist "%CHROME%" set CHROME=C:\Program Files (x86)\Google\Chrome\Application\chrome.exe
if not exist "%CHROME%" (
  echo [ERROR] Chrome not found. Edit the CHROME variable in this file.
  exit /b 1
)

set PROFILE=%~dp0chrome-debug-profile
if not exist "%PROFILE%" mkdir "%PROFILE%"

start "" "%CHROME%" --remote-debugging-port=9222 --user-data-dir="%PROFILE%" --no-first-run --no-default-browser-check

echo Chrome started with CDP on http://127.0.0.1:9222
echo Profile: %PROFILE%
