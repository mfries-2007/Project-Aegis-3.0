"""The §4.2 per-cell pass bar, evaluated honestly from one run export.

Roadmap §4.2 (`docs/REAL_MONEY_ROADMAP_2026_10_19.md`) lists eleven lines
that a cell must clear, "on out-of-sample trades only", before it is
live-eligible. This tool reads the export a launcher already wrote and
reports every line as PASS / FAIL / UNMEASURED with the number that
decided it. Nothing is recomputed where the export cannot answer:
a line whose evidence is absent is UNMEASURED, never silently passed,
and any UNMEASURED line leaves the cell NOT-ELIGIBLE (the fail-closed
rule every other gate here follows).

WHAT EACH LINE READS (export keys, all written by
`backtesting/run_export.py::save_run_export` + the launcher's research):

  1  n >= 100 trades, n >= 30 per tested Tier A condition
     summary.total_trades / condition_matrix.cells + coverage.tested.
     CAVEAT printed with the line: those trades come from ONE
     full-archive run, so this n is in-sample by construction; the true
     OOS count is what `tools.holdout_validation` produces, and it is
     not in the export. A total below 100 fails regardless — holdout
     cannot invent trades the run never took.
  2  expectancy >= +0.05R ................. summary.average_r
  3  profit factor >= 1.15 ................ summary.profit_factor
  4  bootstrap 95% CI lower > 0 .......... research.bootstrap.ci_lower
  5  P(exp <= 0) <= 0.20 ................. research.bootstrap
                                              .prob_expectancy_leq_zero
  6  max drawdown <= 20% of tested balance
     summary.max_drawdown is CURRENCY (peak - equity in balance units,
     backtesting/backtest_report.py), so the line is
     max_drawdown / summary.starting_balance <= 0.20.
  7  no landmine bucket .................. condition_matrix.landmine
     (floor -0.15R, min 20 trades — the module computes it)
  8  fees x1.5 and slippage +1 tick: PF > 1.00
     Read from the export's `stress_42` block, else from the
     `<export>.stress_42.json` sidecar `tools.stress_42` writes —
     measured on this export's hash-verified window with the engine's
     stress knobs (2026-10-20), and only when the sidecar's baseline
     pass reproduced the export's own profit factor (code drift keeps
     the line UNMEASURED until the launcher is re-run).
  9  1-candle signal delay: PF > 1.00 .... same as line 8.
  10 parameter neighbourhood +-20%: expectancy > 0
     research.sensitivity grid is 0.5-stepped (1.0..3.0), so +-20%
     around the grid centre (2.0) contains only the centre cell. The
     nearest resolvable bracket is +-25% ({1.5, 2.0, 2.5} x same); the
     line reports that bracket and SAYS it is +-25%. A positive result
     at +-25% is reported as FAIL-if-any-cell-non-positive with the
     bracket caveat — never as a +-20% pass.
  11 deflated Sharpe with the TRUE trial count from the experiment
     registry; PBO <= 0.25.
     When research.sensitivity.best_cell_dsr.trials equals the
     registry size (data/backtests/experiments/*.json), that DSR is
     the line's number. When they DIFFER (a grid priced at its own
     cell count), the line RECOMPUTES the deflation at the registry's
     true count (2026-10-20): SR0 from the grid's trial-Sharpe
     dispersion via expected_max_sharpe(..., n_trials=registry), and
     the best cell's moments re-derived by rerunning
     sensitivity._run_cell on the export's hash-verified window. If
     the window cannot be reconstructed the line is UNMEASURED — the
     export's grid-trials DSR is never silently reused. The PBO proxy
     is learning/trial_accounting.best_of_n_significance at registry
     trials (labelled as a proxy) and must be <= 0.25.

Usage:
    python -X utf8 -m tools.section_42_eval data/backtests/ETHUSD_SWING_latest.json
    python -X utf8 -m tools.section_42_eval            # the four baseline cells
    python -X utf8 -m tools.section_42_eval --json     # machine output

Exit code: 0 when every evaluated cell is ELIGIBLE, 1 otherwise
(at least one cell FAIL or NOT-ELIGIBLE), 2 on unreadable input.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.paths import DATA_DIR  # noqa: E402
from learning import trial_accounting  # noqa: E402

# The four Phase-0 cells named in the roadmap's Oct-21 task.
DEFAULT_EXPORTS = (
    "XRPUSD_SWING_latest.json",
    "DOGEUSD_SWING_latest.json",
    "DOGEUSD_SCALP_latest.json",
    "ETHUSD_SWING_latest.json",
)

PASS, FAIL, UNMEASURED = "PASS", "FAIL", "UNMEASURED"
GRADE_BAR = 0.05          # line 2, expectancy in R
PF_BAR = 1.15             # line 3
P_LEQ_ZERO_BAR = 0.20     # line 5
MAX_DD_FRACTION = 0.20    # line 6, of starting balance
N_TOTAL_BAR = 100         # line 1
N_PER_CONDITION_BAR = 30  # line 1
PBO_BAR = 0.25            # line 11
GRID_CENTRE = 2.0         # sensitivity grid centre (shipped geometry)
GRID_STRICT_BAND = 0.20   # +-20% of centre => [1.6, 2.4]
GRID_NEAREST_BAND = 0.25  # nearest resolvable at 0.5 steps => [1.5, 2.5]


def registry_trials() -> int:
    """True trial count: every experiment the registry has recorded."""
    registry = DATA_DIR / "backtests" / "experiments"
    try:
        return sum(1 for p in registry.glob("*.json") if p.is_file())
    except OSError:
        return 0


def _line(number, name, status, detail):
    return {"line": number, "name": name, "status": status, "detail": detail}


def _merge_stress_sidecar(export, export_path):
    """Attach a valid sidecar's stress_42 block to the export dict.

    Returns None when the merge happened, else the reason lines 8/9
    should show as their UNMEASURED detail. Stale sidecars (window
    mismatch) and unmeasured ones (baseline did not reproduce) are
    refused — fail-closed, never a sidecar from another experiment.
    """
    from tools.stress_42 import sidecar_path

    if isinstance(export.get("stress_42"), dict):
        return None  # the export's own block wins; nothing to merge
    path = sidecar_path(export_path)
    if not path.is_file():
        return ("no stress_42 block in this export and no sidecar — "
                "run tools.stress_42 on this export")
    try:
        side = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        return f"stress sidecar unreadable ({error})"
    manifest = export.get("dataset_manifest") or {}
    if (side.get("candle_hash") != manifest.get("candle_hash")
            or side.get("candle_count") != manifest.get("candle_count")):
        return ("stress sidecar window does not match this export's "
                "dataset_manifest — stale sidecar; re-run tools.stress_42")
    if not isinstance(side.get("stress_42"), dict):
        return ("stress sidecar unmeasured: "
                f"{side.get('failure') or 'no stress_42 block'}")
    export["stress_42"] = side["stress_42"]
    return None


def _recompute_dsr_at_registry(export, trials, candles=None):
    """Recompute the sensitivity best-cell DSR at the registry count.

    Returns (dict, None) on success, (None, reason) fail-closed.

    SR0 is priced from the grid's own trial-Sharpe dispersion at the
    registry's true trial count (expected_max_sharpe's n_trials
    override — more tries, higher expected maximum, harsher bar). The
    best cell's per-trade returns are re-derived by rerunning
    sensitivity._run_cell on the export's hash-verified window; the
    moments (sr/skew/kurt) are invariant to the lot multiplier, so a
    lots=1 rerun measures the same PSR the export's grid did.
    """
    from backtesting.deflated_sharpe import (
        MIN_OBSERVATIONS,
        _moments,
        _psr,
        expected_max_sharpe,
    )
    from backtesting.sensitivity import _run_cell

    sensitivity = (export.get("research") or {}).get("sensitivity") or {}
    cells = sensitivity.get("cells") or []
    best = sensitivity.get("best_cell") or {}
    # Zero is a real observation (a flat cell IS a tried
    # configuration): filter on type, not truthiness.
    trial_sharpes = [
        cell.get("sharpe_per_trade")
        for cell in cells
        if isinstance(cell, dict)
        and isinstance(cell.get("sharpe_per_trade"), (int, float))
    ]
    if len(trial_sharpes) < 2:
        return None, "grid carries fewer than 2 non-null cell Sharpes"
    sr0 = expected_max_sharpe(trial_sharpes, n_trials=trials)
    if sr0 is None:
        return None, "SR0 undefined from the grid's trial dispersion"
    atr_mult = best.get("atr_mult")
    tp_r = best.get("tp_r")
    if not isinstance(atr_mult, (int, float)) or not isinstance(
            tp_r, (int, float)):
        return None, "research.sensitivity.best_cell lacks atr_mult/tp_r"
    if candles is None:
        from tools.export_window import load_export_window
        candles, reason = load_export_window(export)
        if candles is None:
            return None, f"window not reconstructable: {reason}"
    trades = _run_cell(
        candles, export.get("symbol"), 1, float(atr_mult), float(tp_r)
    )
    values = [float(trade) for trade in trades or []]
    if len(values) < MIN_OBSERVATIONS:
        return None, (
            f"best-cell rerun has only {len(values)} trades "
            f"(< {MIN_OBSERVATIONS}; PSR unreliable)"
        )
    mean, sd, skew, kurt = _moments(values)
    if sd <= 0.0:
        return None, "best-cell rerun has zero variance"
    sr = mean / sd
    prob = _psr(sr, sr0, len(values), skew, kurt)
    return {
        "sufficient": True,
        "observations": len(values),
        "sharpe_per_trade": round(sr, 6),
        "trials": trials,
        "sr0_expected_max": round(sr0, 6),
        "prob_true_sharpe_above_sr0": round(prob, 4),
        "verdict": (
            "EDGE SURVIVES DEFLATION" if prob >= 0.95
            else "EDGE NOT ESTABLISHED"
        ),
        "recomputed": True,
        "grid_trials_observed": len(trial_sharpes),
    }, None


def evaluate_export(export, trials=None, stress_note=None):
    """Evaluate all eleven §4.2 lines against one export dict.

    ``stress_note`` is the UNMEASURED detail lines 8/9 show when no
    valid stress evidence exists (the sidecar merge's reason).
    """
    lines = []
    summary = export.get("summary") or {}
    research = export.get("research") or {}
    bootstrap = research.get("bootstrap") or export.get("expectancy_ci") or {}
    matrix = export.get("condition_matrix")
    stress = export.get("stress_42")

    # --- line 1: sample size -------------------------------------------
    n_total = summary.get("total_trades")
    missing_matrix = matrix is None
    if not isinstance(n_total, int):
        lines.append(_line(1, "n >= 100 OOS, n >= 30 per tested condition",
                           UNMEASURED, "summary.total_trades absent"))
    else:
        details = [f"n={n_total} (in-sample construction; true OOS n is "
                   f"tools.holdout_validation, not in this export)"]
        status = PASS if n_total >= N_TOTAL_BAR else FAIL
        if status is FAIL:
            details.append(f"total {n_total} < {N_TOTAL_BAR}")
        if missing_matrix:
            status = FAIL if status is FAIL else UNMEASURED
            details.append("condition_matrix absent — per-condition n "
                           "unmeasurable")
        else:
            tested = (matrix.get("coverage") or {}).get("tested") or []
            short = [
                f"{name} n={matrix['cells'].get(name, {}).get('n', 0)}"
                for name in tested
                if (matrix.get("cells") or {}).get(name, {}).get("n", 0)
                < N_PER_CONDITION_BAR
            ]
            if short:
                status = FAIL
                details.append(
                    "tested condition(s) below "
                    f"{N_PER_CONDITION_BAR}: " + ", ".join(short))
            else:
                details.append(
                    f"all {len(tested)} tested conditions >= "
                    f"{N_PER_CONDITION_BAR}")
        lines.append(_line(1, "n >= 100 OOS, n >= 30 per tested condition",
                           status, "; ".join(details)))

    # --- line 2: expectancy in R ---------------------------------------
    avg_r = summary.get("average_r")
    if not isinstance(avg_r, (int, float)):
        lines.append(_line(2, "expectancy >= +0.05R", UNMEASURED,
                           "summary.average_r absent"))
    else:
        lines.append(_line(2, "expectancy >= +0.05R",
                           PASS if avg_r >= GRADE_BAR else FAIL,
                           f"average_r={avg_r:.4f} (bar {GRADE_BAR})"))

    # --- line 3: profit factor -----------------------------------------
    pf = summary.get("profit_factor")
    if not isinstance(pf, (int, float)):
        lines.append(_line(3, "profit factor >= 1.15", UNMEASURED,
                           "summary.profit_factor absent"))
    else:
        lines.append(_line(3, "profit factor >= 1.15",
                           PASS if pf >= PF_BAR else FAIL,
                           f"profit_factor={pf:.4f} (bar {PF_BAR})"))

    # --- line 4: bootstrap CI lower ------------------------------------
    ci_lower = bootstrap.get("ci_lower")
    if not isinstance(ci_lower, (int, float)):
        lines.append(_line(4, "bootstrap 95% CI lower > 0", UNMEASURED,
                           "research.bootstrap.ci_lower absent"))
    else:
        lines.append(_line(4, "bootstrap 95% CI lower > 0",
                           PASS if ci_lower > 0 else FAIL,
                           f"ci_lower={ci_lower:.4f}"))

    # --- line 5: P(exp <= 0) -------------------------------------------
    p_le0 = bootstrap.get("prob_expectancy_leq_zero")
    if not isinstance(p_le0, (int, float)):
        lines.append(_line(5, "P(expectancy <= 0) <= 0.20", UNMEASURED,
                           "research.bootstrap.prob_expectancy_leq_zero "
                           "absent"))
    else:
        lines.append(_line(5, "P(expectancy <= 0) <= 0.20",
                           PASS if p_le0 <= P_LEQ_ZERO_BAR else FAIL,
                           f"p_le0={p_le0:.4f} (bar {P_LEQ_ZERO_BAR})"))

    # --- line 6: drawdown as a fraction of the tested balance ----------
    max_dd = summary.get("max_drawdown")
    start = summary.get("starting_balance")
    if not isinstance(max_dd, (int, float)) or not isinstance(
            start, (int, float)) or not start:
        lines.append(_line(6, "max drawdown <= 20% of tested balance",
                           UNMEASURED,
                           "summary.max_drawdown/starting_balance absent"))
    else:
        fraction = float(max_dd) / float(start)
        lines.append(_line(6, "max drawdown <= 20% of tested balance",
                           PASS if fraction <= MAX_DD_FRACTION else FAIL,
                           f"max_drawdown={max_dd:.4f} currency / "
                           f"start={start:.2f} = {fraction:.2%} "
                           f"(bar {MAX_DD_FRACTION:.0%})"))

    # --- line 7: landmine ----------------------------------------------
    if missing_matrix or "landmine" not in matrix:
        lines.append(_line(7, "no landmine bucket", UNMEASURED,
                           "condition_matrix.landmine absent"))
    else:
        landmine = matrix.get("landmine") or {}
        breaches = landmine.get("breaches") or []
        lines.append(_line(7, "no landmine bucket",
                           FAIL if landmine.get("failed") else PASS,
                           (f"{len(breaches)} breach(es): "
                            + "; ".join(str(b) for b in breaches[:3]))
                           if landmine.get("failed")
                           else "no condition with n>=20 below -0.15R"))

    # --- lines 8/9: stress runs ----------------------------------------
    for number, name, key in (
        (8, "fees x1.5 + slippage 1 tick: PF > 1.00", "fees_x1_5_pf"),
        (9, "1-candle signal delay: PF > 1.00", "delay_1_candle_pf"),
    ):
        if isinstance(stress, dict) and isinstance(stress.get(key),
                                                   (int, float)):
            lines.append(_line(number, name,
                               PASS if stress[key] > 1.00 else FAIL,
                               f"{key}={stress[key]:.4f} (bar 1.00; "
                               "tools.stress_42 on the export's own "
                               "hash-verified window)"))
        else:
            lines.append(_line(number, name, UNMEASURED,
                               stress_note or
                               "no stress_42 evidence in this export"))

    # --- line 10: parameter neighbourhood ------------------------------
    sensitivity = research.get("sensitivity") or {}
    grid = sensitivity.get("cells")
    if not isinstance(grid, list) or not grid:
        lines.append(_line(10, "parameter neighbourhood: expectancy > 0",
                           UNMEASURED, "research.sensitivity.cells absent"))
    else:
        strict = [c for c in grid
                  if isinstance(c.get("atr_mult"), (int, float))
                  and isinstance(c.get("tp_r"), (int, float))
                  and abs(c["atr_mult"] - GRID_CENTRE)
                  <= GRID_CENTRE * GRID_STRICT_BAND + 1e-9
                  and abs(c["tp_r"] - GRID_CENTRE)
                  <= GRID_CENTRE * GRID_STRICT_BAND + 1e-9]
        bracket = strict
        band_label = "+-20%"
        if len(bracket) <= 1:
            # The 0.5-stepped grid cannot resolve +-20% around 2.0
            # (only the centre lies inside). Widen to the nearest
            # resolvable bracket and say so.
            bracket = [c for c in grid
                       if isinstance(c.get("atr_mult"), (int, float))
                       and isinstance(c.get("tp_r"), (int, float))
                       and abs(c["atr_mult"] - GRID_CENTRE)
                       <= GRID_CENTRE * GRID_NEAREST_BAND + 1e-9
                       and abs(c["tp_r"] - GRID_CENTRE)
                       <= GRID_CENTRE * GRID_NEAREST_BAND + 1e-9]
            band_label = "+-25% (nearest resolvable: grid steps 0.5)"
        empty = [c for c in bracket if not c.get("trades")]
        if not bracket:
            status, detail = UNMEASURED, "no grid cell inside any band"
        elif empty:
            status = UNMEASURED
            detail = (f"{len(empty)} cell(s) in {band_label} bracket traded "
                      f"0 times — expectancy undefined, cannot assert > 0")
        else:
            worst = min(bracket, key=lambda c: c.get("pnl")
                        if isinstance(c.get("pnl"), (int, float)) else -1e18)
            pnl = worst.get("pnl")
            status = PASS if isinstance(pnl, (int, float)) and pnl > 0 \
                else FAIL
            detail = (f"{band_label}: {len(bracket)} cell(s), worst "
                      f"atr={worst.get('atr_mult')} tp={worst.get('tp_r')} "
                      f"pnl={pnl} "
                      f"(stability_share={sensitivity.get('stability_share')})")
        lines.append(_line(10, "parameter neighbourhood: expectancy > 0",
                           status, detail))

    # --- line 11: deflated Sharpe at the registry's true trial count ----
    dsr = sensitivity.get("best_cell_dsr") or {}
    trials = registry_trials() if trials is None else trials
    dsr_source = "export best_cell_dsr (registry count matches grid)"
    dsr_measured = True
    if not dsr:
        dsr_measured = False
        lines.append(_line(11, "deflated Sharpe, PBO <= 0.25", UNMEASURED,
                           "research.sensitivity.best_cell_dsr absent"))
    elif not trials:
        dsr_measured = False
        lines.append(_line(11, "deflated Sharpe, PBO <= 0.25", UNMEASURED,
                           "experiment registry empty — true trial count "
                           "unmeasurable"))
    elif dsr.get("trials") != trials:
        # The export's DSR is priced at the grid's own cell count; the
        # line's number is the deflation at the REGISTRY's count.
        # Recompute, or stay UNMEASURED — never reuse the softer bar.
        recomputed, why = _recompute_dsr_at_registry(export, trials)
        if recomputed is None:
            dsr_measured = False
            lines.append(_line(
                11, "deflated Sharpe, PBO <= 0.25", UNMEASURED,
                f"export DSR priced at trials={dsr.get('trials')} "
                f"(grid), registry says {trials}; recompute failed: "
                f"{why}"))
        else:
            dsr = recomputed
            dsr_source = (
                f"recomputed at registry trials={trials} (grid "
                f"dispersion x {dsr['grid_trials_observed']} cells, "
                f"best cell re-run on the verified window)"
            )
    if dsr_measured:
        wins = summary.get("wins")
        n = summary.get("total_trades")
        proxy = trial_accounting.best_of_n_significance(
            wins or 0, trials, n or 0)
        significance = proxy.get("significance")
        verdict = str(dsr.get("verdict") or "")
        # Vocabulary check: backtesting.deflated_sharpe says "EDGE
        # SURVIVES DEFLATION" on success and "EDGE NOT ESTABLISHED"
        # on failure (the old check only matched "ESTABLISHED", which
        # silently failed every genuinely surviving DSR — measured
        # 2026-10-20 against the real verdict strings).
        verdict_upper = verdict.upper()
        established = (
            "SURVIVES" in verdict_upper
            or ("ESTABLISHED" in verdict_upper
                and "NOT" not in verdict_upper)
        )
        if significance is None:
            status, detail = UNMEASURED, proxy.get("reason", "no proxy")
        elif significance > PBO_BAR:
            status = FAIL
            detail = (f"proxy best-of-N={significance:.4f} > {PBO_BAR} "
                      f"at registry trials={trials} (proxy — not a full "
                      f"PBO); DSR verdict={verdict!r} [{dsr_source}]")
        elif not established:
            status = FAIL
            detail = (f"proxy={significance:.4f} ok but DSR verdict "
                      f"{verdict!r} (registry trials={trials}) "
                      f"[{dsr_source}]")
        else:
            status = PASS
            detail = (f"proxy best-of-N={significance:.4f} <= {PBO_BAR}, "
                      f"DSR {verdict!r}, trials={trials} "
                      f"[{dsr_source}]")
        lines.append(_line(11, "deflated Sharpe, PBO <= 0.25",
                           status, detail))

    return lines


def overall(lines):
    """ELIGIBLE only if every line PASSes; FAIL beats UNMEASURED."""
    statuses = {line["status"] for line in lines}
    if FAIL in statuses:
        return "FAIL"
    if UNMEASURED in statuses:
        return "NOT-ELIGIBLE (unmeasured)"
    return "ELIGIBLE"


def evaluate_file(path):
    export = json.loads(Path(path).read_text(encoding="utf-8"))
    stress_note = _merge_stress_sidecar(export, Path(path))
    lines = evaluate_export(export, stress_note=stress_note)
    return {
        "export": str(path),
        "symbol": export.get("symbol"),
        "mode": export.get("mode"),
        "experiment_id": export.get("experiment_id"),
        "lines": lines,
        "overall": overall(lines),
    }


def _print_result(result):
    print("=" * 74)
    print(f"§4.2 — {result['symbol']} {result['mode']}  "
          f"({Path(result['export']).name})")
    for line in result["lines"]:
        print(f"  L{line['line']:<2d} {line['status']:<11s} "
              f"{line['name']}")
        print(f"       {line['detail']}")
    print(f"  => {result['overall']}")
    print()


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Evaluate the §4.2 cell pass bar from run exports.")
    parser.add_argument("exports", nargs="*",
                        help="export JSON paths (default: the four "
                             "baseline cells)")
    parser.add_argument("--json", action="store_true",
                        help="print machine-readable JSON only")
    args = parser.parse_args(argv)

    paths = args.exports or [
        str(DATA_DIR / "backtests" / name) for name in DEFAULT_EXPORTS]

    results = []
    for path in paths:
        if not Path(path).is_file():
            print(f"export not found: {path}", file=sys.stderr)
            return 2
        try:
            results.append(evaluate_file(path))
        except (OSError, ValueError, KeyError) as error:
            print(f"unreadable export {path}: {error}", file=sys.stderr)
            return 2

    if args.json:
        print(json.dumps(results, indent=2))
    else:
        for result in results:
            _print_result(result)
        print("§4.2 verdicts: " + "; ".join(
            f"{r['symbol']} {r['mode']} = {r['overall']}" for r in results))

    # Exit contract: 0 only when every evaluated cell is live-eligible.
    return 0 if all(r["overall"] == "ELIGIBLE" for r in results) else 1


if __name__ == "__main__":
    raise SystemExit(main())
