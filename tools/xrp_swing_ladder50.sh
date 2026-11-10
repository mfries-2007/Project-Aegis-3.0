#!/usr/bin/env bash
# XRP SWING — 50-day rung of the ladder (2026-11-01, second attempt).
#
# WHY THIS WAS REWRITTEN
# The first attempt wrapped every run in `timeout 5400 python ...`. Under the
# scheduled launcher that resolved to exit=127 (command not found) for all
# three cells, so the rung silently measured nothing while logging
# "LADDER50 DONE". The wrapper is gone: a fixed wall-clock cap on a run that
# legitimately takes 20-40 minutes buys nothing and was the only failure.
#
# WHAT IT RUNS
# The cell that actually passed the 12-day rung (data/reports/probe_t55.log):
#
#   tp_r 0.60, stop 3.0 x ATR14(15m), slots 4, mode-geometry,
#   no session gate, min_conf 0, min_rr 0.5, tier floors 55/62/75
#   -> 15 trades / 12d (1.25/day), WR 86.7%, PF 2.97, fee 16.6%, net +0.52
#
# The tier floors 55/62/75 (--good-conf/--conv-conf/--inst-conf) are the
# frequency lever: the frozen defaults are 75/82/90 and cap the cell at
# ~0.6 trades/day regardless of signal supply (468 valid candidates -> 9
# executed on the 12-day window before the floors were lowered).
#
# --min-rr 0.5 is NOT optional: trade_filter's SWING default floor is 2.0R,
# so a 0.6R design is rejected outright ("Risk Reward below 2") and the run
# reports zero trades.
#
# Two legs are measured because they decide which cost model the cell is
# proposed on: maker (rest entry, maker TP/SL, fill p=1.0) and taker.
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p data/reports

LOG=data/reports/xrp_ladder50.log
: > "$LOG"

# INTERPRETER: never bare `python`. On this box the first `python` on PATH is
# the Windows Store alias at AppData/Local/Microsoft/WindowsApps/python, which
# intermittently exits 127 without running anything -- that is what silently
# killed the v1 and v2 ladders (rc=127, zero output). The project venv is
# pinned instead, and a missing interpreter aborts the ladder loudly.
PY="$PWD/.venv/Scripts/python.exe"
[ -x "$PY" ] || PY="$PWD/../.venv/Scripts/python.exe"
if [ ! -x "$PY" ]; then
  echo "FATAL: no interpreter at $PY" >> "$LOG"
  exit 1
fi
echo "interpreter: $PY" >> "$LOG"

run () {
  tag="$1"; shift
  rm -f data/backtest_engine.lock
  echo "=== $tag START $(date -u +%H:%M:%SZ) : $* ===" >> "$LOG"
  # -u so the timing/heartbeat lines are visible while the cell computes.
  "$PY" -u -X utf8 -m tools.xrp_swing_lab --days 50 "$@" --tag "$tag" \
    >> "data/reports/xrp_lab_${tag}.log" 2>&1
  rc=$?
  echo "exit=$rc" >> "data/reports/xrp_lab_${tag}.log"
  echo "--- $tag done rc=$rc $(date -u +%H:%M:%SZ) ---" >> "$LOG"
}

COMMON="--tp-r 0.60 --stop-mult 3.0 --slots 4 --sessions none \
--mode-geometry --min-conf 0 --min-rr 0.5 \
--good-conf 55 --conv-conf 62 --inst-conf 75"

run L50_maker $COMMON --entry-leg rest --tp-leg maker --sl-leg maker --maker-p 1.0
run L50_taker $COMMON

echo "LADDER50 DONE $(date -u +%H:%M:%SZ)" >> "$LOG"
