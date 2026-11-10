#!/usr/bin/env bash
# XRP SWING win-rate rounds — mode geometry, TP_R below 1R.
#
# Batch 2 measured the WRONG thing: SWING trusted each strategy's own 3R
# structural target, so --tp-r never reached a trade. These rounds force
# the mode geometry (--mode-geometry) and lower the RR admission floor
# (--min-rr), which are the two changes that make a sub-1R target
# representable at all.
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p data/reports

wait_for_lock () {
  for _ in $(seq 1 360); do
    [ ! -f data/backtest_engine.lock ] && return 0
    sleep 10
  done
  return 1
}

run () {
  tag="$1"; shift
  wait_for_lock || { echo "=== $tag : LOCK NEVER FREED ==="; return 1; }
  echo "=== $tag : $* ==="
  timeout 900 python -X utf8 -m tools.xrp_swing_lab --days "${DAYS:-10}" \
    --mode-geometry --min-conf 0 --sessions none "$@" --tag "$tag" \
    > "data/reports/xrp_lab_${tag}.log" 2>&1
  echo "exit=$?" >> "data/reports/xrp_lab_${tag}.log"
  grep -E "trades      |win rate|PF          |net PnL|fee share|trades/day|exits  " \
    "data/reports/xrp_lab_${tag}.log"
  sleep 3
}

# Target/stop ratio sweep at the fee-viable mode stop.
run h01_tp50_s30 --tp-r 0.50 --stop-mult 3.0 --min-rr 0.40 --slots 2
run h02_tp60_s30 --tp-r 0.60 --stop-mult 3.0 --min-rr 0.50 --slots 2
run h03_tp70_s30 --tp-r 0.70 --stop-mult 3.0 --min-rr 0.60 --slots 2
run h04_tp60_s35 --tp-r 0.60 --stop-mult 3.5 --min-rr 0.50 --slots 2

# Supply: which strategies actually confirm enough to trade.
run h05_adx_tp60 --tp-r 0.60 --stop-mult 3.0 --min-rr 0.50 --slots 2 \
  --strategies "ADX Pullback"
run h06_all_tp60 --tp-r 0.60 --stop-mult 3.0 --min-rr 0.50 --slots 2 \
  --strategies "Order Block,Breakout,Momentum,FVG,ADX Pullback,CHOCH,VWAP Reversion,MACD Momentum,Range,Donchian Breakout"
run h07_tp60_slots3 --tp-r 0.60 --stop-mult 3.0 --min-rr 0.50 --slots 3
run h08_tp55_s30 --tp-r 0.55 --stop-mult 3.0 --min-rr 0.45 --slots 2

echo "QUEUE2 DONE"
