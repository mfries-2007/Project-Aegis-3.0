#!/usr/bin/env bash
# Out-of-sample check for the frequency candidate.
#
# Candidate: RSI 40/60 + ADX 28, 1h, all regimes, 0.40%/1.20%, guard 12.
# In-sample (last 90 days): 25 trades, 88.00% WR, +$0.5097, fee 18.97%.
#
# A dial chosen on one window must be shown on windows it never saw, and
# against the untouched baseline on those same windows -- otherwise "more
# trades" may just be a different month.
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
  local tag=$1 days=$2 offset=$3; shift 3
  echo "=== $tag  ${days}d offset ${offset} ==="
  rm -f data/backtest_engine.lock
  sleep 2
  env "$@" PYTHONUNBUFFERED=1 timeout 1200 "$PY" -X utf8 \
    tools/xrp_swing_sixday.py "$days" "$offset" \
    > "data/reports/xrp_1hv_${tag}.log" 2>&1
  echo "  exit=$?"
  grep -E "^(trades =|win_rate|net_pnl|fee_share_of_gross|trades_per_day)" \
    "data/reports/xrp_1hv_${tag}.log"
  echo
}

CAND="AEGIS_XRP_SWING_RSI_BUY=40 AEGIS_XRP_SWING_RSI_SELL=60 AEGIS_XRP_SWING_MAX_ADX=28"

# Same window as the selection (control).
run cand_90d     90 0   $CAND
# Unseen windows.
run cand_off90   90 90  $CAND
run cand_off180  90 180 $CAND
# The baseline on the same unseen windows, so the comparison is fair.
run base_off90   90 90
run base_off180  90 180
# Long window: the whole 1h archive.
run cand_300d    300 0 $CAND
run base_300d    300 0

echo "1H FREQ VALIDATION DONE"
