#!/usr/bin/env bash
# The 40x path measured end to end over 90 days.
#
# Geometry: TP 0.40% / SL 1.20% (3:1, 75% arithmetic baseline) on 40x
# effective leverage, which is the only combination that can hold a 75%
# winrate and a <10% fee share at the same time.
#
# "End to end" means the ACCOUNT harness, not the signal ladder: the
# operator lot ladder (10 lots under $5, 40 after), $1 start, maker on
# both legs, and the liquidation guard all participate.
set -u
PY=./.venv/Scripts/python.exe
export AEGIS_XRP_SWING_TP_PCT=0.0040
export AEGIS_XRP_SWING_SL_PCT=0.0120
export AEGIS_XRP_SWING_GUARD_LEVERAGE=40
export AEGIS_TP_FLOOR_XRPUSD=0.0016
export AEGIS_BACKTEST_ENTRY_LEG=rest
export AEGIS_BACKTEST_EXIT_LEG=rest

run () {
  local res=$1 regimes=$2 tag=$3
  echo "=== $tag  $res 90d  regimes=${regimes} ==="
  rm -f data/backtest_engine.lock
  AEGIS_XRP_SWING_RESOLUTION="$res" \
  AEGIS_XRP_SWING_REGIMES="$regimes" \
  PYTHONUNBUFFERED=1 timeout 2400 "$PY" -X utf8 tools/xrp_swing_sixday.py 90 0 \
    > "data/reports/xrp_90d_${tag}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(in 90d|trades =|win_rate|gross_pnl|total_fees|net_pnl|final_balance|fee_share_of_gross|trades_per_day|avg_net_per_trade|lots_used|target_met|lots needed)" \
    "data/reports/xrp_90d_${tag}.log"
  echo
}

run 15m all        a_15m_ungated
run 15m compressed b_15m_gated
run 1h  all        c_1h_ungated
run 1h  compressed d_1h_gated

echo "90D E2E DONE"
