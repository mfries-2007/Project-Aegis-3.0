#!/usr/bin/env bash
# Daily 19:55 backtest round on the FIXED engine — 4 LEGS ONLY
# (2026-09-27 operator decision: prove BTC+ETH profitable first;
# SOL/DOGE collect data in the live app, their rosters dormant).
# (bounded lookback + slim decisions — no more 86k-candle OOM).
# Sequential, RAM-safe: one launcher at a time. Progress per run is
# heartbeat to data/backtests/progress/ — check anytime with
# backtest_status.bat (percent / ETA / candles / trades).
set -u
cd "E:/Project-Aegis 3.0 - Copy" || exit 1
PY="E:/Project-Aegis 3.0 - Copy/.venv/Scripts/python.exe"
LOG="backtest_output/round_log.txt"

note() { echo "$(date +%H:%M:%S) $*" >> "$LOG"; }

# Overlap guard (2026-09-26 incident): two rounds ran at once and doubled
# every leg's wall time (~52 min vs ~22 min). Whoever starts a round —
# scheduled fire or manual kick — takes this lock first; a second starter
# exits instead of interleaving. A stale lock (pid no longer alive) is
# replaced, so a crashed round never blocks the next night.
LOCK="backtest_output/round.lock"
if [ -f "$LOCK" ]; then
  lockpid="$(cat "$LOCK" 2>/dev/null)"
  if [ -n "$lockpid" ] && kill -0 "$lockpid" 2>/dev/null; then
    note "=== round SKIPPED: another round already running (pid $lockpid) ==="
    exit 0
  fi
  note "=== stale round lock (pid $lockpid dead) — replacing ==="
fi
echo $$ > "$LOCK"
trap 'rm -f "$LOCK"' EXIT

# Round folder opens BEFORE the first leg (start stamp = round start)
# and closes after the loop (end stamp = round end): one folder per
# round in BOTH data/backtests/output/ and data/backtests/progress/.
"$PY" -m backtesting.dated_export begin >> "$LOG" 2>&1
ROUND_DIR="$("$PY" -m backtesting.dated_export begin)"
note "=== round folder: $ROUND_DIR ==="

note "=== round start (4 launchers, sequential, fixed engine) ==="

for job in \
  "BTC swing  : backtesting.backtest_launcher.launch_btc_swing : backtest_output/btc/newswing1.txt" \
  "ETH swing  : backtesting.backtest_launcher.launch_eth_swing : backtest_output/eth/newswing1.txt" \
  "BTC scalp  : backtesting.backtest_launcher.launch_btc_scalp : backtest_output/btc/newscalp1.txt" \
  "ETH scalp  : backtesting.backtest_launcher.launch_eth_scalp : backtest_output/eth/newscalp1.txt"
do
  label="${job%%:*}:*"
  label="${job%%:*}"
  module="$(echo "$job" | cut -d: -f2 | xargs)"
  outfile="$(echo "$job" | cut -d: -f3 | xargs)"

  note "=== $label start ==="
  "$PY" -u -m "$module" > "$outfile" 2>&1
  code=$?
  note "$label exit=$code (see $outfile)"
done

note "=== round complete ==="
"$PY" -m backtesting.dated_export end >> "$LOG" 2>&1
# Catch-up completion marker (backtest_output/catchup_round.ps1): a
# round counts as DONE for today only when it reached this line. A
# round that died mid-run writes no marker, so the watchdog's 5-min
# catch-up re-runs it from scratch in the NEXT serial folder.
date +%F > "data/backtests/output/.round_done_$(date +%F)"
rm -f "$LOCK"
trap - EXIT
