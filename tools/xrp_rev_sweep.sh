#!/usr/bin/env bash
# Geometry sweep for the XRP SWING reversion round (2026-11-02).
set -u
for cfg in "1.2 2.5" "1.5 3.0" "2.0 3.5" "1.5 4.0"; do
  set -- $cfg
  tp=$1; st=$2
  echo "=== TP $tp STOP_ATR $st ==="
  AEGIS_SWING_TP_R_XRPUSD=$tp AEGIS_SWING_STOP_ATR_MULT_XRPUSD=$st \
    ./.venv/Scripts/python.exe -X utf8 tools/xrp_swing_reversion_10d.py 10 \
    > "data/reports/xrp_rev_10d_tp${tp}_st${st}.log" 2>&1
  grep -E "^(total_trades|win_rate|profit_factor|fee_share_of_move|total_pnl|average_r) =" \
    "data/reports/xrp_rev_10d_tp${tp}_st${st}.log"
done
echo "SWEEP DONE"
