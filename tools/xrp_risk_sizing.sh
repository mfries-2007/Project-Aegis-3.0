#!/usr/bin/env bash
# Is the ruin rate caused by the EDGE or by the LOT LADDER?
#
# Same trades, same window, same everything -- only the sizing differs.
# The operator ladder risks ~15% of a $1 account per stop; risk-based
# sizing asks for a fixed fraction instead.
set -u
PY=./.venv/Scripts/python.exe
export AEGIS_XRP_SWING_RESOLUTION=1h
export AEGIS_XRP_SWING_TP_PCT=0.0040
export AEGIS_XRP_SWING_SL_PCT=0.0120
export AEGIS_XRP_SWING_GUARD_LEVERAGE=12
export AEGIS_TP_FLOOR_XRPUSD=0.0016
export AEGIS_XRP_SWING_REGIMES=all
export AEGIS_XRP_SWING_MAX_ADX=28
export AEGIS_XRP_SWING_RSI_BUY=40
export AEGIS_XRP_SWING_RSI_SELL=60
export AEGIS_HTF_MULT_A=4
export AEGIS_HTF_MULT_B=16

run () {
  local pct=$1
  echo "=== risk ${pct}% ==="
  rm -f data/backtest_engine.lock; sleep 2
  AEGIS_SIM_RISK_PCT="$pct" PYTHONUNBUFFERED=1 timeout 1200 \
    "$PY" -X utf8 tools/xrp_compounding_sim.py 1h 400 0 \
    > "data/reports/xrp_risk_${pct}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(sizing|trades taken|final balance|multiple|max drawdown|worst losing|ruined|fee share|ruin rate|reach \\$5|median final|10th percentile|90th percentile|median max|90th pct)" \
    "data/reports/xrp_risk_${pct}.log"
  echo
}
run 2
run 5
run 10
echo "RISK SIZING DONE"
