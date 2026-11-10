#!/usr/bin/env bash
# XRPUSD SWING on 15m — the timeframe the mode is actually named for
# (2026-11-03).
#
# The 1m campaign is settled and negative: TP 0.60% / SL 1.60% measured
# 67.86% and 69.00% on two non-overlapping 30-day windows against a 72.7%
# break-even, losing ~95% of the account in each. A 0.60% target on a 1m
# series with ~0.05% ATR is a 12-ATR move decided by microstructure, which
# is not a SWING thesis.
#
# On 15m the same price distances are a different trade: XRP 15m ATR is
# ~0.26%, so 0.60% is ~2.3 ATR and 1.60% is ~6 ATR. These are the guesses
# under test, judged on 30 days (2,880 bars) so a month of regime is in
# every number.
set -u
PY=./.venv/Scripts/python.exe
OUT=data/reports/xrp_swing_15m_sweep.log
: > "$OUT"

run () {
  local tp=$1 sl=$2 st=$3 adx=$4 tag=$5
  echo "=== $tag  15m  TP=$tp SL=$sl stretch=$st adx=$adx ===" | tee -a "$OUT"
  rm -f data/backtest_engine.lock
  AEGIS_XRP_SWING_RESOLUTION=15m \
  AEGIS_XRP_SWING_TP_PCT=$tp \
  AEGIS_XRP_SWING_SL_PCT=$sl \
  AEGIS_XRP_SWING_MIN_STRETCH=$st \
  AEGIS_XRP_SWING_MAX_ADX=$adx \
  PYTHONUNBUFFERED=1 timeout 1500 "$PY" -X utf8 tools/xrp_swing_sixday.py 30 0 \
    2>&1 | sed -n '/--- ACCOUNT/,/--- TRADES/p' | tee -a "$OUT"
  echo "" | tee -a "$OUT"
}

# Break-even winrate = SL / (TP + SL):
#   0.60/0.90 -> 60.0%   0.60/1.20 -> 66.7%   1.20/1.80 -> 60.0%
#   1.50/2.25 -> 60.0%   2.00/3.00 -> 60.0%
run 0.0060 0.0090 2.0 22 a_060_090
run 0.0060 0.0120 2.0 22 b_060_120
run 0.0120 0.0180 2.0 22 c_120_180
run 0.0150 0.0225 1.5 25 d_150_225
run 0.0200 0.0300 1.5 25 e_200_300

echo "15M SWEEP DONE" | tee -a "$OUT"
