"""§4.2 stress runs (roadmap lines 8-9), measured honestly.

Runs the export's OWN candle window (hash-verified via
`tools.export_window`) through the real engine three times:

  baseline            stress=None            — reproduction check
  fees x1.5 + slip    {fee_multiplier: 1.5,
                       slippage_ticks: 1}    — line 8's number
  1-candle delay      {signal_delay: 1}      — line 9's number

and writes `<export>.stress_42.json` beside the export. The evaluator
(`tools.section_42_eval`) merges that sidecar into lines 8/9.

THE GATE THAT KEEPS IT HONEST
-----------------------------
The baseline pass must reproduce the export's own profit factor
(4-dp). If it does not, the code has drifted since the export was
written, and the stress numbers would describe a cell that no longer
exists — so the sidecar is written WITHOUT the `stress_42` block (with
the mismatch recorded), and the evaluator keeps lines 8/9 UNMEASURED
until the launcher is re-run. Fail-closed, like every other gate here.

WHAT IS AND IS NOT STRESSED
---------------------------
- The fee multiplier is PRICING ONLY: the decision layer's fee wall
  (decision/risk/fee_wall.py) still prices at nominal rates, so the
  stress never re-admits a trade the live path would refuse. It only
  charges more per fill — the conservative direction for line 8.
- Slippage moves both fills one tick against the trader (entry at
  open, exit at close); stop/target HIT tests are unchanged.
- The signal delay fills at the LATE candle's close with the signal's
  absolute stop/target; resting exits (stops/targets) are not delayed.
- Funding, the Scalper Offer, and the walk-forward folds are NOT part
  of these passes: line 8/9 ask about the same full-window run the
  export reports, under two specific perturbations.

Usage:
    python -X utf8 -m tools.stress_42 data/backtests/XRPUSD_SWING_latest.json
    python -X utf8 -m tools.stress_42 --all       # the four baseline cells
    python -X utf8 -m tools.stress_42 --all --dry-run   # no runs, no writes

Exit codes: 0 all sidecars written with stress_42 measured; 1 some
cell(s) unmeasurable (window/baseline failure — details on stdout and
in the sidecar); 2 unreadable input.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.paths import DATA_DIR  # noqa: E402
from tools.export_window import load_export_window  # noqa: E402

# The four Phase-0 cells (same list the evaluator defaults to).
DEFAULT_EXPORTS = (
    "XRPUSD_SWING_latest.json",
    "DOGEUSD_SWING_latest.json",
    "DOGEUSD_SCALP_latest.json",
    "ETHUSD_SWING_latest.json",
)

FEE_MULTIPLIER = 1.5
SLIPPAGE_TICKS = 1
DELAY_CANDLES = 1

# Exports round profit_factor to 4 decimals (see summary builders).
PF_DECIMALS = 4


def sidecar_path(export_path):
    path = Path(export_path)
    return path.with_name(path.stem + ".stress_42.json")


def _pass_summary(run_result):
    """The handful of numbers one pass contributes to the sidecar."""
    report = run_result.get("report") or {}
    engine = run_result.get("result") or {}
    return {
        "profit_factor": report.get("profit_factor"),
        "total_trades": report.get("total_trades"),
        "net_pnl": report.get("net_pnl"),
        "wins": report.get("wins"),
        "losses": report.get("losses"),
        "engine_stress": engine.get("stress"),
    }


def run_stress_passes(export, candles):
    """Baseline + two stressed reruns of one window.

    Returns (passes dict, None) or (None, reason). Each pass gets a
    FRESH runner so no engine state (signal queue, agg tables) leaks
    between perturbations.
    """
    from app.services.analysis_service import AnalysisService
    from backtesting.backtest_runner import BacktestRunner

    symbol = export.get("symbol")
    mode = export.get("mode")
    balance = (export.get("summary") or {}).get("starting_balance")
    if not symbol or not mode or not isinstance(balance, (int, float)):
        return None, (
            "export lacks symbol/mode/summary.starting_balance — "
            "cannot replay the run"
        )

    plan = (
        ("baseline", None),
        ("fees_x1_5_slippage_1t", {
            "fee_multiplier": FEE_MULTIPLIER,
            "slippage_ticks": SLIPPAGE_TICKS,
        }),
        ("delay_1_candle", {"signal_delay": DELAY_CANDLES}),
    )
    passes = {}
    for name, stress in plan:
        print(f"  [{name}] running "
              f"{len(candles)} candles {symbol} {mode} "
              f"stress={stress or 'None'} ...", flush=True)
        runner = BacktestRunner(AnalysisService(), stress=stress)
        run_result = runner.run(
            candles=candles,
            balance=float(balance),
            symbol=symbol,
            trade_mode=mode,
        )
        passes[name] = _pass_summary(run_result)
        print(f"  [{name}] PF={passes[name]['profit_factor']} "
              f"trades={passes[name]['total_trades']}", flush=True)
    return passes, None


def build_sidecar(export, export_path, passes):
    """Assemble the sidecar dict; the stress_42 block is conditional
    on the baseline reproducing the export's own profit factor."""
    summary = export.get("summary") or {}
    export_pf = summary.get("profit_factor")
    baseline_pf = (passes.get("baseline") or {}).get("profit_factor")
    matches = (
        isinstance(export_pf, (int, float))
        and isinstance(baseline_pf, (int, float))
        and round(float(baseline_pf), PF_DECIMALS)
        == round(float(export_pf), PF_DECIMALS)
    )

    sidecar = {
        "tool": "tools.stress_42",
        "version": 1,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "export": Path(export_path).name,
        "experiment_id": export.get("experiment_id"),
        "symbol": export.get("symbol"),
        "mode": export.get("mode"),
        "candle_count": (export.get("dataset_manifest") or {}).get(
            "candle_count"
        ),
        "candle_hash": (export.get("dataset_manifest") or {}).get(
            "candle_hash"
        ),
        "export_profit_factor": export_pf,
        "export_total_trades": summary.get("total_trades"),
        "baseline": passes.get("baseline"),
        "fees_x1_5_slippage_1t": passes.get("fees_x1_5_slippage_1t"),
        "delay_1_candle": passes.get("delay_1_candle"),
        "baseline_matches_export": matches,
        "notes": [
            "fee multiplier is pricing only — the decision layer's fee "
            "wall still prices at nominal rates (never re-admits)",
            "slippage moves both fills one tick against the trader; "
            "stop/target hit tests unchanged",
            "signal delay fills at the late candle's close with the "
            "signal's absolute stop/target; resting exits not delayed",
        ],
    }
    if matches:
        sidecar["stress_42"] = {
            "fees_x1_5_pf": (passes.get("fees_x1_5_slippage_1t") or {}).get(
                "profit_factor"
            ),
            "delay_1_candle_pf": (passes.get("delay_1_candle") or {}).get(
                "profit_factor"
            ),
        }
    else:
        sidecar["failure"] = (
            f"baseline rerun PF={baseline_pf} does not reproduce the "
            f"export's PF={export_pf} at {PF_DECIMALS}dp — code drifted "
            f"since the export; re-run the launcher, then re-run "
            f"tools.stress_42 (stress numbers were measured but are "
            f"NOT attached as this cell's line 8/9 evidence)"
        )
    return sidecar


