@echo off
title AEGIS Backtest Round Status
echo ==============================================
echo  AEGIS BACKTEST ROUND - STATUS
echo ==============================================
echo.
echo --- Scheduled task ---
schtasks /Query /TN AEGIS_BacktestRound /FO LIST | findstr /I "Status TaskName"
echo.
echo --- python processes (backtest = ~2-3.5 GB) ---
tasklist /FI "IMAGENAME eq python.exe"
echo.
echo --- Round log (last 15 lines) ---
powershell -NoProfile -Command "Get-Content 'E:\Project-Aegis 3.0 - Copy\backtest_output\round_log.txt' -Tail 15"
echo.
echo --- Latest per-run summaries (python -m tools.round_summary) ---
cd /d "E:\Project-Aegis 3.0 - Copy"
".venv\Scripts\python.exe" -m tools.round_summary
echo.
pause
