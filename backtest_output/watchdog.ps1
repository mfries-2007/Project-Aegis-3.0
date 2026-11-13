# AEGIS keepalive watchdog - single-shot check (docs/DATA_ACCRUAL_PLAN.md lever 1).
#
# 2026-09-26 redesign: the scheduled task fires this script every 5 minutes
# (06:00-22:55 window); each firing is ONE short-lived process. The previous
# .bat ran an internal 5-min loop with a lock file whose fresh-lock path
# deleted the lock itself, so every task re-fire spawned ANOTHER loop -
# three instances were found running, each a flashing CMD console.
# Single-shot + task repetition = no loop, no lock, nothing can pile up,
# and no console window is ever visible (task action runs the VBS wrapper,
# which runs this hidden).
#
# Behavior: if the app heartbeat (written every 60s by
# app/services/autostart_service.py) is missing or older than 10 minutes,
# relaunch the app with the autostart environment. The kill switch, STOP_NOW
# grace close, and nightly 23:00-06:00 stand-down (handled by the task's
# /ET end time) are all unchanged.
#
# 2026-09-27 fix: the app runs as python.exe (not pythonw.exe) - the old
# kill filter missed it entirely, so a wedged instance survived and the
# relaunch created a duplicate (two app processes found 09-27). Now both
# interpreter names are killed, and a survivor check refuses to start a
# second instance if the first cannot be killed.

$ErrorActionPreference = 'SilentlyContinue'
$root = 'E:\Project-Aegis 3.0 - Copy'

# 2026-11-01 fix (live-down incident): this script launched
# `.venv\Scripts\pythonw.exe main.py`, but there is NO root main.py in
# this tree (app/main.py only). pythonw has no console, so it exited
# instantly and wrote nothing -- the watchdog logged "relaunched" every
# 5 minutes for over a day while the app stayed DOWN and no live trade
# could be scanned. Entry point is now `-m app.main` (same as
# uptime_start.bat), stderr is captured so a future failure is visible,
# and the kill/survivor filters match BOTH spellings: the `-m app.main`
# command line contains "app.main" but not "main.py", so the old filter
# would have missed every instance and started duplicates.
$appMatch = 'main.py*', '*app.main*', '*app\main.py*'
$launchLog = Join-Path $root 'backtest_output\watchdog_launch.log'
$hb   = Join-Path $root 'data\execution\app_heartbeat.json'
$log  = Join-Path $root 'backtest_output\watchdog.log'

# Night stand-down (2026-09-29): the trigger is continuous (PT5M, no end),
# so THIS script owns the nightly quiet hours. 23:05-06:00 the app must
# stay down (AEGIS_UptimeStop's 22:00 graceful close + STOP_NOW semantics),
# and a stale heartbeat in that window is EXPECTED, not a crash.
$now = Get-Date
$minute = $now.Hour * 60 + $now.Minute
if ($minute -ge (23*60+5) -or $minute -lt (6*60)) { exit 0 }

$fresh = $false
if (Test-Path $hb) {
    $age = (Get-Date) - (Get-Item $hb).LastWriteTime
    $fresh = $age.TotalMinutes -lt 10
}

# Round catch-up (2026-09-30): every firing asks whether today's
# backtest round is owed (missed 19:55 while the laptop was off, or
# died mid-run) and starts it via the same hidden VBS as the task.
# ~30ms file read; exits instantly when today's round is done/running.
& (Join-Path $root 'backtest_output\catchup_round.ps1')

