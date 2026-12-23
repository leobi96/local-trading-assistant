@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo No existe .venv. Ejecute primero la instalacion indicada en README.md.
    pause
    exit /b 1
)
".venv\Scripts\python.exe" -m local_trading_assistant.notifications.monitor
pause
