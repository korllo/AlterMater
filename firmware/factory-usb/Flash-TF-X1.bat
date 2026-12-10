@echo off
setlocal DisableDelayedExpansion
title TF-X1 USB Firmware Installer
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0Flash-TF-X1.ps1"
set "flash_result=%ERRORLEVEL%"
echo.
pause
exit /b %flash_result%
