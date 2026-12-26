@echo off
rem Push this folder to a new, empty GitHub repository.
rem   push_to_github.bat https://github.com/<you>/<repository>.git
rem When GitHub asks for a password, paste a personal access token (not your account password).
setlocal

if "%~1"=="" (
  echo Usage: push_to_github.bat https://github.com/^<you^>/^<repository^>.git
  exit /b 1
)
set "REMOTE=%~1"

echo %REMOTE% | findstr /r /c:"^https://github\.com/.*/.*\.git" /c:"^git@github\.com:.*/.*\.git" >nul
if errorlevel 1 (
  echo That does not look like a GitHub repository URL: %REMOTE%
  echo Expected: https://github.com/^<you^>/^<repository^>.git
  exit /b 1
)

where git >nul 2>nul
if errorlevel 1 (
  echo git is not installed. Install it from https://git-scm.com and run this again.
  exit /b 1
)

cd /d "%~dp0"

if exist .env echo Note: .env exists and is listed in .gitignore; it will NOT be uploaded.

if not exist .git (
  git init -q
  if errorlevel 1 exit /b 1
)
git symbolic-ref HEAD refs/heads/main >nul 2>nul
if errorlevel 1 git checkout -q -B main

rem Use your existing git identity if you have one; otherwise set one for this repository only.
git config user.name >nul 2>nul
if errorlevel 1 git config user.name "PRISM maintainer"
git config user.email >nul 2>nul
if errorlevel 1 git config user.email "prism@users.noreply.github.com"

git add -A
if errorlevel 1 exit /b 1

git diff --cached --quiet
if errorlevel 1 (
  git rev-parse --verify -q HEAD >nul 2>nul
  if errorlevel 1 (
    git commit -q -m "PRISM: change-to-deal simulator (initial import)"
  ) else (
    git commit -q -m "Update PRISM"
  )
  if errorlevel 1 exit /b 1
  echo Committed.
) else (
  echo Nothing new to commit.
)

git remote get-url origin >nul 2>nul
if errorlevel 1 (
  git remote add origin "%REMOTE%"
) else (
  git remote set-url origin "%REMOTE%"
)

echo Pushing to %REMOTE% ...
echo (If asked for a password, paste a personal access token.)
git push -u origin main
if errorlevel 1 (
  echo.
  echo Push failed. Check that the repository exists, is empty, and that you used a personal access token.
  exit /b 1
)
echo Done.
endlocal
