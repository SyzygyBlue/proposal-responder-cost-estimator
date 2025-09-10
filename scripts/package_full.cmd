@echo off
setlocal ENABLEDELAYEDEXPANSION

REM Create a full backup zip of the entire application (excluding .git, venv, archives, and large outputs)
REM Usage: scripts\package_full.cmd [output.zip]

cd /d "%~dp0\.."

where tar >nul 2>&1
if errorlevel 1 (
  echo [ERROR] 'tar' is not available on PATH. On Windows 10/11, tar.exe should be present.
  echo Install/enable tar or run PowerShell Compress-Archive instead.
  exit /b 1
)

set ZIP=Proposal-Responder-Cost-Estimator_FULL.zip
if not "%~1"=="" set ZIP=%~1

echo [+] Creating %ZIP% (this may take a moment)...

REM bsdtar supports --exclude; exclude common bulky/derived folders
 tar -a -c -f "%ZIP%" ^
   --exclude=.git ^
   --exclude=scripts/venv ^
   --exclude=scripts/archive ^
   --exclude=rfp_analysis ^
   .

if errorlevel 1 (
  echo [ERROR] Failed to create %ZIP%
  exit /b 1
)

echo [OK] Created %ZIP%
exit /b 0
