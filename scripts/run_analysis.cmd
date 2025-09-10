@echo off
setlocal ENABLEDELAYEDEXPANSION

REM Run the analyzer with optional --pdf and --out, using cmd-only tooling.
REM Usage examples:
REM   scripts\run_analysis.cmd
REM   scripts\run_analysis.cmd --pdf "..\MyRFP.pdf" --out "..\rfp_analysis"

REM Change to this script directory
cd /d "%~dp0"

REM Ensure Python is available
where python >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Python not found on PATH.
  echo Please install Python 3.8+ and try again.
  exit /b 1
)

REM Create venv if missing
if not exist "venv" (
  echo [+] Creating virtual environment...
  python -m venv venv
  if errorlevel 1 (
    echo [ERROR] Failed to create virtual environment.
    exit /b 1
  )
  call "venv\Scripts\activate.bat"
  echo [+] Upgrading pip and installing requirements...
  python -m pip install --upgrade pip
  if exist requirements.txt (
    pip install -r requirements.txt
  ) else (
    echo [WARN] requirements.txt not found; continuing.
  )
) else (
  call "venv\Scripts\activate.bat"
)

REM Run analyzer, passing through all arguments
set CMD=python enhanced_analysis.py %*
echo [+] Running: %CMD%
%CMD%
set EXITCODE=%ERRORLEVEL%
if not "%EXITCODE%"=="0" (
  echo [ERROR] Analyzer exited with code %EXITCODE%
  exit /b %EXITCODE%
)

echo [OK] Analysis complete.
exit /b 0