if (-not $fresh) {
    Set-Location $root
    # If an app process still exists with a stale heartbeat it is a
    # frozen zombie (GUI thread hung - no automation, no trades). Kill
    # it first so the relaunch cannot double-run the app. The app runs
    # as python.exe; pythonw.exe is included for the hidden relaunches.
    Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
        Where-Object { $cl = $_.CommandLine; $cl -and ($appMatch | Where-Object { $cl -like $_ }) } |
        ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

    # Refuse to double-start: if a main.py process survived the kill
    # (or a fresh one raced us), log and wait for the next firing.
    $survivor = Get-CimInstance Win32_Process -Filter "Name='python.exe' OR Name='pythonw.exe'" |
        Where-Object { $cl = $_.CommandLine; $cl -and ($appMatch | Where-Object { $cl -like $_ }) }
    if ($survivor) {
        Add-Content -Path $log -Value ("{0} skip relaunch - app process {1} still alive" -f (Get-Date -Format s), ($survivor.ProcessId -join ','))
    }
    else {
        $env:AEGIS_AUTOSTART   = '1'
        $env:AEGIS_EXEC_ARMED  = '1'
        # Unattended real-money autopilot (operator executive order
        # 2026-10-30): a heartbeat-stale relaunch must not silently
        # pause live trading. application.py only ASKS; set_enabled()
        # still refuses unless every fail-closed check holds.
        $env:AEGIS_LIVE_AUTOPILOT = '1'
        $env:AEGIS_MAKER_ENTRY = '1'
        $env:AEGIS_ALWAYS_ON   = '1'
        # XRP SWING frozen D8 config — procedure step 8 paper-trade
        # (registered docs/XRP_SWING_PROCEDURE_2026_10_25.md STEP 8,
        # 2026-10-26, operator-approved launch path). Every relaunch
        # must carry it, or the paper ledger would silently switch
        # configs mid-accrual.
        $env:AEGIS_MIN_ENTRY_CONFIDENCE   = '80'
        $env:AEGIS_MAX_RISK_PER_TRADE     = '0.005'
        $env:AEGIS_BACKTEST_ENTRY_LEG     = 'rest'
        $env:AEGIS_MAKER_FILL_PROBABILITY = '1.0'
        $env:AEGIS_TP_EXIT_LEG            = 'maker'
        $env:AEGIS_SL_EXIT_LEG            = 'maker'
        $env:AEGIS_SESSION_ALLOWLIST      = 'LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS'
        # THREE SYMBOLS SIDE BY SIDE (operator order 2026-10-27): the
        # globals above stay byte-identical to the XRP D8 frozen config;
        # each cell's OWN registered config rides on a per-symbol
        # override (config/symbol_env.py -- AEGIS_X_<SYMBOL> wins).
        $env:AEGIS_FOCUS_SYMBOLS                = 'XRPUSD,DOGEUSD,ETHUSD'
        $env:AEGIS_ROTATION_MODE                = 'SWING'
        # ETH D15 frozen (docs/ETH_SWING_PROCEDURE_2026_10_22.md)
        $env:AEGIS_SESSION_ALLOWLIST_ETHUSD     = 'LONDON,LONDON_NEWYORK,ASIA'
        $env:AEGIS_MAX_RISK_PER_TRADE_ETHUSD    = '0.05'
        # 2026-11-13: $30 must reach the 5% tier (was hard-wired below $10).
        $env:AEGIS_SMALL_ACCOUNT_RISK_BELOW     = '35'
        # DOGE D8 frozen (docs/DOGE_SWING_PROCEDURE_2026_10_24.md):
        # conf 85, all five sessions (= no gate), cap 0 (= legacy)
        $env:AEGIS_MIN_ENTRY_CONFIDENCE_DOGEUSD = '85'
        $env:AEGIS_SESSION_ALLOWLIST_DOGEUSD    = 'ASIA,LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS'
        $env:AEGIS_MAX_RISK_PER_TRADE_DOGEUSD   = '0'
        # Max-leverage-per-symbol mode: venue caps ETH 200x / DOGE 100x /
        # XRP 100x (guides + live endpoint, 2026-10-27); the liquidation
        # ceiling clamp still bounds leverage by stop geometry.
        $env:AEGIS_LEVERAGE_AT_MAX               = '1'
        # -m app.main, never `main.py` (see the 2026-11-01 note above).
        # Redirect both streams: pythonw is console-less, so without this
        # an import failure is invisible and the loop is silent again.
        Start-Process -FilePath (Join-Path $root '.venv\Scripts\pythonw.exe') `
                      -ArgumentList '-m','app.main' -WindowStyle Hidden `
                      -RedirectStandardError $launchLog -RedirectStandardOutput ($launchLog + '.out')
        Add-Content -Path $log -Value ("{0} relaunched (heartbeat stale) -> -m app.main" -f (Get-Date -Format s))
    }
}
