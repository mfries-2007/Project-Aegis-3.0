#!/usr/bin/env bash
# Validate the 15m book over the FULL backfilled archive (415 days).
set -u
PY=./.venv/Scripts/python.exe
export AEGIS_XRP_SWING_RESOLUTION=15m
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
rm -f data/backtest_engine.lock; sleep 2
AEGIS_SIM_CACHE=data/reports/xrp_trades_15m_415.json PYTHONUNBUFFERED=1 \
  timeout 3600 "$PY" -X utf8 tools/xrp_compounding_sim.py 15m 415 0 \
  > data/reports/xrp_15m_415d.log 2>&1
echo "15m year exit=$?"
tail -40 data/reports/xrp_15m_415d.log
echo "15M YEAR DONE"
