#!/usr/bin/env bash
# XRPUSD SWING — out-of-sample validation of the shipped configuration
# (2026-11-03). The six-day sweep picked TP 0.60% / SL 1.60%; a six-day
# window is one sample, so this walks two NON-OVERLAPPING 30-day windows
# before anything is called live-ready.
#
# Config under test (the shipped defaults, no overrides beyond the guard):
#   TP 0.60%  SL 1.60%   stretch 2.0 ATR   ADX < 22
#   maker/maker, 100x cap, 10 lots until $5 then 40
set -u
PY=./.venv/Scripts/python.exe
OUT=data/reports/xrp_swing_validate30.log
: > "$OUT"

run () {
  local days=$1 off=$2 tag=$3
  echo "=== $tag  ${days}d offset ${off}d ===" | tee -a "$OUT"
  rm -f data/backtest_engine.lock
  PYTHONUNBUFFERED=1 timeout 1800 "$PY" -X utf8 tools/xrp_swing_sixday.py \
    "$days" "$off" 2>&1 \
    | sed -n '/--- ACCOUNT/,/--- TRADES/p' | tee -a "$OUT"
  echo "" | tee -a "$OUT"
}

# 30 days ending at the latest candle, then the 30 days before that.
run 30 0  recent30
run 30 30 prior30

echo "VALIDATE DONE" | tee -a "$OUT"
