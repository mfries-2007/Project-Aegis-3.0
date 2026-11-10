#!/usr/bin/env bash
# XRPUSD SWING — the constraint frontier (2026-11-03, corrected 2026-11-03).
#
# CORRECTION. The first version of this sweep set
# AEGIS_XRP_SWING_TP_PCT / _SL_PCT, which are the STRATEGY's structural
# levels. In SWING the engine does not honour those: it derives exits
# from decision/risk/swing_geometry.py. Three cells came back
# byte-identical (11 trades, 27.27%, same PnL) because the target never
# reached the position -- the sweep re-measured one fixed book four
# times.
#
# The knobs that actually move the geometry are:
#     AEGIS_SWING_TP_R_<SYMBOL>          target / stop ratio
#     AEGIS_SWING_STOP_ATR_MULT_<SYMBOL>  stop as a multiple of ATR
# Verified by tools/_exit_audit.py: TP_R 0.33 / ATR 1.3 produced
# 0.54-0.64% stops with 0.18-0.21% targets, and TP_R 2.5 produced the
# 1.2-2.5% targets the default book trades.
#
# The frontier this maps, at XRP 15m ATR ~0.35%:
#   TP_R   winrate baseline   fee share of target
#   0.33      75.2%               22.6%
#   0.50      66.7%               15.0%
#   0.87      53.5%                8.6%
#
# A genuine edge would sit ABOVE its row's baseline. Every measured cell
# sat on or below it -- see docs/XRP_SWING_BOOK_2026_11_03.md.
set -u
PY=./.venv/Scripts/python.exe
OUT=data/reports/xrp_swing_frontier.log
DAYS=${1:-30}
: > "$OUT"

run () {
  local tp_r=$1 atr=$2 tag=$3
  echo "=== $tag TP_R=$tp_r STOP_ATR=$atr ===" | tee -a "$OUT"
  rm -f data/backtest_engine.lock
  AEGIS_SWING_TP_R_XRPUSD="$tp_r" \
  AEGIS_SWING_STOP_ATR_MULT_XRPUSD="$atr" \
  AEGIS_XRP_SWING_RESOLUTION=15m \
  AEGIS_XRP_SWING_MIN_STRETCH=1.5 \
  AEGIS_XRP_SWING_MAX_ADX=25 \
  PYTHONUNBUFFERED=1 timeout 2400 "$PY" -X utf8 tools/xrp_swing_sixday.py "$DAYS" 0 \
    2>&1 | sed -n '/--- ACCOUNT/,/--- TRADES/p' | tee -a "$OUT"
  echo "" | tee -a "$OUT"
}

#  TP_R  stop-ATR   baseline winrate
run 0.33  1.3  g_a_033        #  75.2%  -- the 75% bar, fee-heavy
run 0.50  1.3  g_b_050        #  66.7%
run 0.87  1.3  g_c_087        #  53.5%  -- fee-clean, low winrate

echo "FRONTIER DONE" | tee -a "$OUT"
