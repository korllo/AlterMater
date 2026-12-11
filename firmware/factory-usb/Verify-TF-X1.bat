@echo off
setlocal DisableDelayedExpansion
title TF-X1 USB Firmware Verification
powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0Flash-TF-X1.ps1" -VerifyOnly
set "flash_result=%ERRORLEVEL%"
echo.
pause
exit /b %flash_result%
