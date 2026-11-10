#!/usr/bin/env bash
# 1h 90d, 0.40%/1.20% -- the cell that measured 93.33% winrate / +$0.454
# on 15 trades. Target: MORE TRADES at the same winrate.
#
# Every axis is a now-measured knob, varied one at a time against the
# same window so the effect of each is attributable:
#
#   AEGIS_XRP_SWING_MAX_ADX      22   tape ceiling (fade only flat tape)
#   AEGIS_XRP_SWING_MIN_STRETCH  2.0  VWAP distance in ATR
#   AEGIS_XRP_SWING_MIN_BREACH   0.10 Bollinger breach in ATR
#   AEGIS_XRP_SWING_RSI_BUY/SELL 35/65 exhaustion
#   AEGIS_REVERSION_CONFIRM_BARS 2    bars of confirmation
#   AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING  60
#   AEGIS_XRP_SWING_REGIMES      all  compressed/normal/expanded
#
# regimes=all is the 93% cell: the volatility gate RAISES winrate but
# cuts the count from 15 to 5 on this window, so frequency work here
# starts from the ungated book.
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
# Live context shape: 1h analysis confirms on 4h/16h-equivalent frames.
export AEGIS_HTF_MULT_A=4
export AEGIS_HTF_MULT_B=16

run () {
  local tag=$1; shift
  echo "=== $tag ==="
  rm -f data/backtest_engine.lock
  env "$@" PYTHONUNBUFFERED=1 timeout 900 "$PY" -X utf8 \
    tools/xrp_swing_sixday.py 90 0 \
    > "data/reports/xrp_1hf_${tag}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(trades =|win_rate|net_pnl|fee_share_of_gross|trades_per_day|final_balance)" \
    "data/reports/xrp_1hf_${tag}.log"
  echo
}

run base
run adx28    AEGIS_XRP_SWING_MAX_ADX=28
run adx35    AEGIS_XRP_SWING_MAX_ADX=35
run stretch15 AEGIS_XRP_SWING_MIN_STRETCH=1.5
run stretch12 AEGIS_XRP_SWING_MIN_STRETCH=1.2
run breach005 AEGIS_XRP_SWING_MIN_BREACH=0.05
run rsi40_60  AEGIS_XRP_SWING_RSI_BUY=40 AEGIS_XRP_SWING_RSI_SELL=60
run confirm1  AEGIS_REVERSION_CONFIRM_BARS=1
run conf55    AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING=55 AEGIS_SWING_GOOD_CONF=55
run reg_cn    AEGIS_XRP_SWING_REGIMES=compressed,normal

echo "1H FREQUENCY SWEEP DONE"
