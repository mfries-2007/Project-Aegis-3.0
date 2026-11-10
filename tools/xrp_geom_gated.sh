#!/usr/bin/env bash
# Fee-share sweep on the GATED 15m book.
#
# The gate is now live (86.67% WR vs 74.29% ungated), so the remaining
# miss is fee share 21.47% of gross. Fees are a fixed 0.04% round trip,
# so the only lever is a wider target: same 3:1 shape, more gross per
# win for the same fee.
#
# Guard leverage is the AFFECTIVE leverage the position is sized at:
# 10 lots x 1 XRP x ~$1.25 = $12.52 notional on a $1 account ~ 12.5x,
# so stops up to ~4% are genuinely inside liquidation. 12 is used so the
# wider geometries are not refused for the wrong reason.
set -u
PY=./.venv/Scripts/python.exe
export AEGIS_XRP_SWING_GUARD_LEVERAGE=12
export AEGIS_TP_FLOOR_XRPUSD=0.0016
export AEGIS_BACKTEST_ENTRY_LEG=rest
export AEGIS_BACKTEST_EXIT_LEG=rest
export AEGIS_XRP_SWING_REGIMES=compressed
export AEGIS_XRP_SWING_RESOLUTION=15m

run () {
  local tp=$1 sl=$2 tag=$3
  echo "=== $tag  TP $tp / SL $sl ==="
  rm -f data/backtest_engine.lock
  AEGIS_XRP_SWING_TP_PCT="$tp" AEGIS_XRP_SWING_SL_PCT="$sl" \
  PYTHONUNBUFFERED=1 timeout 900 "$PY" -X utf8 tools/xrp_swing_sixday.py 90 0 \
    > "data/reports/xrp_geom_${tag}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(trades =|win_rate|gross_pnl|total_fees|net_pnl|final_balance|fee_share_of_gross|trades_per_day|lots_used|target_met|lots needed)" \
    "data/reports/xrp_geom_${tag}.log"
  echo
}

run 0.0050 0.0150 tp50_sl150
run 0.0060 0.0180 tp60_sl180
run 0.0075 0.0225 tp75_sl225

echo "GEOM GATED DONE"
