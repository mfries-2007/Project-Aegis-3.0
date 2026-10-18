"""Walk-forward validation of a strategy on data it was never tuned on.

Why a single in-sample PF is not evidence
-----------------------------------------
A profit factor measured on the same data that chose the strategy's
parameters is a description, not a prediction. BTC swing Donchian prints
PF 1.21 on 41 trades; ETH swing ADX Pullback PF 1.36 on 18. Both are
comfortably inside the noise band for their sample sizes — the bootstrap
in docs/ROUND_CHANGES.md put P(PF below the 1.2 gate) at 48.8% for the
Donchian leg. A number that survives only where it was chosen is the
expected result of searching.

So this tool cuts the archive into chronological folds, runs each fold on
LIVE ENGINE CODE (never on the already-completed trade list, which is
in-sample by construction), and reports every fold separately. The point
is not the pooled average — pooling is how a lucky first fold gets
laundered into a headline — it is whether the folds AGREE.

The gate is the pre-registered one, not one chosen here:
    PF >= 1.2 and n >= 30 to SURVIVE.

A strategy that wins fold 1 and loses folds 2-4 has not survived; it has
been fitted. That case is reported explicitly as INCONSISTENT rather than
averaged into a number that looks like a pass.

Usage
-----
    python -X utf8 -m tools.walk_forward_validation \
        --symbol BTCUSD --mode SWING --strategy "Donchian Breakout" --folds 4

    python -X utf8 -m tools.walk_forward_validation \
        --symbol ETHUSD --mode SWING --strategy "ADX Pullback" --folds 4 \
        --json data/analysis/wf_eth_adx.json

Read-only: writes one JSON report, touches no trading state.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from backtesting.backtest_engine import LOOKBACK_CANDLES  # noqa: E402
from tools.holdout_validation import _metrics, _pick, _run  # noqa: E402

# The pre-registered round-9 gate, quoted from docs/ROUND_CHANGES.md:
#   "BTC swing Donchian reverts to TP 2.0R — pass gate PF >= 1.2, n >= 15"
# and decision/strategy_gates.py's MIN_SAMPLE_FOR_VERDICT = 20. The
# stricter of the two sample floors is used here (30) because a walk-
# forward split already spends most of the sample on warm-up gaps.
MIN_PF = 1.20
MIN_TRADES = 30
MIN_AGREEING_FOLDS = 2


def _in_window(trades, opened_from, opened_to):
    """Keep only trades OPENED inside [opened_from, opened_to].

    Belt and braces against the nested-fold bug above. With disjoint
    segments the engine can still open a position in the last candle of
    a fold's warm-up and close it inside the fold, or (at a segment's
    very end) open one that never closes. `opened_at` is the entry
    timestamp in the same epoch seconds the candles use, so this is a
    direct comparison and not a guess at a field name.

    A trade with no readable `opened_at` is DROPPED, not kept: a fold
    that cannot place a trade in time cannot claim it.
    """
    if opened_from is None or opened_to is None:
        return list(trades)
    lo = int(opened_from)
    hi = int(opened_to)
    out = []
    for trade in trades:
        stamp = trade.get("opened_at")
        if stamp is None:
            continue
        if lo <= int(stamp) <= hi:
            out.append(trade)
    return out


def _fold_label(candles, index):
    stamp = candles[index].get("time")
    if not stamp:
        return "?"
    from datetime import datetime, timezone

    return datetime.fromtimestamp(int(stamp), tz=timezone.utc).strftime("%Y-%m-%d")


def walk_forward(symbol, mode, strategy, candles, folds, balance, warmup):
    """Run `folds` chronological segments; return per-fold and pooled metrics.

    Each fold gets `warmup` candles of PRIOR history that are excluded
    from its statistics. Without that the first ~W candles of every fold
    are scored on a cold indicator set and produce spurious trades,
    which would inflate the early folds and make a bad strategy look
    better than it is.
    """
    span = len(candles) // folds
    if span <= warmup:
        raise SystemExit(
            f"{folds} folds over {len(candles)} candles leaves {span} per "
            f"fold, under the {warmup}-candle warm-up. Use fewer folds or "
            f"more candles."
        )

    results = []
    for index in range(folds):
        start = index * span
        stop = start + span
        scored_from = start + warmup
        # DISJOINT segment: this fold's own `warmup` candles of prior
        # history plus its own slice, and nothing earlier.
        #
        # The first version of this tool passed `candles[:stop]` — a
        # growing PREFIX — and then counted every trade the run
        # produced. Fold 2 therefore re-counted all of fold 1's trades,
        # fold 3 re-counted folds 1+2, and so on. The four reported
        # samples were nested, not independent: 8, 17, 21, 29 summing
        # to a "pooled n=75" that was really 29 trades counted 2.6
        # times over. The gate it cleared ("3/4 folds clear 1.2
        # independently", pooled PF 1.417) was computed on overlapping
        # windows, which is the exact failure this tool exists to
        # catch. `scored` was computed and used only for the printed
        # label; it never filtered a trade.
        #
        # Two things change, and they are the same change: segments
        # stop overlapping, so totals stop double counting. Work also
        # falls from 20k+40k+60k+80k = 200k candle-evaluations to
        # 4 x 20k = 80k — a 2.5x speedup that is a CONSEQUENCE of the
        # correctness fix, not a separate optimisation.
        segment = candles[start:stop]
        scored = segment[warmup:]
        print(
            f"  fold {index + 1}/{folds}  "
            f"{_fold_label(candles, scored_from)} -> "
            f"{_fold_label(candles, stop - 1)}  "
            f"({len(scored)} scored candles)",
            flush=True,
        )
        began = time.time()
        outcome = _run(segment, symbol, mode, balance)
        trades = _pick(outcome.get("completed_trades") or [], strategy)
        trades = _in_window(
            trades,
            candles[scored_from].get("time"),
            candles[stop - 1].get("time"),
        )
        metrics = _metrics(trades)
        metrics["fold"] = index + 1
        metrics["from"] = _fold_label(candles, scored_from)
        metrics["to"] = _fold_label(candles, stop - 1)
        metrics["scored_candles"] = len(scored)
        metrics["seconds"] = round(time.time() - began, 1)
        results.append(metrics)
        pf = metrics["profit_factor"]
        print(
            f"      n={metrics['trades']:<4} "
            f"WR {metrics['win_rate']}  "
            f"PF {'n/a' if pf is None else round(pf, 3)}  "
            f"net {metrics['net_pnl']}  "
            f"({metrics['seconds']}s)",
            flush=True,
        )
    return results


def verdict(results):
    """SURVIVES / FAILS / INCONSISTENT against the pre-registered gate."""
    folds = [r for r in results if r["trades"] > 0]
    total = sum(r["trades"] for r in results)
    # Pooled from gross win/loss, never by averaging profit factors —
    # averaging PFs is not a meaningful operation and flatters a strategy
    # whose edge lives entirely in one fold.
    pooled = _pool(results)
    pf = pooled["profit_factor"]

    if total < MIN_TRADES:
        return (
            "INCONCLUSIVE",
            f"{total} trades across all folds, need {MIN_TRADES}",
            pooled,
        )

    winners = [r for r in folds if (r["profit_factor"] or 0) >= MIN_PF]
    losers = [r for r in folds if (r["profit_factor"] or 0) < MIN_PF]

    if pf is None or pf < MIN_PF:
        return (
            "FAILS",
            f"pooled PF {'n/a' if pf is None else round(pf, 3)} < {MIN_PF} "
            f"on {total} trades",
            pooled,
        )
    if len(winners) < MIN_AGREEING_FOLDS:
        return (
            "INCONSISTENT",
            f"pooled PF {pf:.3f} clears {MIN_PF}, but only "
            f"{len(winners)} of {len(folds)} folds do on their own — the "
            f"average is doing the work, not the strategy",
            pooled,
        )
    return (
        "SURVIVES",
        f"pooled PF {pf:.3f} on {total} trades, and "
        f"{len(winners)}/{len(folds)} folds clear {MIN_PF} independently",
        pooled,
    )


def _pool(results):
    """Combine folds into one metric block.

    Each fold stores PF and net, and those two are enough to recover its
    gross win and gross loss exactly:

        net = GW - GL        PF = GW / GL
        =>  GL = net / (PF - 1)      GW = PF x GL

    which works for a losing fold too (net < 0 and PF < 1 give a positive
    GL). Averaging the per-fold PFs instead would weight a 3-trade fold
    the same as a 30-trade one and would let one lucky fold carry the
    pooled number — the exact failure this tool exists to catch.
    """
    total = wins = 0
    net = gross_win = gross_loss = 0.0
    for row in results:
        n = int(row["trades"] or 0)
        total += n
        wins += int(row["wins"] or 0)
        fold_net = float(row["net_pnl"] or 0.0)
        net += fold_net
        factor = row["profit_factor"]
        if n and factor is not None and factor != 1.0:
            fold_loss = fold_net / (factor - 1.0)
            gross_loss += fold_loss
            gross_win += fold_loss * factor
        else:
            # PF undefined (no losses) or degenerate (net == 0): the only
            # safe reading is that everything net was won with no offsetting
            # loss. Counted as gross win so a no-loss fold is not silently
            # dropped from the pooled total.
            if fold_net > 0:
                gross_win += fold_net
            elif fold_net < 0:
                gross_loss += -fold_net
    return {
        "trades": total,
        "wins": wins,
        "win_rate": round(100.0 * wins / total, 2) if total else None,
        "profit_factor": (
            round(gross_win / gross_loss, 4) if gross_loss > 0 else None
        ),
        "net_pnl": round(net, 6),
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbol", default="BTCUSD")
    ap.add_argument("--mode", default="SWING")
    ap.add_argument("--strategy", required=True)
    ap.add_argument("--folds", type=int, default=4)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--balance", type=float, default=10000.0)
    ap.add_argument("--warmup", type=int, default=LOOKBACK_CANDLES)
    ap.add_argument("--json", default="")
    args = ap.parse_args(argv)

    from market_data.candle_service import CandleService

    candles = CandleService().load(symbol=args.symbol, resolution="1m")
    if not candles:
        print(f"no candles for {args.symbol}")
        return 1
    if args.limit:
        candles = candles[-args.limit:]

    print("=" * 74)
    print(f"WALK-FORWARD — {args.symbol} {args.mode} · {args.strategy}")
    print("=" * 74)
    print(f"  archive   {len(candles)} candles, {args.folds} chronological folds")
    print(f"  warm-up   {args.warmup} candles per fold (excluded)")
    print(f"  gate      PF >= {MIN_PF} and n >= {MIN_TRADES} to SURVIVE")
    print(f"  rule      >= {MIN_AGREEING_FOLDS} folds must clear it alone")

    results = walk_forward(
        args.symbol, args.mode, args.strategy, candles,
        args.folds, args.balance, args.warmup,
    )
    call, why, pooled = verdict(results)

    print()
    print(f"  pooled    n={pooled['trades']}  WR {pooled['win_rate']}  "
          f"PF {pooled['profit_factor']}  net {pooled['net_pnl']}")
    print(f"  VERDICT: {call} — {why}")

    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(
            json.dumps(
                {
                    "symbol": args.symbol, "mode": args.mode,
                    "strategy": args.strategy, "folds": results,
                    "pooled": pooled, "verdict": call, "reason": why,
                },
                indent=2, default=str,
            ),
            encoding="utf-8",
        )
        print(f"\nwrote {args.json}")

    return 0 if call == "SURVIVES" else 1


if __name__ == "__main__":
    raise SystemExit(main())
