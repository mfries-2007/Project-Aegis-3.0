#!/bin/bash
# Parity check (2026-10-27): after wiring AEGIS_MIN_ENTRY_CONFIDENCE
# into the LIVE seam (decision/automation_payload.py), prove the
# BACKTEST is unchanged by re-running the frozen XRP D8 harness and
# comparing every bar against the registered D8 row in
# docs/XRP_SWING_PROCEDURE_2026_10_25.md.
# Waits for the machine engine lock (nightly sweep holds it), because
# two engines on this box is ~3x slower for both.
cd "$(dirname "$0")/../.." || exit 1
LOG="data/reports/xrp_dev_parity_check_2026_10_27.log"
echo "[waiter] $(date -u +%FT%TZ) waiting for the engine lock..." >> "$LOG"
for i in $(seq 1 240); do
  if python -X utf8 -m core.engine_lock status >/dev/null 2>&1; then
    # status exits 0 always; check the lock holder instead
    holder=$(python -X utf8 - <<'PY'
import json, pathlib
p = pathlib.Path("data/backtest_engine.lock")
print(json.loads(p.read_text()).get("pid", "") if p.exists() else "")
PY
)
    if [ -z "$holder" ]; then
      echo "[waiter] lock free at $(date -u +%FT%TZ); launching harness" >> "$LOG"
      env AEGIS_MIN_ENTRY_CONFIDENCE=80 \
          AEGIS_BACKTEST_ENTRY_LEG=rest \
          AEGIS_MAKER_FILL_PROBABILITY=1.0 \
          AEGIS_TP_EXIT_LEG=maker \
          AEGIS_SL_EXIT_LEG=maker \
          AEGIS_MAX_RISK_PER_TRADE=0.005 \
          AEGIS_SESSION_ALLOWLIST=LONDON,LONDON_NEWYORK,NEWYORK,AFTER_HOURS \
          python -X utf8 -m tools.xrp_dev_harness >> "$LOG" 2>&1
      echo "[waiter] harness exit=$? at $(date -u +%FT%TZ)" >> "$LOG"
      exit 0
    fi
  fi
  sleep 15
done
echo "[waiter] gave up: engine lock held the whole time" >> "$LOG"
exit 3
