#!/usr/bin/env bash
# XRP SWING geometry grid — 10 days, one config per process.
# Every line is a registered round: window, geometry, filters, legs.
set -u
cd "$(dirname "$0")/.." || exit 1
mkdir -p data/reports

run () {
  tag="$1"; shift
  echo "=== $tag : $* ==="
  timeout 900 python -X utf8 -m tools.xrp_swing_lab --days 10 "$@" --tag "$tag" \
    > "data/reports/xrp_lab_${tag}.log" 2>&1
  echo "exit=$?" >> "data/reports/xrp_lab_${tag}.log"
  tail -n 12 "data/reports/xrp_lab_${tag}.log"
}

# 1. reference: the frozen D8 cell (2.5R target, conf 80, session-gated)
run g01_baseline --tp-r 2.5 --min-conf 80 --slots 1 --sessions default \
  --strategies "Order Block,Momentum,Donchian Breakout"

# 2..6: sub-1R target family (win rate is set by the target/stop ratio)
run g02_tp70_s30 --tp-r 0.70 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none
run g03_tp60_s30 --tp-r 0.60 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none
run g04_tp85_s30 --tp-r 0.85 --stop-mult 3.0 --min-conf 0 --slots 2 --sessions none
run g05_tp70_s25 --tp-r 0.70 --stop-mult 2.5 --min-conf 0 --slots 2 --sessions none
run g06_tp70_c60 --tp-r 0.70 --stop-mult 3.0 --min-conf 60 --slots 2 --sessions none

echo "GRID DONE"
