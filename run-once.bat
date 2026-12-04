@echo off
rem One poll of the config searches (Modi'in) -> Telegram alerts for new
rem listings, then exit. Scheduled twice daily via Windows Task Scheduler.
cd /d "%~dp0"
echo [%date% %time%] scheduled run >> bot.log
".venv\Scripts\python.exe" -m src.bot --once >> bot.log 2>&1
echo [%date% %time%] scheduled run finished (code %errorlevel%) >> bot.log
