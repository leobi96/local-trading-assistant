@echo off
setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo No existe .venv. Ejecute primero la instalacion indicada en README.md.
    pause
    exit /b 1
)

echo Worker automatico exclusivo para MT5 DEMO.
echo La cuenta real sera rechazada y el worker inicia bloqueado.
".venv\Scripts\python.exe" -m local_trading_assistant.mt5.automatic_worker
pause
endlocal
