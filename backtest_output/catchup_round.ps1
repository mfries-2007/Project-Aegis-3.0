# AEGIS round catch-up check (2026-09-30 operator spec).
#
# The 19:55 scheduled trigger only starts a round if the machine is on
# AND awake at 19:55 (or wakes later the same day via
# StartWhenAvailable). Two gap cases escape it:
#
#   1. Laptop OFF at 19:55 and stays off past midnight — the day's
#      trigger is gone forever; next round is tomorrow 19:55.
#   2. Round started 19:55, laptop died 3 minutes in — the trigger
#      already "ran" today; nothing restarts the round. A partial
#      round folder (some legs' exports missing) is all that remains.
#
# The watchdog fires this script every 5 minutes (06:00-22:55). The
# check is a pure file read (~30ms) and answers ONE question: is a
# round owed?  A round is owed when BOTH hold:
#
#   a. no complete round exists for today (marker missing), and
#   b. no round is running right now (run_round.sh lock absent), and
#   c. we are past the 19:55 designated time (any minute after it —
#      "whenever the laptop is free after the designated launch").
#
# When owed, this script starts the round via the same hidden VBS the
# scheduled task uses — identical path, identical overlap guard, so a
# race with the task's own 19:55 fire resolves through run_round.sh's
# lock (second starter exits, never interleaves).
#
# A round that died MID-RUN re-runs FROM SCRATCH: its incomplete
# folder keeps the exports it managed to write (data is never
# deleted), and the fresh run opens the NEXT serial folder — that is
# the operator's "new folder in the result folder" requirement, and
# it is already how dated_export serials work.
#
# The completion marker (data/backtests/output/.round_done_YYYY-MM-DD)
# is written by run_round.sh after "=== round complete ===" — see the
# companion edit in that script.

$ErrorActionPreference = 'SilentlyContinue'
$now  = Get-Date
$root = 'E:\Project-Aegis 3.0 - Copy'
$log  = Join-Path $root 'backtest_output\watchdog.log'
$out  = Join-Path $root 'data\backtests\output'

# Quiet hours belong to the watchdog's own schedule (06:00-22:55);
# no double guard needed here.

# "After the designated launch has passed": never run today's round
# BEFORE 19:55 - a 06:30 boot waits for the task's own trigger.
# ($now was left undefined on 2026-10-01: $null -lt $null is $false, so
# the cutoff guard silently no-op'd and a morning boot could fire the
# round hours early.)
$now = Get-Date
$cutoff = $now.Date.AddHours(19).AddMinutes(55)
if ($now -lt $cutoff) { exit 0 }

$today = Get-Date -Format 'yyyy-MM-dd'
$marker = Join-Path $out (".round_done_" + $today)
if (Test-Path $marker) { exit 0 }

$lock = Join-Path $root 'backtest_output\round.lock'
if (Test-Path $lock) {
    # A fresh lock = a round is running right now; leave it alone.
    # A lock older than 12h (LOCK_MAX_AGE in dated_export.py) is a
    # crashed runner's leftover - remove it so catch-up can proceed;
    # the next run_round.sh would have replaced it anyway.
    $age = (Get-Date) - (Get-Item $lock).LastWriteTime
    if ($age.TotalHours -lt 12) { exit 0 }
    Remove-Item $lock -Force
    Add-Content -Path $log -Value ("{0} catch-up: stale round lock removed" -f (Get-Date -Format s))
}   # a round is running (or its lock is fresh)

$vbs = Join-Path $root 'backtest_output\round_hidden.vbs'
if (Test-Path $vbs) {
    Start-Process -FilePath 'wscript.exe' -ArgumentList ('"' + $vbs + '"') -WindowStyle Hidden
    Add-Content -Path $log -Value ("{0} round catch-up fired (no completion marker for {1}, no running round)" -f (Get-Date -Format s), $today)
}
exit 0
