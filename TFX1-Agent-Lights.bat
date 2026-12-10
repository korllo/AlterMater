@echo off
setlocal DisableDelayedExpansion
title TF-X1 Agent Status Lights
set "TFX1_RELAY_BATCH=%~f0"
set "TFX1_RELAY_MODE="
if /I "%~1"=="/pair" set "TFX1_RELAY_MODE=--repair"
set "TFX1_RELAY_LOADER=import os, pathlib, runpy, sys, tempfile; p=pathlib.Path(os.environ['TFX1_RELAY_BATCH']); bundled=p.read_text(encoding='utf-8').partition(chr(10)+'::TFX1-PYTHON'+chr(10))[2]; cache=tempfile.TemporaryDirectory() if bundled else None; script=pathlib.Path(cache.name,'agent_lights.py') if cache else p.parent/'tools'/'agent_lights.py'; script.write_text(bundled,encoding='utf-8') if bundled else None; sys.argv.extend(['windows-setup']+os.environ.get('TFX1_RELAY_MODE','').split()); runpy.run_path(str(script),run_name='__main__')"

where.exe py.exe >nul 2>nul
if errorlevel 1 goto try_python
py -3 -I -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>nul
if errorlevel 1 goto try_python
py -3 -I -c "%TFX1_RELAY_LOADER%"
goto done

:try_python
where.exe python.exe >nul 2>nul
if errorlevel 1 goto no_python
python -I -c "import sys; sys.exit(sys.version_info < (3,9))" >nul 2>nul
if errorlevel 1 goto no_python
python -I -c "%TFX1_RELAY_LOADER%"
goto done

:no_python
echo Python 3.9 or newer is required. Install it from https://www.python.org/downloads/windows/
echo Select "Add Python to PATH" during installation, then open this file again.
pause
exit /b 1

:done
set "TFX1_RELAY_EXIT=%ERRORLEVEL%"
if "%TFX1_RELAY_EXIT%"=="0" exit /b 0
echo.
echo Setup or relay stopped. Check the message above, then open this file again.
pause
exit /b %TFX1_RELAY_EXIT%
