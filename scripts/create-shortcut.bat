@echo off
rem Create a Desktop shortcut that opens the AutoGC window with no terminal.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0create-shortcut.ps1"
echo.
pause
