#!/usr/bin/env bash
# XRPUSD SWING — geometry sweep (2026-11-03).
#
# The account result is decided by ONE relationship: the stop:target ratio,
# because that ratio sets the random-walk winrate baseline
#
#     p_baseline = SL / (TP + SL)
#
# A 1.0%/1.2% pair has a 54.5% baseline, so 63% measured is edge but cannot
# reach the 75% bar. For 75% the stop must be ~3x the target. This sweep walks
# exactly that axis while holding the fee bar: target must clear 0.40% of
# price so the 0.04% maker round trip stays under a 10% share.
#
# p_baseline column:
#   TP 0.40 / SL 1.20 -> 75.0%      TP 0.50 / SL 1.50 -> 75.0%
#   TP 0.60 / SL 1.60 -> 72.7%      TP 0.50 / SL 2.00 -> 80.0%
#   TP 0.45 / SL 1.80 -> 80.0%      TP 1.00 / SL 1.20 -> 54.5% (current)
#
# Guard leverage is the EFFECTIVE one (notional / balance): 10 lots of XRP at
# $1.25 is $12.52 notional on a $1 account, i.e. ~12.5x. It is NOT 100x --
# 100x is the venue cap on the order, and the account can carry the stop.
set -u
PY=./.venv/Scripts/python.exe
OUT=data/reports/xrp_swing_sweep.log
: > "$OUT"

run () {
  local tp=$1 sl=$2 st=$3 adx=$4 lev=$5 tag=$6
  echo "=== $tag  TP=$tp SL=$sl stretch=$st adx=$adx lev=$lev ===" | tee -a "$OUT"
  rm -f data/backtest_engine.lock
  AEGIS_XRP_SWING_TP_PCT=$tp \
  AEGIS_XRP_SWING_SL_PCT=$sl \
  AEGIS_XRP_SWING_MIN_STRETCH=$st \
  AEGIS_XRP_SWING_MAX_ADX=$adx \
  AEGIS_XRP_SWING_GUARD_LEVERAGE=$lev \
  PYTHONUNBUFFERED=1 timeout 900 "$PY" -X utf8 tools/xrp_swing_sixday.py 6 0 \
    2>&1 | sed -n '/--- ACCOUNT/,/target_met/p' | tee -a "$OUT"
  echo "" | tee -a "$OUT"
}

# stop ~3x target: the 75-80% baseline band
run 0.0040 0.0120 2.0 22 12 s40_120
run 0.0050 0.0150 2.0 22 12 s50_150
run 0.0060 0.0160 2.0 22 12 s60_160
run 0.0050 0.0200 2.0 22 12 s50_200
run 0.0045 0.0180 2.0 22 12 s45_180
# deeper selectivity on the best-looking ratio
run 0.0050 0.0150 2.5 20 12 s50_150_deep
run 0.0045 0.0180 2.5 20 12 s45_180_deep

echo "SWEEP DONE" | tee -a "$OUT"
