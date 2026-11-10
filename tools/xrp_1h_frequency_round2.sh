#!/usr/bin/env bash
# Round 2: combine the dials that MOVED something in round 1.
#
# Round 1 (1h/90d, all regimes, 0.40%/1.20%):
#   base        15 tr  93.33%  +0.4542  fee 13.15%
#   ADX 28      19 tr  89.47%  +0.4505  fee 16.26%
#   ADX 35      23 tr  86.96%  +0.4248  fee 20.59%
#   RSI 40/60   20 tr  95.00%  +0.6891  fee 12.11%   <-- best single dial
#   stretch, confirm, confidence floor: no effect (proven live but not
#   binding; confirm5 is a separate dead-path finding)
#
# So the search is RSI x ADX, plus an attempt to wake Range Fade, which
# contributes NOTHING at 1h (all 15 base trades are VWAP).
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

run () {
  local tag=$1; shift
  echo "=== $tag ==="
  rm -f data/backtest_engine.lock
  sleep 2
  env "$@" PYTHONUNBUFFERED=1 timeout 900 "$PY" -X utf8 \
    tools/xrp_swing_sixday.py 90 0 \
    > "data/reports/xrp_1hr2_${tag}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(trades =|win_rate|net_pnl|fee_share_of_gross|trades_per_day)" \
    "data/reports/xrp_1hr2_${tag}.log"
  echo
}

run rsi45_55        AEGIS_XRP_SWING_RSI_BUY=45 AEGIS_XRP_SWING_RSI_SELL=55
run rsi40_60_adx28  AEGIS_XRP_SWING_RSI_BUY=40 AEGIS_XRP_SWING_RSI_SELL=60 AEGIS_XRP_SWING_MAX_ADX=28
run rsi40_60_adx35  AEGIS_XRP_SWING_RSI_BUY=40 AEGIS_XRP_SWING_RSI_SELL=60 AEGIS_XRP_SWING_MAX_ADX=35
run rsi42_58_adx30  AEGIS_XRP_SWING_RSI_BUY=42 AEGIS_XRP_SWING_RSI_SELL=58 AEGIS_XRP_SWING_MAX_ADX=30
run wake_range      AEGIS_XRP_SWING_RSI_BUY=40 AEGIS_XRP_SWING_RSI_SELL=60 AEGIS_XRP_SWING_MIN_BREACH=0.0 AEGIS_XRP_SWING_MAX_ADX=30

echo "1H FREQUENCY ROUND2 DONE"
