@echo off
rem Fleet Control Station - stop everything start.bat started.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\stop.ps1"
pause
