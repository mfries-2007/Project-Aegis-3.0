#!/usr/bin/env bash
# XRPUSD SWING — 30-DAY geometry/selectivity sweep (2026-11-03).
#
# Why this exists: the six-day sweep picked TP 0.60% / SL 1.60% at 86.2%
# winrate, and the SAME configuration measured 67.86% over the following
# 30 days and lost money (balance $1 -> $0.05). Six days was one sample
# and a favourable one. Nothing below is judged on six days again; every
# candidate here is judged on a month.
#
# Break-even winrate for a fixed TP/SL pair is  SL / (TP + SL):
#
#   TP 0.60 / SL 1.60  -> 72.7%   (the config that failed OOS)
#   TP 0.60 / SL 1.20  -> 66.7%
#   TP 1.00 / SL 1.20  -> 54.5%
#
# A configuration is only interesting if it beats its OWN break-even by a
# margin AND clears the 75% operator bar. Two axes are traded off against
# each other here: geometry (what the odds are) and selectivity (how often
# the book is allowed to trade).
set -u
PY=./.venv/Scripts/python.exe
OUT=data/reports/xrp_swing_30d_sweep.log
: > "$OUT"

run () {
  local tp=$1 sl=$2 st=$3 adx=$4 tag=$5
  echo "=== $tag  TP=$tp SL=$sl stretch=$st adx=$adx ===" | tee -a "$OUT"
  rm -f data/backtest_engine.lock
  AEGIS_XRP_SWING_TP_PCT=$tp \
  AEGIS_XRP_SWING_SL_PCT=$sl \
  AEGIS_XRP_SWING_MIN_STRETCH=$st \
  AEGIS_XRP_SWING_MAX_ADX=$adx \
  PYTHONUNBUFFERED=1 timeout 2400 "$PY" -X utf8 tools/xrp_swing_sixday.py 30 0 \
    2>&1 | sed -n '/--- ACCOUNT/,/--- TRADES/p' | tee -a "$OUT"
  echo "" | tee -a "$OUT"
}

# Axis 1: a payoff ratio of 2:1 instead of 2.67:1 on the same signals.
run 0.0060 0.0120 2.0 22 a_tp60_sl120
# Axis 2: keep the failed geometry but demand a much deeper stretch and a
# flatter tape, to see whether selectivity alone rescues it.
run 0.0060 0.0160 3.0 18 b_tp60_sl160_deep
# Axis 3: the pre-campaign geometry, measured on a month for the first time.
run 0.0100 0.0120 2.0 22 c_tp100_sl120

echo "30D SWEEP DONE" | tee -a "$OUT"
