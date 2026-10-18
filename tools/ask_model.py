"""
Ask the locally-trained model and the learning database about a trade.

Runs entirely on this machine. No external service, no API key, no
network. It loads the same artefact the decision path loads and the same
trade database the nightly trainer learns from, so its answer and the
live decision can never disagree about what the model believes.

Usage
-----
    python tools/ask_model.py --symbol BTCUSD --strategy CHOCH --side LONG
    python tools/ask_model.py --symbol BTCUSD --json
    python tools/ask_model.py --last            # the most recent trade

WHAT IT IS NOT
--------------
It is not a prediction you can trade on. The model currently reports
``ship: false`` with 46 eligible rows and an out-of-sample AUC that does
not beat its own shuffled-label null baseline, so this prints that state
rather than dressing it up. When the gate is closed, the honest answer
comes from the trades already recorded, and the tool says how many it
matched and how thin that sample is.

Exit codes: 0 = an answer was produced, 1 = nothing to answer with.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from learning.advisor import advise, explain  # noqa: E402


def _analysis_from_args(args):
    return {
        "symbol": args.symbol,
        "strategy": args.strategy,
        "side": args.side,
        "regime": args.regime,
    }


def _last_trade():
    """The most recent trade on record, as the query itself."""
    try:
        from learning.database import LearningDatabase

        records = LearningDatabase().load_all()
    except Exception:  # noqa: BLE001
        return {}
    if not records:
        return {}

    def _when(record):
        return str(record.get("closed_at") or record.get("opened_at") or "")

    latest = max(records, key=_when)
    return {
        "symbol": latest.get("symbol"),
        "strategy": latest.get("strategy"),
        "side": latest.get("side"),
        "regime": latest.get("regime"),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Ask the local model and learning database about a trade.",
    )
    parser.add_argument("--symbol", help="e.g. BTCUSD")
    parser.add_argument("--strategy", help="e.g. CHOCH")
    parser.add_argument("--side", help="LONG or SHORT")
    parser.add_argument("--regime", help="optional regime label")
    parser.add_argument(
        "--last",
        action="store_true",
        help="ask about the most recent trade on record",
    )
    parser.add_argument("--json", action="store_true", help="raw JSON")
    args = parser.parse_args(argv)

    analysis = _last_trade() if args.last else _analysis_from_args(args)
    if not any(analysis.get(k) for k in ("symbol", "strategy", "side")):
        print("Nothing to look up. Pass --symbol/--strategy/--side, or --last.")
        return 1

    result = advise(analysis)
    if args.json:
        print(json.dumps(result, indent=2, default=str))
    else:
        print(explain(result))
    # 1 when there is no evidence at all: the caller can tell "here is an
    # answer" from "there is nothing here yet".
    return 0 if result["database"]["matches"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
