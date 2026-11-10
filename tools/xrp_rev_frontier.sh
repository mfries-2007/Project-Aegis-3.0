#!/usr/bin/env bash
# Winrate/expectancy frontier for the XRP SWING reversion campaign (2026-11-02).
#
# Two levers only, both measured on the same 10-day 1m window:
#   * target geometry  (TP_R x stop-ATR mult)   -> sets the random-walk
#     winrate baseline stop/(TP+stop) and the fee share of each target
#   * reversion score floor                      -> sets the entry quality
#
# Fee arithmetic for this cell (measured, not assumed):
#   round trip 0.118% of notional, ATR15m 0.260% of price,
#   fee wall floors both stop and target at 0.472% of price.
# So a 1R stop clamped to the wall is ~1.3%, the fee is ~9% of 1R, and the
# target must clear the wall before it can beat the fee at all.
set -u
run () {
  tp=$1; st=$2; floor=$3; tag=$4
  echo "=== $tag TP=$tp STOP_ATR=$st FLOOR=$floor ==="
  AEGIS_SWING_TP_R_XRPUSD=$tp \
  AEGIS_SWING_STOP_ATR_MULT_XRPUSD=$st \
  AEGIS_REVERSION_MIN_SCORE=$floor \
  AEGIS_MIN_RR=0.2 \
    ./.venv/Scripts/python.exe -X utf8 tools/xrp_swing_reversion_10d.py 10 \
    > "data/reports/xrp_rev_frontier_${tag}.log" 2>&1
  grep -E "^(total_trades|win_rate|profit_factor|fee_share_of_move|total_pnl|average_r|skipped) =" \
    "data/reports/xrp_rev_frontier_${tag}.log"
}

run 0.5 6.0 45 a_tp50_f45
run 0.5 6.0 60 b_tp50_f60
run 0.33 6.0 60 c_tp33_f60
run 1.0 6.0 60 d_tp100_f60
echo "FRONTIER DONE"
