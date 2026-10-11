"""WS1 day-2: verdict/confirmation attribution on the 4 positive cells.

Runs the EXACT payload chain the demo loop consumes
(AnalysisService.analyze on the full archive -> decision ->
trade_candidate -> automation_decision), one decision per cell, and
prints the binding stage: candidate.valid + reasons, verdict,
confirmations {trigger, volume, mtf}, execution_ready, payload ready.

The demo loop repeats this every cycle; the ledger accumulates the
time series. This tool snapshots the current tick per cell.
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from decision.automation_payload import automation_decision  # noqa: E402
from decision.collection_mode import active  # noqa: E402
from app.services.analysis_service import AnalysisService  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402

CELLS = (
    ("SOLUSD", "SCALP"),
    ("DOGEUSD", "SWING"),
    ("BTCUSD", "SWING"),
    ("ETHUSD", "SWING"),
)


def snapshot(svc, candles, symbol, trade_mode, balance):
    higher = {}
    for resolution in ("5m", "15m"):
        rows = CandleService().load(symbol=symbol, resolution=resolution)
        higher[resolution] = (
            svc.timeframe_summary(rows, resolution, symbol) if rows else None
        )
    result = svc.analyze(
        candles,
        balance=balance,
        position=None,
        timeframe="1m",
        symbol=symbol,
        higher_timeframes=higher,
        trade_mode=trade_mode,
    )
    decision = result.get("decision") or {}
    cand = decision.get("trade_candidate") or {}
    price = result.get("price") or 0
    try:
        payload = automation_decision(
            result.get("analysis") or {}, decision, cand, price)
    except Exception as exc:  # noqa: BLE001
        return {"payload_error": repr(exc)[:160]}
    return {
        "cand_valid": cand.get("valid"),
        "cand_reasons": (cand.get("reasons") or [])[:4],
        "verdict": cand.get("verdict"),
        "confirmations": cand.get("confirmations"),
        "cand_ready": cand.get("execution_ready"),
        "payload_ready": bool(payload.get("execution_ready")),
        "payload_side": payload.get("side"),
        "payload_strategy": payload.get("strategy"),
        "payload_conf": payload.get("confidence"),
        "decision_conf": decision.get("confidence"),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--balance", type=float, default=None)
    ap.add_argument("--candles", type=int, default=400)
    args = ap.parse_args()

    svc = AnalysisService()
    print(f"collection_mode={active()}")
    started = time.time()
    for symbol, trade_mode in CELLS:
        candles = CandleService().load(symbol=symbol, resolution="1m") or []
        tail = candles[-args.candles:]
        try:
            snap = snapshot(svc, tail, symbol, trade_mode, args.balance)
        except Exception as exc:  # noqa: BLE001
            print(f"== {symbol}|{trade_mode} ANALYZE-ERROR {exc!r}")
            continue
        print(f"== {symbol}|{trade_mode} (n={len(tail)}) ==")
        print("   " + json.dumps(snap)[:600])
    print(f"done in {time.time() - started:.1f}s")
    return 0


if __name__ == "__main__":
    sys.exit(main())
