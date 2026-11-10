#!/usr/bin/env bash
# Dead-man switch for every knob the sweep left "unchanged".
#
# Four dials at 1h/90d returned EXACTLY the base result (15 trades,
# +$0.4542): stretch 1.5, stretch 1.2, confirm 1, confidence 55. Two
# readings are possible -- the dial is not the binding gate, or the dial
# is not wired at all. The regime gate was the second case last week, so
# each is now driven to an EXTREME that must empty the book. If the trade
# count stays at 15, that knob does not reach the decision path.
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
    > "data/reports/xrp_1hk_${tag}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(trades =|win_rate|net_pnl|trades_per_day)" \
    "data/reports/xrp_1hk_${tag}.log"
  echo
}

# Baseline control: must reproduce 15 trades.
run control
# Must be 0 if stretch is wired (nothing is 10 ATR from VWAP).
run stretch10 AEGIS_XRP_SWING_MIN_STRETCH=10
# Must be ~0 if the RSI thresholds are wired (a buy needs RSI <= 1).
run rsi_only   AEGIS_XRP_SWING_RSI_BUY=1 AEGIS_XRP_SWING_RSI_SELL=99
# Must be 0 if the confidence floor is wired.
run conf99     AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING=99 AEGIS_SWING_GOOD_CONF=99 AEGIS_MIN_ENTRY_CONFIDENCE=99
# Must drop hard if confirmation is wired (5 bars of agreement).
run confirm5   AEGIS_REVERSION_CONFIRM_BARS=5
# The crashed cell, retried on a clear lock.
run breach005  AEGIS_XRP_SWING_MIN_BREACH=0.05

echo "1H KNOB LIVENESS DONE"
