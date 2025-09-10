@echo off
setlocal ENABLEDELAYEDEXPANSION

REM Publish this repository to GitHub via cmd (no PowerShell).
REM Usage: scripts\publish_github.cmd [repo_url]
REM Example: scripts\publish_github.cmd https://github.com/SyzygyBlue/proposal-responder-cost-estimator.git

cd /d "%~dp0\.."

where git >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Git is not installed or not on PATH.
  exit /b 1
)

set REPOURL=https://github.com/SyzygyBlue/proposal-responder-cost-estimator.git
if not "%~1"=="" set REPOURL=%~1

if not exist .git (
  echo [+] Initializing git repository...
  git init
  if errorlevel 1 exit /b 1
)

echo [+] Setting main as default branch...
 git branch -M main >nul 2>&1

echo [+] Adding files...
 git add .
if errorlevel 1 exit /b 1

for /f "tokens=*" %%s in ('git status --porcelain') do set HASCHANGES=1
if defined HASCHANGES (
  echo [+] Committing changes...
  git commit -m "Initial commit: Analyzer, configs, docs" >nul 2>&1
) else (
  echo [=] Nothing to commit; working tree clean.
)

echo [+] Configuring remote 'origin' to %REPOURL% ...
 git remote remove origin >nul 2>&1
 git remote add origin %REPOURL%
if errorlevel 1 exit /b 1

echo [+] Pushing to origin main...
 git push -u origin main
if errorlevel 1 (
  echo [ERROR] Push failed. Ensure you have permissions and are authenticated.
  exit /b 1
)

echo [OK] Published to %REPOURL%
exit /b 0
