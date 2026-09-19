@echo off
rem Live backtest progress: percent, ETA, candles analyzed, trades.
rem Runs after every refresh; close the window when done reading.
cd /d "%~dp0"
.venv\Scripts\python.exe -m tools.backtest_status
echo.
pause
