' AEGIS candle backfill -- hidden launcher for the AEGIS_CandleBackfill task.
'
' Same shape as uptime_hidden.vbs (window style 0 = fully hidden), because
' a console window appearing on the operator's desktop every hour is a
' good way to get a scheduled job disabled.
'
' The .bat does its own logging and its own cd. It must be the .bat:
' `python -m tools.backfill_candles` resolves the `tools` package from the
' current directory, and schtasks cannot set one. 2026-09-27 note on the
' sibling launcher applies here -- do not wrap this in a nested
' `cmd /c "...bat" >> "...log"` redirect; that form failed silently and the
' .bat never ran.
' 2026-10-14: created with the candle staleness incident of 2026-10-10 ->
' 2026-10-13, where 5 of 6 archives went stale for three days with nothing
' measuring it.
CreateObject("WScript.Shell").Run _
    """E:\Project-Aegis 3.0 - Copy\backtest_output\candle_backfill.bat""", _
    0, False