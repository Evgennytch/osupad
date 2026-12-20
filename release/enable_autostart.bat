@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0setup_autostart.ps1" -Action Install
if errorlevel 1 echo.
if errorlevel 1 echo Installation failed. See the error above.
pause
