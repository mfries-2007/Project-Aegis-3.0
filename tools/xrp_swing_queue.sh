#!/usr/bin/env bash
# Wait for the machine-wide engine lock, then run the XRP SWING rounds.
# The lock is by design one-engine-at-a-time; another session is running
# a SCALP funnel dump, so this queue starts as soon as that engine exits
# instead of refusing (which is what lost batch 2's configs).
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p data/reports

wait_for_lock () {
  for _ in $(seq 1 240); do
    if [ ! -f data/backtest_engine.lock ]; then
      return 0
    fi
    sleep 10
  done
  return 1
}

run () {
  tag="$1"; shift
  wait_for_lock || { echo "=== $tag : LOCK NEVER FREED ==="; return 1; }
  echo "=== $tag : $* ==="
  timeout 900 python -X utf8 -m tools.xrp_swing_lab --days "${DAYS:-10}" "$@" --tag "$tag" \
    > "data/reports/xrp_lab_${tag}.log" 2>&1
  echo "exit=$?" >> "data/reports/xrp_lab_${tag}.log"
  grep -E "trades      |win rate|net PnL|fee share|trades/day" \
    "data/reports/xrp_lab_${tag}.log"
  sleep 3
}

# Geometry family at 10 days (a registered round each).
run g03_tp60_s30 --tp-r 0.60 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none
run g04_tp85_s30 --tp-r 0.85 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none
run g05_tp70_s25 --tp-r 0.70 --stop-mult 2.5 --min-conf 0 --slots 2 --sessions none
run g06_tp70_c60 --tp-r 0.70 --stop-mult 3.0 --min-conf 60 --slots 2 --sessions none

# Strategy supply at the high-win-rate geometry.
run g07_adx_tp50 --tp-r 0.50 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none \
  --strategies "ADX Pullback"
run g08_mix_tp50 --tp-r 0.50 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none \
  --strategies "ADX Pullback,Momentum,Donchian Breakout,Order Block"
run g09_all_tp50 --tp-r 0.50 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none \
  --strategies "Order Block,Breakout,Momentum,FVG,ADX Pullback,CHOCH,VWAP Reversion,MACD Momentum,Range,Donchian Breakout"
run g10_mix_tp50_s25 --tp-r 0.50 --stop-mult 2.5 --min-conf 0 --slots 3 --sessions none \
  --strategies "ADX Pullback,Momentum,Donchian Breakout,Order Block"

echo "QUEUE DONE"
