#!/usr/bin/env bash
# Second frontier pass: widen the stop so the target distance grows and the
# fixed 0.118% round-trip fee becomes a smaller share of each target, while
# keeping the target multiple inside the band where the edge survives.
set -u
run () {
  tp=$1; st=$2; floor=$3; tag=$4
  echo "=== $tag TP=$tp STOP_ATR=$st FLOOR=$floor ==="
  AEGIS_SWING_TP_R_XRPUSD=$tp \
  AEGIS_SWING_STOP_ATR_MULT_XRPUSD=$st \
  AEGIS_REVERSION_MIN_SCORE=$floor \
  AEGIS_MIN_RR=0.2 \
    ./.venv/Scripts/python.exe -X utf8 tools/xrp_swing_reversion_10d.py 10 \
    > "data/reports/xrp_rev_frontier2_${tag}.log" 2>&1
  grep -E "^(total_trades|win_rate|profit_factor|fee_share_of_move|total_pnl|average_r|skipped) =" \
    "data/reports/xrp_rev_frontier2_${tag}.log"
}

run 0.33 7.2 45 e_tp33_st72
run 0.40 7.2 45 f_tp40_st72
run 0.33 8.5 45 g_tp33_st85
echo "FRONTIER2 DONE"
