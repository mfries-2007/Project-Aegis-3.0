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

# The 2026-10-03 incident: this bash lock only ever guarded THIS script.
# tools/run_round_legs.py never looked at it, so at 20:47 it started a
# second full engine while this round had been running since 19:57. Two
# engines on 4 cores with 1.16 GB free RAM; the locked ETH swing leg
# fell to 4.4% of one core and ran 11h49m to get through a third of its
# own logged candle rate.
#
# So this script now takes the SAME lock the Python side takes, via
# tools.engine_lock_cli. One implementation, two callers -- rather than a
# second bash lock that would drift out of sync with the first.
"$PY" -m tools.engine_lock_cli acquire >> "$LOG" 2>&1
case $? in
  75) rm -f "$LOCK"
      note "=== round SKIPPED: a backtest engine is already running ==="
      exit 0 ;;
  *)  note "=== engine lock acquired ===" ;;
esac

# Release both, engine lock first: the shell lock marks "a round is
# starting", the engine lock marks "an engine is resident", so it is the
# narrower of the two and the one a second starter must trip on.
cleanup() {
  "$PY" -m tools.engine_lock_cli release >> "$LOG" 2>&1
  rm -f "$LOCK"
}
trap cleanup EXIT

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

  # Scalp legs are OFF by default (2026-10-03).
  #
  # Both scalp legs sit below break-even on the last measured round and
  # cannot pay the cost model: BTC scalp PF 0.911 with fees at 151.8% of
  # gross movement on 956x turnover; ETH scalp PF 0.976 at 114.1%. Break
  # even at the 2.5R payoff is 28.6% win rate; both legs came in at 30.2%
  # and 31.6% BEFORE that toll. The swing legs are above it (PF 1.108 and
  # 1.356), so the round keeps those and drops the structural negative.
  #
  # This is a cost-structure verdict, not a tuning judgement, and it is
  # deliberately reversible: set AEGIS_ENABLE_SCALP=1 to restore both legs
  # without editing this file. The existing exports under data/backtests/
  # are left untouched, so the last scalp numbers remain auditable.
  case "$label" in
    *scalp*)
      if [ "${AEGIS_ENABLE_SCALP:-0}" != "1" ]; then
        note "=== $label SKIPPED (scalp legs disabled; set AEGIS_ENABLE_SCALP=1 to re-enable) ==="
        continue
      fi
      ;;
  esac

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
