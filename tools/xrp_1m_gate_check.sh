#!/usr/bin/env bash
# The gate at the LIVE resolution.
#
# Everything measured so far is 15m/1h, but the app's analysis path
# defaults to 1m bars (app/services/analysis_service.py: timeframe="1m"),
# so a gate that only works on 15m is not deployable. Same window, 1m
# bars, gated vs ungated, identical geometry.
set -u
PY=./.venv/Scripts/python.exe
export AEGIS_XRP_SWING_TP_PCT=0.0040
export AEGIS_XRP_SWING_SL_PCT=0.0120
export AEGIS_XRP_SWING_GUARD_LEVERAGE=12
export AEGIS_TP_FLOOR_XRPUSD=0.0016
export AEGIS_BACKTEST_ENTRY_LEG=rest
export AEGIS_BACKTEST_EXIT_LEG=rest
export AEGIS_XRP_SWING_RESOLUTION=1m

run () {
  local regimes=$1 tag=$2
  echo "=== $tag  1m 20d  regimes=${regimes} ==="
  rm -f data/backtest_engine.lock
  AEGIS_XRP_SWING_REGIMES="$regimes" \
  PYTHONUNBUFFERED=1 timeout 1500 "$PY" -X utf8 tools/xrp_swing_sixday.py 20 0 \
    > "data/reports/xrp_1m_${tag}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(in 20d|trades =|win_rate|gross_pnl|total_fees|net_pnl|final_balance|fee_share_of_gross|trades_per_day|lots_used|target_met)" \
    "data/reports/xrp_1m_${tag}.log"
  echo
}

run all        ungated
run compressed gated

echo "1M GATE CHECK DONE"
