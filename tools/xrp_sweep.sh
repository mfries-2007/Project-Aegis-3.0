#!/usr/bin/env bash
# Finish the $1 sizing measurement: build the trade cache once, then
# answer every sizing question from it.
set -u
PY=./.venv/Scripts/python.exe
CACHE=data/reports/xrp_trades_1h_400.json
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
  local pct=$1 label=$2
  rm -f data/backtest_engine.lock; sleep 2
  AEGIS_SIM_CACHE="$CACHE" AEGIS_SIM_RISK_PCT="$pct" PYTHONUNBUFFERED=1 \
    timeout 1500 "$PY" -X utf8 tools/xrp_compounding_sim.py 1h 400 0 \
    > "data/reports/xrp_risk_${label}.log" 2>&1
  echo "=== risk ${label} (exit=$?) ==="
  grep -E '^(sizing|trades|final balance|multiple|max drawdown|worst|ruined|fee share|ruin rate|reach|median|10th|90th)' \
    "data/reports/xrp_risk_${label}.log"
  echo
}

# First run builds the cache; the rest read it.
run ""     7   # sanity: ladder, writes cache
run "5"    5
run "10"   10
run "3"    3

echo "=== growth requirement table ==="
"$PY" -X utf8 tools/xrp_growth_requirement.py "$CACHE" \
  > data/reports/xrp_growth_requirement.log 2>&1
echo "table exit=$?"
cat data/reports/xrp_growth_requirement.log
echo "SWEEP DONE"
