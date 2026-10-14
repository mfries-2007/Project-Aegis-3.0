@echo off
REM ===================================================================
REM  AEGIS candle backfill -- scheduled hourly, hidden.
REM
REM  WHY THIS EXISTS
REM  Between 2026-10-10 11:40 and 2026-10-13, five of the six roster
REM  symbols' candle archives stopped advancing while XRPUSD's kept
REM  going. Root cause: always_on_scanner.FOCUS_SYMBOLS defaults to
REM  "XRPUSD", narrowing the scanner rotation to one symbol, and that
REM  rotation is the ONLY continuously-running caller of
REM  CandleService.history() -- the only thing that fetches and persists
REM  candles. So an entirely deliberate decision to focus the money on
REM  one symbol also silently stopped collecting data for the other
REM  five. Nothing measured it, so it went unnoticed for three days.
REM
REM  tools/backfill_candles.py already did the right thing and covered
REM  the full venue roster; it just had nothing running it. This is that
REM  something. Fixing it in the scanner's hot path was rejected: that
REM  is the critical path the focus gate exists to relieve.
REM
REM  WHY THESE RESOLUTIONS ONLY
REM  1m, 5m, 15m -- exactly what the decision path reads. 1h stopped on
REM  2026-10-04 and 1d has never had a row for any symbol; both are out
REM  of the decision path and starting them here would be a scope
REM  change made by a scheduled job, which is the wrong place to make
REM  one. They stay flagged in docs/REAL_MONEY_READINESS_CHECKLIST.md.
REM
REM  WHY --days 1
REM  The tool fetches only the gaps it finds, so a run with nothing
REM  missing makes no exchange requests at all. --days 1 is a catch-up
REM  cushion (a laptop that was asleep) without re-fetching 60 days of
REM  history every hour. Worst case per hour: 6 symbols x 3
REM  resolutions = 18 requests, and only when something is missing.
REM
REM  LOGGING
REM  Appended here, not by an outer redirect in the launcher. A nested
REM  cmd /c "...bat" >> "...log" failed silently on 2026-09-27 and the
REM  .bat never ran at all (see candle_backfill_hidden.vbs).
REM ===================================================================

setlocal

set "REPO=E:\Project-Aegis 3.0 - Copy"
set "LOG=%REPO%\backtest_output\candle_backfill.log"

REM cd /d is required, not cosmetic: `python -m tools.backfill_candles`
REM resolves the `tools` package from the CURRENT DIRECTORY. Without
REM this the job fails with "No module named tools" and the only clue
REM is an empty log.
cd /d "%REPO%"

echo. >> "%LOG%"
echo ==== %DATE% %TIME% start ================================ >> "%LOG%"

python -m tools.backfill_candles --resolution 1m,5m,15m --days 1 >> "%LOG%" 2>&1

REM ERRORLEVEL must be captured IMMEDIATELY. `endlocal` resets it to
REM whatever it was on entry, so a script that only echoes it always
REM reports success -- which is how a scheduled backfill ends up looking
REM healthy while collecting nothing at all. Measured 2026-10-14:
REM `echo ---- exit code %ERRORLEVEL%%` also expanded to garbage
REM (`---- exit code 1LOG"`), because the doubled `%%` before `=` is
REM not a thing cmd copes with.
set "RC=%ERRORLEVEL%"

REM The tool exits 1 when gaps remain and 2 on a fatal fetch error, so
REM this line is the difference between "collected" and "sat there".
echo [exit] code=%RC% at %TIME% >> "%LOG%"

endlocal & exit /b %RC%