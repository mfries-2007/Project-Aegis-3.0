"""
Feed historical backtest trades through the validation pipeline.

    python tools/feed_backtests_to_validation.py
    python tools/feed_backtests_to_validation.py --min-win-rate 70
    python tools/feed_backtests_to_validation.py --json

REAL-MONEY-READINESS STEP 1
---------------------------
`docs/REAL_MONEY_READINESS.md` asks for a parser
(`tools/parse_backtest_reports.py`) that reads the `.txt` files under
`backtest_output/` and extracts per-trade rows. THAT PREMISE IS WRONG
and this is the correction.

Those files were inspected on 2026-10-04. They are console logs:

    ========== BTC SCALP SUMMARY ==========
    Trades : 172
    Wins   : 52
    Win Rate : 30.23
    ...
    ========== STRATEGY RANKING ==========
    Rank | Strategy | Trades | Win Rate | PnL | ...

They contain AGGREGATES ONLY -- no entry price, no exit price, no
quantity, no per-trade timestamp. A file with one row per STRATEGY
cannot yield a per-trade record no matter how it is parsed, and
`validate_from_journal()` filters on `exit_price > 0`, so aggregates
would be discarded before scoring even if they parsed.

The per-trade data DOES exist, in the structured exports under
`data/backtests/*_latest.json`, whose `trade_summaries` carry 172 rows
for BTCUSD SCALP alone with entry, exit, quantity, stop, target, side,
strategy, regime and R-multiple. That is what this tool feeds in.

WHY IT MATTERS FOR REAL MONEY
-----------------------------
Step 6 is essentially done (the risk gate is wired into the order path)
and Steps 2 and 5 are complete. The gate between this system and real
capital is Step 3/4: PROOF THAT A SETUP WORKS OUT OF SAMPLE. This tool
produces that proof, or its honest absence.

And it will report that absence. The roadmap's success criterion -- "at
least one setup achieves >=80% win rate out of sample" -- was a target,
not a result, and P0-2 has since replaced it: the approval bar is now a
composite (nominal win rate, 95% Wilson lower bound, net expectancy,
profit factor, drawdown as a percentage of notional), because a headline
win rate over a short sample is not evidence. On the corpus as it stands
the strategies run roughly 30% win rate, so this prints that plainly
instead of hunting for a framing that makes it look close. A validation
pipeline that could only ever say yes is not a validation pipeline.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.paths import DATA_DIR  # noqa: E402

EXPORT_GLOB = "*_latest.json"


def load_export_trades(path):
    """Per-trade rows from one export, in journal-record shape.

    The mapping is explicit rather than clever. `normalize_journal_record`
    reads `entry_price`/`exit_price`/`realized_pnl`, while an export row
    calls them `entry`/`exit`/`pnl` -- so without this mapping every
    record normalises to 0.0 and is then filtered out for having no exit
    price, which looks exactly like "no trades found".
    """
    try:
        with open(path, encoding="utf-8") as handle:
            export = json.load(handle)
    except Exception as error:  # noqa: BLE001
        return [], f"{type(error).__name__}: {error}"
    rows = []
    for trade in export.get("trade_summaries") or []:
        rows.append({
            "symbol": trade.get("symbol"),
            "strategy": trade.get("strategy"),
            "timeframe": trade.get("timeframe") or trade.get("mode"),
            "side": str(trade.get("side") or "").upper(),
            "entry_price": trade.get("entry"),
            "exit_price": trade.get("exit"),
            "stop_loss": trade.get("stop_loss"),
            "take_profit": trade.get("take_profit"),
            "quantity": trade.get("quantity"),
            "realized_pnl": trade.get("pnl"),
            "r_multiple": trade.get("r_multiple"),
            "timestamp": trade.get("closed_at"),
            "market_regime": trade.get("regime"),
            "source_file": Path(path).name,
        })
    return rows, None


def collect_records(directory=None, include_empty=True):
    """Every export's trades, plus per-file problems.

    Files with zero trades are reported rather than skipped silently: an
    empty export means the run produced nothing, and counting it as a
    clean zero would let a failed run look like a strategy with no edge.
    """
    target = Path(directory or (DATA_DIR / "backtests"))
    records, empty, problems = [], [], []
    if not target.is_dir():
        return records, empty, [f"not a directory: {target}"]
    for path in sorted(target.glob(EXPORT_GLOB)):
        rows, error = load_export_trades(path)
        if error:
            problems.append(f"{path.name}: {error}")
            continue
        if not rows:
            empty.append(path.name)
            if not include_empty:
                continue
        records.extend(rows)
    return records, empty, problems


def _oos_scorecard(report, nominal_win_rate=None):
    """Scorecard built from each group's OUT-OF-SAMPLE half.

    `generate_strategy_scorecard` reads `report["groups"][k]["metrics"]`,
    which is the shape `generate_validation_report` returns for a
    single in-sample pass. `validate_with_out_of_sample` returns a
    DIFFERENT shape -- `{k: {in_sample: {...}, out_of_sample: {...}}}`
    -- so passing one to the other silently produces an all-zeros
    scorecard rather than an error.

    The in-sample half is the half the split was fitted on, so it is not
    evidence about unseen trades. For a real-money question the only
    number that counts is the out-of-sample one, and that is what this
    scores. `validated` means the OOS half actually produced trades --
    a group whose OOS slice is empty is NOT validated, it is unmeasured.
    """
    # Imported here, like the pipeline below: a missing optional
    # dependency must surface as this tool's own error, not an import
    # crash at module load.
    from backtesting.strategy_validator import effective_win_rate_bar
    from backtesting.validation_pipeline import P0_2_NOMINAL_WIN_RATE

    nominal = (
        P0_2_NOMINAL_WIN_RATE
        if nominal_win_rate is None
        else float(nominal_win_rate)
    )

    scorecard = []
    for key, halves in (report or {}).items():
        if not isinstance(halves, dict):
            continue
        oos = (halves.get("out_of_sample") or {})
        metrics = oos.get("metrics") or {}
        trades = int(metrics.get("trades") or 0)
        win_rate = float(metrics.get("win_rate") or 0.0)
        scorecard.append({
            "setup": key,
            "trades": trades,
            "in_sample_trades": int(
                ((halves.get("in_sample") or {}).get("metrics") or {})
                .get("trades") or 0
            ),
            "win_rate": win_rate,
            # The bar for THIS n, not the flat nominal: the nominal floor
            # is the lower of the two terms for any sample under ~100
            # trades, so printing it alone understates the requirement.
            "win_rate_bar": effective_win_rate_bar(trades, nominal),
            "avg_r_multiple": float(metrics.get("avg_r_multiple") or 0.0),
            "profit_factor": float(metrics.get("profit_factor") or 0.0),
            "expectancy": float(metrics.get("expectancy") or 0.0),
            "max_drawdown": float(metrics.get("max_drawdown") or 0.0),
            "max_drawdown_pct": float(
                metrics.get("max_drawdown_pct") or 0.0
            ),
            "validated": bool(trades > 0),
            "consistent": bool(halves.get("consistent")),
        })
    scorecard.sort(
        key=lambda x: (x["win_rate"], x["avg_r_multiple"]), reverse=True
    )
    return scorecard


# P0-2: the nominal term of the approval bar. 80 is the gate's own
# number, which P0_2_NOMINAL_WIN_RATE and build_aegis_thresholds now
# derive from rather than repeat; test_tool_default_matches_the_policy
# fails if this default ever drifts from it.
def run_validation(records, min_win_rate=80.0, train_ratio=0.7):
    """The pipeline proper.

    Imports here so a missing optional dependency surfaces as this
    tool's own error rather than an import crash.
    """
    from backtesting.validation_pipeline import (
        filter_approved_setups,
        validate_with_out_of_sample,
    )

    report = validate_with_out_of_sample(
        records, source="journal", train_ratio=train_ratio,
    )
    if not report:
        # An empty report is NOT "no setup passed" -- it is "nothing was
        # scored", which reads identically downstream and is how a
        # mapping mistake turns into a confident all-clear. This exact
        # bug shipped once here: source="backtest_export" silently fell
        # to the paper normaliser, filtered every record out on a
        # missing `status` key, and printed "NONE approved" for 850
        # perfectly good trades.
        raise ValueError(
            "validation returned an EMPTY report -- every record was "
            "filtered out before scoring. This is a mapping fault, not "
            "a result; check that records carry exit_price > 0."
        )
    scorecard = _oos_scorecard(report, nominal_win_rate=min_win_rate)
    approved = filter_approved_setups(
        scorecard, min_win_rate=min_win_rate,
    )
    return report, scorecard, approved


def render(records, empty, problems, report, scorecard, approved,
           min_win_rate):
    lines = []
    lines.append("BACKTEST TRADES THROUGH THE VALIDATION PIPELINE")
    lines.append("=" * 74)
    lines.append(f"  trades fed in      {len(records)}")
    lines.append(f"  empty exports      {len(empty)}"
                 + (f" ({', '.join(empty)})" if empty else ""))
    lines.append(f"  unreadable         {len(problems)}")
    for problem in problems:
        lines.append(f"    !! {problem}")
    lines.append("")

    lines.append("OUT-OF-SAMPLE RESULT BY SETUP (the half not fitted on)")
    lines.append("-" * 74)
    lines.append(
        f"  {'setup':30s} {'OOS n':>6s} {'IS n':>6s} {'win%':>7s}"
        f" {'bar%':>6s} {'binds':>7s} {'exp':>8s}"
    )
    for entry in (scorecard or [])[:18]:
        bar = entry.get("win_rate_bar") or {}
        bar_pct = bar.get("binding_pct")
        bar_text = f"{bar_pct:>6.1f}" if bar_pct is not None else "     -"
        binds_text = str(bar.get("binding") or "-")
        lines.append(
            f"  {str(entry['setup'])[:30]:30s} "
            f"{entry['trades']:>6d} {entry['in_sample_trades']:>6d} "
            f"{entry['win_rate']:>6.1f}% {bar_text} {binds_text:>7s} "
            f"{entry['expectancy']:>8.4f}"
        )
    lines.append(
        f"  bar% is the win-rate term for THAT sample: the higher of"
        f" the {min_win_rate:.0f}% nominal"
    )
    lines.append(
        "  floor and the rate the 95% Wilson floor needs at that n;"
        " 'binds' names which one."
    )
    measured = [e for e in (scorecard or []) if e["validated"]]
    lines.append("")
    lines.append(
        f"  {len(measured)} of {len(scorecard or [])} setups had any "
        "out-of-sample trades to score."
    )
    lines.append("")

    approved_list = approved or []
    lines.append(
        "APPROVED SETUPS (P0-2: the bar% each setup must beat, plus"
    )
    lines.append(
        "                 positive expectancy and profit factor >= 1.5, "
        "drawdown <= 10%"
    )
    lines.append(
        "                 of notional, and the group already validated)"
    )
    lines.append("-" * 74)
    if approved_list:
        for item in approved_list:
            lines.append(f"  + {item}")
    else:
        lines.append("  NONE.")
        lines.append("")
        lines.append("  This is a RESULT, not a failure of the tool. The corpus")
        lines.append("  does not contain a setup that clears the bar")
        lines.append("  out of sample, so nothing is approved for real money.")
        lines.append("  That is the pipeline working.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Feed backtest export trades through validation.",
    )
    parser.add_argument("--dir", help="directory of backtest exports")
    parser.add_argument(
        "--min-win-rate", type=float, default=80.0,
        help=(
            "nominal out-of-sample win rate for the P0-2 bar; raising it "
            "tightens the bar, it cannot relax the Wilson/expectancy/"
            "profit-factor/drawdown terms"
        ),
    )
    parser.add_argument("--train-ratio", type=float, default=0.7)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    records, empty, problems = collect_records(args.dir)
    if not records:
        print("No backtest trades found. Nothing to validate.")
        for problem in problems:
            print("  !!", problem)
        return 1

    try:
        report, scorecard, approved = run_validation(
            records, min_win_rate=args.min_win_rate,
            train_ratio=args.train_ratio,
        )
    except Exception as error:  # noqa: BLE001
        print("validation pipeline failed:", type(error).__name__, error)
        return 2

    payload = {
        "trades": len(records),
        "empty_exports": empty,
        "problems": problems,
        "groups": len(report or {}),
        "scorecard": scorecard,
        "approved": approved,
        "min_win_rate": args.min_win_rate,
    }
    if args.json:
        print(json.dumps(payload, indent=2, default=str))
    else:
        print(render(records, empty, problems, report, scorecard,
                     approved, args.min_win_rate))
    # 1 when nothing was approved: that is a real, actionable outcome and
    # a caller keying on the exit code should see it.
    return 0 if approved else 1


if __name__ == "__main__":
    raise SystemExit(main())
