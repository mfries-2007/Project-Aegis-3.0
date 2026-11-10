#!/usr/bin/env bash
# RSI 40/60 ALONE (no ADX change): in-sample 20 trades, 95.00% WR,
# +$0.6891, fee share 12.11%. That is fewer trades than the RSI+ADX28
# candidate (25) but clears the <20% fee bar with room, and a higher
# winrate is itself a lower fee share, so it may be the better ship.
set -u
PY=./.venv/Scripts/python.exe
export AEGIS_XRP_SWING_TP_PCT=0.0040
export AEGIS_XRP_SWING_SL_PCT=0.0120
export AEGIS_XRP_SWING_GUARD_LEVERAGE=12
export AEGIS_TP_FLOOR_XRPUSD=0.0016
export AEGIS_BACKTEST_ENTRY_LEG=rest
export AEGIS_BACKTEST_EXIT_LEG=rest
export AEGIS_XRP_SWING_RESOLUTION=1h
export AEGIS_XRP_SWING_REGIMES=all
export AEGIS_HTF_MULT_A=4
export AEGIS_HTF_MULT_B=16
export AEGIS_XRP_SWING_RSI_BUY=40
export AEGIS_XRP_SWING_RSI_SELL=60
run () {
  local tag=$1 days=$2 offset=$3
  echo "=== $tag  ${days}d offset ${offset} ==="
  rm -f data/backtest_engine.lock; sleep 2
  PYTHONUNBUFFERED=1 timeout 1200 "$PY" -X utf8 tools/xrp_swing_sixday.py "$days" "$offset" \
    > "data/reports/xrp_1hrv_${tag}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(trades =|win_rate|net_pnl|fee_share_of_gross|trades_per_day)" "data/reports/xrp_1hrv_${tag}.log"
  echo
}
run rsi_off90  90 90
run rsi_off180 90 180
run rsi_300d   300 0
echo "1H RSI VALIDATION DONE"
