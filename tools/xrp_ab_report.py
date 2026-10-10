"""XRP exit-model A/B — fee share, PF and drawdown, run against a baseline.

WHY THIS EXISTS
---------------
`decision/exit_policy.py` gave AEGIS two exit models (binary SL/TP vs
managed trailing/break-even/partial) and `AEGIS_TRAIL_ATR_MULT`,
`AEGIS_BREAKEVEN_AT_R` and `AEGIS_PARTIAL_FRACTIONS` to state a managed
parameter set without editing code. What it did NOT have is a way to read
two runs of the same leg side by side and answer the only question that
matters before the venue-side trailing stop is switched on:

    did the managed exits beat the binary exits on fee share, PF and
    drawdown — on the same window, the same cost model, the same code?

Two export files already carry everything needed (summary, expectancy CI,
exit_policy provenance, per-strategy stats). Comparing them by eye is how
"managed looked fine" gets asserted off two numbers that came from
different windows; this prints the comparison with the provenance that
makes the two files comparable (candle count, cost model, code
fingerprint) or refuses to.

Usage
-----
    python -X utf8 -m tools.xrp_ab_report --symbol XRPUSD --mode SWING
    python -X utf8 -m tools.xrp_ab_report --symbol XRPUSD --mode SWING \
        --baseline data/backtests/XRPUSD_SWING_binary_2026-10-09.json
    python -X utf8 -m tools.xrp_ab_report --symbol XRPUSD --mode SCALP --json out.json

Defaults: the CANDIDATE is `data/backtests/<SYMBOL>_<MODE>_latest.json`
(what just ran), the BASELINE is the newest `*_binary_*.json` export for
the same symbol and mode. Read-only: it never writes an export or an
experiment record.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.paths import DATA_DIR  # noqa: E402

BACKTESTS = Path(DATA_DIR) / "backtests"

# The metrics the gate is decided on, and which direction is better.
# "lower" metrics are better when smaller (fee share, drawdown, turnover).
GATED_METRICS = (
    ("total_trades", "trades", None),
    ("win_rate", "win rate %", "higher"),
    ("profit_factor", "profit factor", "higher"),
    ("net_pnl", "net", "higher"),
    ("gross_pnl", "gross", "higher"),
    ("total_fees", "fees", "lower"),
    ("fee_per_trade", "fee/trade", "lower"),
    ("fee_share_of_move", "fee share %", "lower"),
    ("max_drawdown", "max DD", "lower"),
    ("expectancy", "expectancy", "higher"),
    ("turnover", "turnover x", "lower"),
)


def load_export(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def metrics(doc):
    """The comparison row for one export — flat, JSON-safe, comparable."""
    summary = doc.get("summary") or {}
    ci = doc.get("expectancy_ci") or {}
    policy = doc.get("exit_policy") or {}
    row = {key: summary.get(key) for key, _, _ in GATED_METRICS}
    row.update(
        {
            "symbol": doc.get("symbol"),
            "mode": doc.get("mode"),
            "candles": doc.get("candles"),
            "exit_model": policy.get("exit_model"),
            "trail_atr_mult": policy.get("trail_atr_mult"),
            "breakeven_at_r": policy.get("breakeven_at_r"),
            "partial_fractions": policy.get("partial_fractions"),
            "round_trip_rate": (doc.get("cost_model") or {}).get("round_trip_rate"),
            "candle_hash": (doc.get("dataset_manifest") or {}).get("candle_hash"),
            "code_fingerprint": (doc.get("code_fingerprint") or {}).get("fingerprint"),
            "experiment_id": doc.get("experiment_id"),
            "expectancy_ci_lower": ci.get("ci_lower"),
            "expectancy_ci_upper": ci.get("ci_upper"),
            "prob_expectancy_leq_zero": ci.get("prob_expectancy_leq_zero"),
            "strategies": {
                name: {
                    "trades": (stats or {}).get("trades"),
                    "win_rate": (stats or {}).get("win_rate"),
                    "profit_factor": (stats or {}).get("profit_factor"),
                    "pnl": (stats or {}).get("pnl"),
                    "fees": (stats or {}).get("fees"),
                }
                for name, stats in (doc.get("strategy_stats") or {}).items()
            },
        }
    )
    return row


def comparability(candidate, baseline):
    """What has to match for the two numbers to be the same measurement."""
    problems = []
    if candidate.get("candles") != baseline.get("candles"):
        problems.append(
            f"candle count {candidate.get('candles')} vs {baseline.get('candles')}"
        )
    if candidate.get("candle_hash") != baseline.get("candle_hash"):
        problems.append("dataset hash differs (different tape)")
    if candidate.get("round_trip_rate") != baseline.get("round_trip_rate"):
        problems.append(
            f"round trip rate {candidate.get('round_trip_rate')} vs "
            f"{baseline.get('round_trip_rate')} (different cost model)"
        )
    if (
        candidate.get("code_fingerprint")
        and baseline.get("code_fingerprint")
        and candidate["code_fingerprint"] != baseline["code_fingerprint"]
    ):
        problems.append("code fingerprint differs (code moved between runs)")
    return problems


def deltas(candidate, baseline):
    """Per-metric change, plus whether it is an improvement."""
    out = []
    for key, label, better in GATED_METRICS:
        cand = candidate.get(key)
        base = baseline.get(key)
        if cand is None or base is None:
            out.append((label, base, cand, None, None))
            continue
        try:
            change = float(cand) - float(base)
        except (TypeError, ValueError):
            out.append((label, base, cand, None, None))
            continue
        verdict = None
        if better == "higher":
            verdict = change > 0
        elif better == "lower":
            verdict = change < 0
        out.append((label, base, cand, change, verdict))
    return out


def _fmt(value):
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return f"{value:,.4f}".rstrip("0").rstrip(".")
    return str(value)


def format_report(candidate, baseline, cand_path, base_path, problems=None):
    lines = []
    lines.append("=" * 78)
    lines.append(
        f"XRP EXIT A/B — {candidate.get('symbol')} {candidate.get('mode')}"
    )
    lines.append("=" * 78)
    lines.append(f"candidate  {cand_path}")
    lines.append(
        f"           exit_model={candidate.get('exit_model')} "
        f"trail_atr_mult={candidate.get('trail_atr_mult')} "
        f"breakeven_at_r={candidate.get('breakeven_at_r')} "
        f"partials={candidate.get('partial_fractions')}"
    )
    lines.append(f"baseline   {base_path}")
    lines.append(
        f"           exit_model={baseline.get('exit_model')} "
        f"trail_atr_mult={baseline.get('trail_atr_mult')} "
        f"breakeven_at_r={baseline.get('breakeven_at_r')} "
        f"partials={baseline.get('partial_fractions')}"
    )
    lines.append(f"candles    {candidate.get('candles')}")
    if problems:
        lines.append("")
        lines.append("  NOT LIKE-FOR-LIKE:")
        for problem in problems:
            lines.append(f"    - {problem}")
    lines.append("")
    lines.append(
        f"  {'metric':<13}{'baseline':>13}{'candidate':>13}{'change':>13}  verdict"
    )
    improved = regressed = 0
    for label, base, cand, change, verdict in deltas(candidate, baseline):
        change_text = "n/a" if change is None else f"{change:+,.4f}"
        if verdict is True:
            mark = "better"
            improved += 1
        elif verdict is False:
            mark = "WORSE"
            regressed += 1
        else:
            mark = ""
        lines.append(
            f"  {label:<13}{_fmt(base):>13}{_fmt(cand):>13}{change_text:>13}  {mark}"
        )
    lines.append("")
    lines.append(
        f"  {improved} metric(s) better, {regressed} worse "
        f"(direction per metric; trades is informational)"
    )
    ci_low = candidate.get("expectancy_ci_lower")
    ci_high = candidate.get("expectancy_ci_upper")
    if ci_low is not None and ci_high is not None:
        lines.append(
            f"  expectancy 95% CI {ci_low:+.4f} .. {ci_high:+.4f}  "
            f"P(expectancy <= 0) = {candidate.get('prob_expectancy_leq_zero')}"
        )
        if ci_high <= 0:
            lines.append(
                "  CI is entirely at or below zero: the sample shows no edge."
            )
    strategies = candidate.get("strategies") or {}
    if strategies:
        lines.append("")
        lines.append(f"  {'strategy':<20}{'trades':>8}{'WR%':>8}{'PF':>9}{'net':>11}")
        for name, row in sorted(strategies.items()):
            lines.append(
                f"  {name:<20}{_fmt(row.get('trades')):>8}"
                f"{_fmt(row.get('win_rate')):>8}"
                f"{_fmt(row.get('profit_factor')):>9}"
                f"{_fmt(row.get('pnl')):>11}"
            )
    return "\n".join(lines)


def newest_baseline(symbol, mode):
    pattern = f"{symbol}_{mode}_binary_*.json"
    found = sorted(BACKTESTS.glob(pattern))
    return found[-1] if found else None


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--symbol", default="XRPUSD")
    ap.add_argument("--mode", default="SWING")
    ap.add_argument("--candidate", default="")
    ap.add_argument("--baseline", default="")
    ap.add_argument("--json", default="", help="write the metrics + deltas here")
    args = ap.parse_args(argv)

    cand_path = Path(
        args.candidate
        or BACKTESTS / f"{args.symbol}_{args.mode}_latest.json"
    )
    if not cand_path.exists():
        print(f"no candidate export at {cand_path}")
        return 1
    if args.baseline:
        base_path = Path(args.baseline)
    else:
        base_path = newest_baseline(args.symbol, args.mode)
    if base_path is None or not Path(base_path).exists():
        print(
            f"no baseline export for {args.symbol} {args.mode} "
            f"(expected {args.symbol}_{args.mode}_binary_<date>.json)"
        )
        return 1

    candidate = metrics(load_export(cand_path))
    baseline = metrics(load_export(base_path))
    problems = comparability(candidate, baseline)

    print(format_report(candidate, baseline, cand_path, Path(base_path), problems))

    if args.json:
        Path(args.json).write_text(
            json.dumps(
                {
                    "candidate_path": str(cand_path),
                    "baseline_path": str(base_path),
                    "candidate": candidate,
                    "baseline": baseline,
                    "comparability_problems": problems,
                    "deltas": [
                        {
                            "metric": label,
                            "baseline": base,
                            "candidate": cand,
                            "change": change,
                            "better": verdict,
                        }
                        for label, base, cand, change, verdict in deltas(
                            candidate, baseline
                        )
                    ],
                },
                indent=2,
                default=str,
            ),
            encoding="utf-8",
        )
        print(f"\nwrote {args.json}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
