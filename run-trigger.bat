@echo off
rem Always-on Telegram trigger listener (no browser): admin sends `run` on
rem Telegram -> one Yad2 poll. Auto-restarts if it crashes; logs to bot.log.
cd /d "%~dp0"
:loop
echo [%date% %time%] starting trigger listener >> bot.log
".venv\Scripts\python.exe" -m src.trigger >> bot.log 2>&1
echo [%date% %time%] trigger listener exited (code %errorlevel%), restarting in 30s >> bot.log
timeout /t 30 /nobreak >nul
goto loop
