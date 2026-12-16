@echo off
rem autopilot - runs scripts\autopilot.py with Python 3.9+ (cmd.exe / PowerShell).
rem AUTOPILOT_PYTHON=C:\path\to\python.exe picks the interpreter by hand.
setlocal
set "AP_SCRIPT=%~dp0..\scripts\autopilot.py"
if not defined AUTOPILOT_PYTHON goto try_py
"%AUTOPILOT_PYTHON%" -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if errorlevel 1 goto try_py
"%AUTOPILOT_PYTHON%" "%AP_SCRIPT%" %*
exit /b %errorlevel%

:try_py
where py >nul 2>&1
if errorlevel 1 goto try_python
py -3 -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if errorlevel 1 goto try_python
py -3 "%AP_SCRIPT%" %*
exit /b %errorlevel%

:try_python
where python >nul 2>&1
if errorlevel 1 goto none
python -c "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)" >nul 2>&1
if errorlevel 1 goto none
python "%AP_SCRIPT%" %*
exit /b %errorlevel%

:none
echo autopilot: needs Python 3.9 or newer (py -3 or python on PATH, or AUTOPILOT_PYTHON). 1>&2
if /i "%~1"=="hook" exit /b 0
exit /b 3