def stress_export(export_path, write=True, run_passes=None):
    """Stress one export. Returns (sidecar dict, measured bool)."""
    path = Path(export_path)
    export = json.loads(path.read_text(encoding="utf-8"))
    print(f"== {path.name}: reconstructing window ==", flush=True)
    candles, reason = load_export_window(export)
    if candles is None:
        print(f"  WINDOW FAILED: {reason}", flush=True)
        sidecar = {
            "tool": "tools.stress_42",
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "export": path.name,
            "experiment_id": export.get("experiment_id"),
            "symbol": export.get("symbol"),
            "mode": export.get("mode"),
            "candle_count": (export.get("dataset_manifest") or {}).get(
                "candle_count"
            ),
            "candle_hash": (export.get("dataset_manifest") or {}).get(
                "candle_hash"
            ),
            "baseline_matches_export": False,
            "failure": f"window not reconstructable: {reason}",
        }
        if write:
            sidecar_path(path).write_text(
                json.dumps(sidecar, indent=2), encoding="utf-8"
            )
        return sidecar, False
    print(f"  window OK: {len(candles)} bars", flush=True)

    runner = run_passes or run_stress_passes
    passes, reason = runner(export, candles)
    if passes is None:
        print(f"  RUNS FAILED: {reason}", flush=True)
        sidecar = {
            "tool": "tools.stress_42",
            "version": 1,
            "created_at": datetime.now(timezone.utc).isoformat(),
            "export": path.name,
            "baseline_matches_export": False,
            "failure": reason,
        }
        return sidecar, False

    sidecar = build_sidecar(export, path, passes)
    if write:
        sidecar_path(path).write_text(
            json.dumps(sidecar, indent=2), encoding="utf-8"
        )
    return sidecar, bool(sidecar.get("stress_42"))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Measure §4.2 lines 8-9 stress on export windows.")
    parser.add_argument("exports", nargs="*",
                        help="export JSON paths (default: --all list)")
    parser.add_argument("--all", action="store_true",
                        help="run the four baseline cells")
    parser.add_argument("--dry-run", action="store_true",
                        help="window + baseline checks only, no writes")
    args = parser.parse_args(argv)

    if args.exports:
        paths = args.exports
    elif args.all:
        paths = [str(DATA_DIR / "backtests" / name)
                 for name in DEFAULT_EXPORTS]
    else:
        parser.error("pass export paths or --all")

    for path in paths:
        if not Path(path).is_file():
            print(f"export not found: {path}", file=sys.stderr)
            return 2

    measured = 0
    for path in paths:
        print("=" * 74)
        try:
            _, ok = stress_export(path, write=not args.dry_run)
        except (OSError, ValueError, KeyError) as error:
            print(f"unreadable export {path}: {error}", file=sys.stderr)
            return 2
        measured += 1 if ok else 0

    print("=" * 74)
    print(f"stress_42 measured for {measured}/{len(paths)} cell(s)"
          + (" (dry run — nothing written)" if args.dry_run else ""))
    return 0 if measured == len(paths) else 1


if __name__ == "__main__":
    raise SystemExit(main())
