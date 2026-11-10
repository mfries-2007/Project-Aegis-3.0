#!/usr/bin/env bash
# XRP SWING grid — batch 2.
# Part A: close the geometry family (target/stop ratio).
# Part B: strategy-set rounds at the high-win-rate geometry, because
#         the 10-day baseline showed the ENTRY SUPPLY, not economics,
#         is what limits trades (1610 fires -> 108 valid -> 2 trades).
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p data/reports

run () {
  tag="$1"; shift
  echo "=== $tag : $* ==="
  timeout 900 python -X utf8 -m tools.xrp_swing_lab --days 10 "$@" --tag "$tag" \
    > "data/reports/xrp_lab_${tag}.log" 2>&1
  echo "exit=$?" >> "data/reports/xrp_lab_${tag}.log"
  grep -E "trades      |win rate|PF          |net PnL|fee share|trades/day" \
    "data/reports/xrp_lab_${tag}.log"
  sleep 2
}

run g03_tp60_s30 --tp-r 0.60 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none
run g04_tp85_s30 --tp-r 0.85 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none
run g05_tp70_s25 --tp-r 0.70 --stop-mult 2.5 --min-conf 0 --slots 2 --sessions none
run g06_tp70_c60 --tp-r 0.70 --stop-mult 3.0 --min-conf 60 --slots 2 --sessions none

run g07_adx_tp50 --tp-r 0.50 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none \
  --strategies "ADX Pullback"
run g08_mix_tp50 --tp-r 0.50 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none \
  --strategies "ADX Pullback,Momentum,Donchian Breakout,Order Block"
run g09_all_tp50 --tp-r 0.50 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none \
  --strategies "Order Block,Breakout,Momentum,FVG,ADX Pullback,CHOCH,VWAP Reversion,MACD Momentum,Range,Donchian Breakout"
run g10_mix_tp50_s25 --tp-r 0.50 --stop-mult 2.5 --min-conf 0 --slots 3 --sessions none \
  --strategies "ADX Pullback,Momentum,Donchian Breakout,Order Block"

echo "GRID2 DONE"
