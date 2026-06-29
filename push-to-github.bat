@echo off
setlocal

cd /d "%~dp0"

echo ===================================
echo  yad2 Agent - GitHub Setup
echo ===================================
echo.

:: Check git is available
git --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: git not found. Please install Git from https://git-scm.com
    pause
    exit /b 1
)

:: Init repo if not already done
if not exist ".git" (
    echo Initializing git repo...
    git init
    git branch -M main
) else (
    echo Git repo already initialized.
)

:: Stage and commit all files
echo.
echo Staging files...
git add .

git diff --cached --quiet
if errorlevel 1 (
    echo Committing...
    git commit -m "Initial commit: yad2 WhatsApp alert agent"
) else (
    echo Nothing new to commit.
)

:: Ask for GitHub repo URL
echo.
echo ===================================
echo  Next: Create a GitHub repo
echo ===================================
echo.
echo 1. Go to https://github.com/new
echo 2. Name it: yad2-whatsapp-agent
echo 3. Set it to Private
echo 4. Do NOT initialize with README (keep it empty)
echo 5. Copy the repo URL (e.g. https://github.com/yourname/yad2-whatsapp-agent.git)
echo.
start https://github.com/new
echo.
set /p REPO_URL="Paste your GitHub repo URL here and press Enter: "

if "%REPO_URL%"=="" (
    echo No URL entered. Exiting.
    pause
    exit /b 1
)

:: Set remote and push
echo.
echo Adding remote origin...
git remote remove origin 2>nul
git remote add origin %REPO_URL%

echo Pushing to GitHub...
git push -u origin main

if errorlevel 1 (
    echo.
    echo Push failed. If prompted for credentials, use your GitHub username
    echo and a Personal Access Token (not your password).
    echo Get a token at: https://github.com/settings/tokens/new
    echo Required scope: repo
) else (
    echo.
    echo ===================================
    echo  Done! Repo is live on GitHub.
    echo ===================================
    echo.
    echo Next step: add your Twilio secrets in GitHub:
    echo   Repo Settings - Secrets and variables - Actions
    echo   Add: TWILIO_ACCOUNT_SID, TWILIO_AUTH_TOKEN, TWILIO_FROM, TWILIO_TO
    echo.
    start %REPO_URL%
)

pause
