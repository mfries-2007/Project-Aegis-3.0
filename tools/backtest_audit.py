"""
Audit the backtest exports already sitting in data/backtests.

    python tools/backtest_audit.py
    python tools/backtest_audit.py --json
    python tools/backtest_audit.py --dir data/backtests

WHY THIS EXISTS
---------------
A backtest export is a number with no provenance attached. Nothing in
the repo asks whether a published result is still trustworthy, so the
failure mode is silent: an export from before the fee model was
recorded looks exactly like one from today, and the two are not
comparable.

That is not hypothetical here. Four exports carry NO cost_model block at
all, so it is not recorded anywhere in them what fee rate produced the
result -- and three of those four show a POSITIVE net P&L. The most
attractive numbers in the directory are exactly the ones nobody can
audit.

THE FOUR CHECKS
---------------
1. COST MODEL RECORDED. An export without cost_model cannot say what it
   charged. Its profitability is unauditable, whatever it says.

2. FEE TIER MATCHES NOW. Every export here was taken at Delta's LIST
   taker rate. If the configured tier ever moves off list (it will, once
   the measured tier earns its keep), every one of these numbers
   silently becomes non-comparable with new ones. Reported, never
   rewritten.

3. NOT AN EMPTY RUN. A zero-trade export is a failed run, not a result.
   One is currently sitting in a file named `_latest`.

4. CODE REVISION MATCHES. Newer exports carry a code_fingerprint. An
   export taken on a different revision of the decision path is not
   evidence about the code running today.

EXIT CODES
----------
0 = every export passed, or only informational findings.
1 = at least one export cannot be audited (no cost_model, or an empty
    run presented as a result). This is a real defect in the output, not
    a warning.
2 = the directory could not be read at all.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# Delta India list taker: 0.05% + 18% GST. The rate every export in
# data/backtests was taken at. If this ever moves, the tier check fires.
LIST_TAKER_RATE = 0.00059

AUDITABLE = "auditable"
UNAUDITABLE = "unauditable"
EMPTY = "empty_run"
STALE_CODE = "stale_code"
OK = "ok"


def _load(path):
    try:
        with open(path, encoding="utf-8") as handle:
            return json.load(handle)
    except Exception as error:  # noqa: BLE001 - a broken file is a finding
        return {"__error__": f"{type(error).__name__}: {error}"}


def _trade_count(summary):
    """Trades in this export, or None when the field is genuinely absent.

    0 and "absent" are different facts and must not collapse into each
    other. ``(long + short) or None`` turns a real ZERO-trade run into
    None, so an empty run would read as "we do not know how many trades"
    and sail past the empty-run check -- which is precisely the export
    that is not a result.
    """
    if not isinstance(summary, dict):
        return None
    if summary.get("total_trades") is not None:
        return summary["total_trades"]
    long_trades = summary.get("long_trades")
    short_trades = summary.get("short_trades")
    if long_trades is None and short_trades is None:
        return None
    return (long_trades or 0) + (short_trades or 0)


def audit_file(path, current_fingerprint=None):
    """One export, and what can and cannot be said about it."""
    data = _load(path)
    out = {
        "file": path.name,
        "modified": None,
        "verdict": OK,
        "problems": [],
        "notes": [],
        "cost_model": None,
        "trades": None,
        "net_pnl": None,
        "fee_share_of_move": None,
        "profit_factor": None,
        "code_revision_short": None,
        "code_matches_now": None,
    }
    try:
        out["modified"] = time.strftime(
            "%Y-%m-%d %H:%M", time.localtime(os.path.getmtime(path))
        )
    except OSError:
        pass
    if "__error__" in data:
        out["verdict"] = UNAUDITABLE
        out["problems"].append(f"unreadable: {data['__error__']}")
        return out

    summary = data.get("summary") or {}
    cost_model = data.get("cost_model")
    out["cost_model"] = cost_model
    out["trades"] = _trade_count(summary)
    out["net_pnl"] = summary.get("net_pnl")
    out["fee_share_of_move"] = summary.get("fee_share_of_move")
    out["profit_factor"] = summary.get("profit_factor")

    # 1. Can anyone tell what this was charged?
    if not cost_model:
        out["verdict"] = UNAUDITABLE
        out["problems"].append(
            "no cost_model block: the fee rate that produced this result "
            "is recorded nowhere in the file, so its profitability cannot "
            "be audited"
        )
        if (out["net_pnl"] or 0) > 0:
            out["problems"].append(
                "AND IT SHOWS A POSITIVE NET P&L -- this is an "
                "attractive number nobody can check"
            )

    # 2. Does the fee tier still match the configured one?
    entry_rate = (cost_model or {}).get("entry_taker_rate")
    if entry_rate is not None:
        if abs(float(entry_rate) - LIST_TAKER_RATE) > 1e-12:
            out["notes"].append(
                f"taken at taker rate {entry_rate}, which is NOT the "
                f"current list rate {LIST_TAKER_RATE} -- a discount was "
                "applied and is not comparable with list-rate exports"
            )

    # 3. Is it a run at all?
    if out["trades"] == 0:
        out["verdict"] = EMPTY
        out["problems"].append(
            "zero trades: this is a failed or empty run sitting in a "
            "file named _latest, not a result"
        )

    # 4. Was it produced by the code running now?
    fingerprint = data.get("code_fingerprint") or {}
    revision = fingerprint.get("revision_short")
    out["code_revision_short"] = revision
    if revision and current_fingerprint:
        out["code_matches_now"] = (
            revision == current_fingerprint.get("revision_short")
        )
        if not out["code_matches_now"]:
            out["notes"].append(
                f"produced on revision {revision}, current is "
                f"{current_fingerprint.get('revision_short')} -- not "
                "evidence about the code running today"
            )
    elif not revision:
        out["notes"].append(
            "no code_fingerprint: predates revision stamping, so it "
            "cannot be attributed to a code state at all"
        )
    return out


def audit_directory(directory=None, current_fingerprint=None):
    from core.paths import DATA_DIR

    target = Path(directory or (DATA_DIR / "backtests"))
    if not target.is_dir():
        raise FileNotFoundError(f"not a directory: {target}")
    files = sorted(target.glob("*_latest.json"))
    rows = [audit_file(path, current_fingerprint) for path in files]
    counts = {}
    for row in rows:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    return {
        "directory": str(target),
        "exports": len(rows),
        "counts": counts,
        "rows": rows,
        # 1 only for a genuine defect: unauditable, empty, or unreadable.
        "informational_only": not any(
            row["verdict"] in (UNAUDITABLE, EMPTY) for row in rows
        ),
    }


def render(result):
    lines = []
    lines.append("BACKTEST EXPORT AUDIT")
    lines.append("=" * 78)
    lines.append(f"  directory  {result['directory']}")
    lines.append(f"  exports    {result['exports']}")
    lines.append("")
    header = f"{'export':34s} {'verdict':12s} {'trades':>7s} {'net_pnl':>9s} {'fee%move':>9s}"
    lines.append(header)
    lines.append("-" * 78)
    for row in result["rows"]:
        net = row["net_pnl"]
        lines.append(
            f"{row['file']:34s} {row['verdict']:12s} "
            f"{str(row['trades'] if row['trades'] is not None else '-'):>7s} "
            f"{('%.2f' % net) if isinstance(net, (int, float)) else '-':>9s} "
            f"{str(row['fee_share_of_move'] if row['fee_share_of_move'] is not None else '-'):>9s}"
        )
        for problem in row["problems"]:
            lines.append(f"    !! {problem}")
        for note in row["notes"]:
            lines.append(f"    -- {note}")
    lines.append("")
    counts = result["counts"]
    lines.append(
        "  summary: "
        + ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))
    )
    lines.append("")
    if result["informational_only"]:
        lines.append("  Every export carries a cost_model and has trades.")
        lines.append(
            "  Note that a recorded cost_model still does not make a "
            "result GOOD;"
        )
        lines.append(
            "  it makes it AUDITABLE. Read the profit factor and fee "
            "share."
        )
    else:
        lines.append("  NOT ALL EXPORTS ARE AUDITABLE.")
        lines.append(
            "  An export you cannot audit is not evidence, however "
            "attractive it"
        )
        lines.append(
            "  looks. Re-run those to get a cost_model, or delete them "
            "so they stop"
        )
        lines.append("  being read as results.")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Audit completed backtest exports for trustworthiness.",
    )
    parser.add_argument("--dir", help="directory of *_latest.json exports")
    parser.add_argument("--json", action="store_true", help="raw JSON")
    args = parser.parse_args(argv)

    try:
        from core.code_fingerprint import code_fingerprint

        fingerprint = code_fingerprint()
    except Exception:  # noqa: BLE001
        fingerprint = None

    try:
        result = audit_directory(args.dir, fingerprint)
    except FileNotFoundError as error:
        print("backtest_audit:", error)
        return 2

    print(json.dumps(result, indent=2, default=str) if args.json
          else render(result))
    return 0 if result["informational_only"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
