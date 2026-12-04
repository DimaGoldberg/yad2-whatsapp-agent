@echo off
rem Launch the Yad2 WhatsApp bot in interactive chat mode using the project venv.
cd /d "%~dp0"
".venv\Scripts\python.exe" -m src.bot --chat %*
