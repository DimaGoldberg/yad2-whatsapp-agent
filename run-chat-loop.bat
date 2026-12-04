@echo off
rem Keep the Yad2 bot running: restart it if it crashes. Used by the Startup
rem shortcut so the bot survives reboots (it logs to bot.log, not a console).
cd /d "%~dp0"
:loop
echo [%date% %time%] starting bot >> bot.log
".venv\Scripts\python.exe" -m src.bot --chat >> bot.log 2>&1
echo [%date% %time%] bot exited (code %errorlevel%), restarting in 15s >> bot.log
timeout /t 15 /nobreak >nul
goto loop
