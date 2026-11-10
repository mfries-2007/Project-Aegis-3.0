#!/usr/bin/env bash
# The three questions from the 2026-11-03 brief, one job.
#
#   1. per-regime winrate vs baseline   (all cells report it)
#   2. timeframe: 15m vs 1h vs 4h
#   3. the 40x path  TP 0.40% / SL 1.20%
#
# 0.40%/1.20% is the ONLY geometry that can satisfy a 75% winrate and a
# 10% fee share at once (see docs/XRP_SWING_BOOK_2026_11_03.md §3), and
# it needs an effective ~40x so the 1.20% stop is not past liquidation.
set -u
PY=./.venv/Scripts/python.exe

run () {
  local res=$1 days=$2 tag=$3
  echo "=== $tag  $res ${days}d ==="
  rm -f data/backtest_engine.lock
  PYTHONUNBUFFERED=1 timeout 3000 "$PY" -X utf8 tools/xrp_regime_lab.py \
    "$res" "$days" 0.0040 0.0120 40 \
    > "data/reports/xrp_regime_${tag}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(bars|ATR|->|baseline|trades) |^  (all|compressed|normal|expanded|unknown|gated book|rejected book)" \
    "data/reports/xrp_regime_${tag}.log"
  echo
}

run 15m 60  a_15m_60d
run 1h  300 b_1h_300d
run 4h  600 c_4h_600d

echo "REGIME RUNS DONE"
