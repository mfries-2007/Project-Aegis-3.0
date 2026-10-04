#!/usr/bin/env bash
# A/B the short-side kill switch from MEASURED money.
# Baseline = shorts allowed. Treatment = AEGIS_DISABLE_SHORT_SIDE=1.
# Sequential: one leg resident at a time (2.59 GB free; parallel OOMs).
set -u
cd "$(dirname "$0")/.."
for SYM in "$@"; do
  echo "################ $SYM BASELINE (shorts ON) ################"
  python -X utf8 -m tools.run_round_legs --symbol "$SYM" --mode SWING \
      --out "data/backtests/ab_${SYM}_shortsON.json" 2>&1 | tail -20
  echo "################ $SYM TREATMENT (SHORT SIDE KILLED) ################"
  AEGIS_DISABLE_SHORT_SIDE=1 python -X utf8 -m tools.run_round_legs \
      --symbol "$SYM" --mode SWING \
      --out "data/backtests/ab_${SYM}_shortsOFF.json" 2>&1 | tail -20
done
echo "AB_COMPLETE"
