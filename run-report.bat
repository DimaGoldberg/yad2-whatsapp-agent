@echo off
rem Daily digest: top 10 bargain-scored Tel Aviv buy listings -> Telegram.
rem Scheduled via Windows Task Scheduler (see README).
cd /d "%~dp0"
echo [%date% %time%] report run >> bot.log
".venv\Scripts\python.exe" -m src.report >> bot.log 2>&1
echo [%date% %time%] report run finished (code %errorlevel%) >> bot.log
