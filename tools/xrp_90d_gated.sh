#!/usr/bin/env bash
# Gated re-run: the regime gate is now actually produced by
# indicators/series_engine.py (it was emitting nothing before, so every
# "gated" cell was secretly ungated).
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

run 1h  compressed g_1h_gated
run 15m compressed g_15m_gated

echo "GATED RERUN DONE"
