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

# Each job is label : module : stdout capture : the export it writes.
# The export is named here, in the leg's own row, so the gate below
# cannot drift from the launcher: a leg that renames its export file
# fails the gate loudly instead of being waved through.
for job in \
  "BTC swing  : backtesting.backtest_launcher.launch_btc_swing : backtest_output/btc/newswing1.txt : BTCUSD_SWING_latest.json" \
  "ETH swing  : backtesting.backtest_launcher.launch_eth_swing : backtest_output/eth/newswing1.txt : ETHUSD_SWING_latest.json" \
  "BTC scalp  : backtesting.backtest_launcher.launch_btc_scalp : backtest_output/btc/newscalp1.txt : BTCUSD_SCALP_latest.json" \
  "ETH scalp  : backtesting.backtest_launcher.launch_eth_scalp : backtest_output/eth/newscalp1.txt : ETHUSD_SCALP_latest.json"
do
  label="${job%%:*}:*"
  label="${job%%:*}"
  module="$(echo "$job" | cut -d: -f2 | xargs)"
  outfile="$(echo "$job" | cut -d: -f3 | xargs)"
  export_json="$(echo "$job" | cut -d: -f4 | xargs)"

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

  # THE EXPORT GATE (2026-10-13).
  #
  # Until now a launcher that exited 0 with a self-contradictory export
  # was indistinguishable from a good leg: the file looked right, the
  # round reached its marker, and the next reader of *_latest.json had
  # no way to see that the summary and its own ledger disagreed. On
  # 2026-09-27 an export carried total_trades=0 with an empty ledger
  # while the engine had run 9 trades.
  #
  # tools.verify_run_export recomputes every headline number from the
  # ledger the export ships: summary vs ledger, the balance chain, the
  # ranking blocks, the CI block, the registry entry, the archived
  # bytes. A leg that fails that is NOT a round result.
  #
  # --allow-revision-drift: revision drift is reported below and in the
  # verify log but is not fatal. Four legs run over hours on a tree
  # several agents commit to, so demanding code_revision == HEAD at the
  # end would fail every leg of every round - and a gate that fires on
  # ordinary drift gets muted, at which point it stops catching the
  # contradiction it exists for.
  if [ "$code" -eq 0 ]; then
    vlog="backtest_output/verify_$(echo "$label" | tr ' -' '__').txt"
    "$PY" -X utf8 -m tools.verify_run_export "data/backtests/$export_json" \
      --allow-revision-drift > "$vlog" 2>&1
    gate_code=$?
    if [ "$gate_code" -eq 0 ]; then
      note "=== $label export gate: PASS (self-consistent; $vlog) ==="
      grep -E "^(DRIFT|REVISION DRIFT)" "$vlog" >> "$LOG"
    else
      note "=== $label export gate: FAILED (exit $gate_code) -- $export_json contradicts itself ==="
      grep "^FAIL" "$vlog" >> "$LOG"
      note "  full check log: $vlog"
      ROUND_GATE_FAILED=1
    fi
  fi
done

note "=== round complete ==="
"$PY" -m backtesting.dated_export end >> "$LOG" 2>&1

# The gate has the last word on whether today's round is RECORDED.
#
# Refusing the marker is the only thing here that means "not recorded":
# data/backtests/output/.round_done_<date> is what catchup_round.ps1
# checks before re-firing a round, so a leg that contradicts itself
# leaves the day without a recorded round instead of leaving a plausible
# wrong number where the next reader expects a measurement.
#
# Exiting non-zero deliberately leaves the EXIT trap armed, so the
# engine lock is released on this path too.
if [ "${ROUND_GATE_FAILED:-0}" = "1" ]; then
  note "=== round NOT recorded: a leg's export failed self-consistency ==="
  note "  no .round_done_$(date +%F); the watchdog catch-up will re-run the round"
  exit 1
fi

# Catch-up completion marker (backtest_output/catchup_round.ps1): a
# round counts as DONE for today only when it reached this line. A
# round that died mid-run writes no marker, so the watchdog's 5-min
# catch-up re-runs it from scratch in the NEXT serial folder.
date +%F > "data/backtests/output/.round_done_$(date +%F)"
rm -f "$LOCK"
trap - EXIT
