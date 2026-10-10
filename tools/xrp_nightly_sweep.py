"""Nightly XRP sweep — re-run both legs, compare, persist a dated report.

WHAT IT ANSWERS, EVERY NIGHT, WITHOUT ANYONE REMEMBERING TO ASK
--------------------------------------------------------------
XRP is the only instrument the account can actually trade, and its two
legs are the only place the exit-model, geometry and roster changes land
first. A change that quietly costs 40 points of fee share or doubles the
drawdown is invisible in a run-by-run habit: every individual number is
plausible, and nothing is next to the number it should be compared with.

So this runs SWING and SCALP back to back, extracts the gated metrics
(trades, WR, PF, net, fees, fee share of move, max drawdown, expectancy,
turnover), and writes them to a DATED report next to the previous one.
Each leg is compared twice:

    vs previous sweep   did the last 24h of work move it?
    vs binary baseline  is it as good as the exit model with the
                        least machinery that ever worked here?

WHY IT USES THE LAUNCHERS
-------------------------
The legs run through `backtesting.backtest_launcher.launch_xrp_*_1m_30d`
— the same entry points the round and the manual legs use — so the sweep
cannot drift into measuring a slightly different pipeline than the one
that ships. Each launcher writes its own summary txt and its own
`<SYMBOL>_<MODE>_latest.json` export; the sweep reads what they wrote
rather than re-deriving metrics from the in-memory result, so the
persisted report is built from exactly the artefact a human would open.

RAM / ENGINE DISCIPLINE
-----------------------
One engine at a time (`core.engine_lock`), legs sequential, exit 75 when
the machine is busy. This is a ~2 x 8 minute job on XRP's 43k-candle
archive, not the multi-hour BTC round — but it takes the same lock,
because the 2026-10-03 incident was exactly a "small" job starting next
to a real one and halving both.

Usage
-----
    python -X utf8 -m tools.xrp_nightly_sweep              # run + report
    python -X utf8 -m tools.xrp_nightly_sweep --report-only  # no engine
    python -X utf8 -m tools.xrp_nightly_sweep --modes SWING
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.paths import DATA_DIR  # noqa: E402
from tools.xrp_ab_report import (  # noqa: E402
    BACKTESTS,
    comparability,
    deltas,
    format_report,
    load_export,
    metrics,
    newest_baseline,
)

SWEEP_DIR = Path(DATA_DIR) / "backtests" / "xrp_sweep"
SWEEP_LOG = Path("backtest_output") / "xrp_sweep_log.txt"

MODES = ("SWING", "SCALP")


def _launcher(mode):
    from importlib import import_module

    name = {
        "SWING": "backtesting.backtest_launcher.launch_xrp_swing_1m_30d",
        "SCALP": "backtesting.backtest_launcher.launch_xrp_scalp_1m_30d",
    }[mode]
    return import_module(name)


def run_leg(mode):
    """Run one leg through its real launcher. Returns its exit status."""
    launcher = _launcher(mode)
    try:
        result = launcher.main()
    except SystemExit as exit_code:  # the launchers return None/0
        return int(exit_code.code or 0)
    except Exception as error:  # noqa: BLE001 - one bad leg must not stop the sweep
        print(f"[{mode}] launcher failed: {error}")
        return 1
    return int(result or 0)


def previous_report(symbol, mode, before):
    """The newest sweep report for this leg older than ``before``."""
    if not SWEEP_DIR.exists():
        return None
    for path in sorted(SWEEP_DIR.glob(f"{symbol}_{mode}_*.json"), reverse=True):
        if path.stem.split("_")[-1] < before:
            return path
    return None


def compare_previous(candidate, mode, symbol, today):
    path = previous_report(symbol, mode, today)
    if path is None:
        return None, None
    return path, metrics(load_export(path))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbol", default="XRPUSD")
    ap.add_argument("--modes", default=",".join(MODES))
    ap.add_argument("--report-only", action="store_true",
                    help="compare the existing exports, run nothing")
    ap.add_argument("--wait", action="store_true",
                    help="queue behind a running engine instead of exiting")
    args = ap.parse_args(argv)

    modes = [m.strip().upper() for m in args.modes.split(",") if m.strip()]
    # LOCAL date, not UTC: this report is named for the operator's night
    # (the sweep fires ~02:00 local, which is the previous day in UTC and
    # would date every report one day early).
    now = datetime.now()
    today = now.strftime("%Y-%m-%d")
    stamp = now.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    print(f"XRP nightly sweep — local date {today} ({stamp} UTC)")

    if args.report_only:
        return _report(args.symbol, modes, today, stamp)

    from core.engine_lock import engine_lock

    with engine_lock(wait=args.wait) as acquired:
        if not acquired:
            print(
                "ENGINE BUSY: another backtest engine is running. The sweep\n"
                "refuses to start a second one (one engine at a time on this\n"
                "box). Re-run with --wait to queue behind it."
            )
            return 75
        for mode in modes:
            print(f"=== {args.symbol} {mode} leg starting ===", flush=True)
            status = run_leg(mode)
            print(f"=== {args.symbol} {mode} leg exit={status} ===", flush=True)
        return _report(args.symbol, modes, today, stamp)


def _report(symbol, modes, today, stamp=""):
    """Build and persist the comparison reports for the exports on disk.

    ``stamp`` is the UTC time main() recorded at start (the report is dated
    by LOCAL date, so this is the unambiguous one). It is a parameter, not
    a closed-over name: the first version read it from the caller's scope
    and died with NameError AFTER both legs had run — a 15-minute sweep
    that reported nothing because of one unbound variable.
    """
    SWEEP_DIR.mkdir(parents=True, exist_ok=True)
    log_lines = []
    payload = {"date": today, "symbol": symbol, "legs": {}}
    status = 0

    for mode in modes:
        cand_path = BACKTESTS / f"{symbol}_{mode}_latest.json"
        if not cand_path.exists():
            print(f"[{mode}] no export at {cand_path} — leg did not run")
            status = 1
            continue
        candidate = metrics(load_export(cand_path))

        prev_path, prev = compare_previous(candidate, mode, symbol, today)
        base_path = newest_baseline(symbol, mode)
        baseline = metrics(load_export(base_path)) if base_path else None

        print()
        print(format_report(
            candidate,
            baseline or {},
            cand_path,
            base_path or "no binary baseline found",
            comparability(candidate, baseline) if baseline else ["no baseline"],
        ))

        leg = {
            "date": today,
            "symbol": symbol,
            "mode": mode,
            "stamp_utc": stamp,
            "candidate_path": str(cand_path),
            "metrics": candidate,
        }
        if prev is not None:
            print(format_report(
                candidate,
                prev,
                cand_path,
                prev_path,
                comparability(candidate, prev),
            ).replace("EXIT A/B —", "SWEEP vs PREVIOUS —"))
            leg["previous_path"] = str(prev_path)
            leg["previous_metrics"] = prev
            leg["previous_deltas"] = [
                {
                    "metric": label,
                    "previous": base,
                    "candidate": cand,
                    "change": change,
                    "better": verdict,
                }
                for label, base, cand, change, verdict in deltas(candidate, prev)
            ]
        if baseline is not None:
            leg["baseline_path"] = str(base_path)
            leg["baseline_metrics"] = baseline
            leg["baseline_deltas"] = [
                {
                    "metric": label,
                    "baseline": base,
                    "candidate": cand,
                    "change": change,
                    "better": verdict,
                }
                for label, base, cand, change, verdict in deltas(candidate, baseline)
            ]

        out_path = SWEEP_DIR / f"{symbol}_{mode}_{today}.json"
        out_path.write_text(json.dumps(leg, indent=2, default=str), encoding="utf-8")
        print(f"\nwrote {out_path}")

        log_lines.append(
            f"{today} {symbol} {mode}  trades={candidate.get('total_trades')} "
            f"WR={candidate.get('win_rate')} PF={candidate.get('profit_factor')} "
            f"net={candidate.get('net_pnl')} "
            f"fee_share={candidate.get('fee_share_of_move')} "
            f"maxDD={candidate.get('max_drawdown')} "
            f"model={candidate.get('exit_model')}"
        )

    if log_lines:
        SWEEP_LOG.parent.mkdir(parents=True, exist_ok=True)
        with SWEEP_LOG.open("a", encoding="utf-8") as handle:
            for line in log_lines:
                handle.write(line + "\n")
        print(f"\nappended {len(log_lines)} line(s) to {SWEEP_LOG}")
    return status


if __name__ == "__main__":
    raise SystemExit(main())
