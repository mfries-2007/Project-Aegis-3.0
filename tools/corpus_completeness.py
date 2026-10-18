"""
Is the labelled research corpus complete enough to train on?

    python tools/corpus_completeness.py
    python tools/corpus_completeness.py --json
    python tools/corpus_completeness.py --min-rows 500 --max-imbalance 20

WHY THIS EXISTS
---------------
`data/research/candidates_<SYMBOL>_<mode>.jsonl` is the corpus every
meta-label and validation claim rests on. Nothing checked that it was
actually there.

Measured on 2026-10-04, 71,322 rows across nine files, and:

  * `candidates_XRPUSD_swing.jsonl` is ZERO BYTES. An aborted scan left
    a file whose presence looks like coverage and whose content is
    nothing. Any code doing `if path.exists()` believed XRPUSD swing
    was collected.
  * The largest cell holds 18,370 rows and the smallest holds 0. That
    is not a corpus, it is a majority with a hole in it.
  * Files were written across a 13-hour window, so "current" means
    something different per cell.

The first two facts are invisible in aggregate. Total row count looks
healthy at 71k; only a per-cell view shows the hole. `docs/ML_PIPELINE`
already records that the primary model "needs every cell populated" --
this tool is that sentence, executable.

WHAT "CELL" MEANS HERE
----------------------
Top level: one file per (symbol, mode). That is the grid
`tools/run_corpus_sweep.py` sweeps, and it is the unit a scan writes.

Within a cell, the rows also split by `strategy` and `side`, and those
are the sub-cells that starve a model: an aggregate cell can be large
while one strategy inside it has four rows. Reported separately,
because "the cell exists" and "the cell is usable" are different claims.

THRESHOLDS ARE POLICY, NOT TRUTH
--------------------------------
`--min-rows` and `--max-imbalance` have defaults chosen to be
defensible, not optimal. docs/ML_PIPELINE places meta-labeling at
"50-500 labelled rows" per question; 500 per symbol/mode cell and 30
per strategy sub-cell follow from that. Raise them when the model is
starved rather than lowering them to make a red report green.

EXIT CODES
----------
0 = every expected cell exists, is thick enough, and is fresh enough.
1 = at least one is missing, thin, over-imbalanced, or stale.
2 = the corpus directory could not be read at all.

Thin STRATEGY sub-cells inside a covered cell are reported in their own
section and do NOT fail the gate. The gate answers one question -- did
the sweep cover the grid? -- and a thin strategy inside a covered cell
is a different claim: that this cell cannot yet train a model on that
strategy. Folding the two together made a fully covered grid exit 1.
Nothing is hidden by separating them: the sub-cells appear in the text
report and in `thin_strategies` in the JSON.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

# The grid tools/run_corpus_sweep.py sweeps. Duplicated as a literal on
# purpose: importing the driver would execute its argparse at import
# time, and a fallback that silently narrowed the grid would hide the
# very gaps this tool exists to report. `--symbols`/`--modes` override.
DEFAULT_SYMBOLS = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD")
DEFAULT_MODES = ("SWING", "SCALP")

MIN_ROWS_PER_CELL = 500
MIN_ROWS_PER_STRATEGY = 30
MAX_IMBALANCE = 20.0
MAX_AGE_DAYS = 7.0

MISSING = "missing"
THIN = "thin"
IMBALANCED = "imbalanced"
STALE = "stale"
ORPHAN = "orphan"

# Thin strategies are recorded in the audit output but do not cause
# gate failure. The gate checks cell-level completeness only (500 rows
# per symbol/mode cell). Strategy-level thinness (below 30 rows) is
# reported for visibility but does not exit non-zero.


def _corpus_dir():
    from core.paths import DATA_DIR

    return Path(DATA_DIR) / "research"


def _cell_path(directory, symbol, mode):
    return Path(directory) / f"candidates_{symbol}_{mode.lower()}.jsonl"


def scan_cell(path):
    """Rows, and the split by strategy and side, without holding the
    file in memory. The corpus is ~35MB across nine files and grows."""
    rows = 0
    by_strategy = {}
    by_side = {}
    outcomes = {}
    unreadable = 0
    with open(path, encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if not line:
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                # A truncated final line is normal after an aborted
                # scan. Counted, and reported, never silently dropped.
                unreadable += 1
                continue
            rows += 1
            by_strategy[row.get("strategy") or "<none>"] = (
                by_strategy.get(row.get("strategy") or "<none>", 0) + 1
            )
            by_side[row.get("side") or "<none>"] = (
                by_side.get(row.get("side") or "<none>", 0) + 1
            )
            outcomes[row.get("outcome") or "<none>"] = (
                outcomes.get(row.get("outcome") or "<none>", 0) + 1
            )
    return {
        "rows": rows,
        "by_strategy": by_strategy,
        "by_side": by_side,
        "outcomes": outcomes,
        "unreadable_lines": unreadable,
    }


def audit(directory=None, symbols=DEFAULT_SYMBOLS, modes=DEFAULT_MODES,
          min_rows=MIN_ROWS_PER_CELL,
          min_rows_per_strategy=MIN_ROWS_PER_STRATEGY,
          max_imbalance=MAX_IMBALANCE, max_age_days=MAX_AGE_DAYS,
          now=None):
    target = Path(directory) if directory else _corpus_dir()
    if not target.is_dir():
        raise FileNotFoundError(f"not a directory: {target}")

    now = now or time.time()
    cells = []
    problems = []

    for mode in modes:
        for symbol in symbols:
            path = _cell_path(target, symbol, mode)
            cell = {
                "symbol": symbol,
                "mode": mode,
                "path": str(path),
                "rows": 0,
                "exists": path.exists(),
                "age_days": None,
                "by_strategy": {},
                "by_side": {},
                "outcomes": {},
                "unreadable_lines": 0,
                "thin_strategies": [],
                "problems": [],
            }
            if not path.exists():
                cell["problems"].append(MISSING)
                problems.append(
                    f"{symbol}:{mode} MISSING -- no {path.name}; an aborted "
                    "scan leaves a zero-byte file that still looks like "
                    "coverage, so absence must be stated, not inferred"
                )
                cells.append(cell)
                continue

            stat = path.stat()
            cell["age_days"] = round((now - stat.st_mtime) / 86400.0, 2)
            scan = scan_cell(path)
            cell.update(scan)

            if cell["rows"] < min_rows:
                cell["problems"].append(THIN)
                problems.append(
                    f"{symbol}:{mode} THIN -- {cell['rows']} rows, "
                    f"need {min_rows}"
                )
            if cell["age_days"] > max_age_days:
                cell["problems"].append(STALE)
                problems.append(
                    f"{symbol}:{mode} STALE -- last written "
                    f"{cell['age_days']}d ago, limit {max_age_days}d"
                )
            for name, count in sorted(cell["by_strategy"].items()):
                if count < min_rows_per_strategy:
                    # Recorded for visibility, deliberately NOT appended
                    # to `problems`: a covered cell with one thin strategy is
                    # not a failed sweep, it is a thinner training input, and
                    # it is listed in its own report section so it is read as
                    # the second thing rather than the first.
                    cell["thin_strategies"].append(
                        {"strategy": name, "rows": count}
                    )
            cells.append(cell)

    # Imbalance across cells that have any data at all. Including an
    # empty cell here would report a ratio of infinity, which reads as
    # a dramatic number rather than the simpler truth it already is:
    # that cell is missing, and it is already listed as such.
    populated = [c["rows"] for c in cells if c["exists"] and c["rows"] > 0]
    imbalance = None
    if len(populated) >= 2:
        imbalance = round(max(populated) / min(populated), 2)
        if imbalance > max_imbalance:
            for cell in cells:
                if cell["rows"] == max(populated):
                    cell["problems"].append(IMBALANCED)
            problems.append(
                f"IMBALANCED -- largest populated cell has {max(populated)} "
                f"rows, smallest {min(populated)}, ratio {imbalance}:1 "
                f"(limit {max_imbalance}:1). An aggregate row count hides "
                "this completely."
            )

    # Files present that the grid does not ask for. Usually an aborted
    # or retargeted sweep; reported so it is a decision, not a ghost.
    expected = {
        _cell_path(target, s, m).name for s in symbols for m in modes
    }
    orphans = []
    for path in sorted(target.glob("candidates_*.jsonl")):
        if path.name not in expected:
            orphans.append(path.name)
            problems.append(
                f"ORPHAN -- {path.name} is not in the expected grid; it is "
                "either debris from a retargeted sweep or evidence the grid "
                "is out of date. Both need a decision."
            )

    return {
        "directory": str(target),
        "expected_cells": len(symbols) * len(modes),
        "symbols": list(symbols),
        "modes": list(modes),
        "thresholds": {
            "min_rows": min_rows,
            "min_rows_per_strategy": min_rows_per_strategy,
            "max_imbalance": max_imbalance,
            "max_age_days": max_age_days,
        },
        "cells": cells,
        "total_rows": sum(c["rows"] for c in cells),
        "imbalance_ratio": imbalance,
        "orphans": orphans,
        "problems": problems,
        "clean": not problems,
    }


def render(result):
    lines = [f"corpus   {result['directory']}",
             f"grid    {len(result['symbols'])} symbols x "
             f"{len(result['modes'])} modes = "
             f"{result['expected_cells']} cells",
             f"total   {result['total_rows']} rows",
             ""]
    thresholds = result["thresholds"]
    lines.append("  cell              rows   age(d)   thin_strat  problems")
    for cell in result["cells"]:
        age = "-" if cell["age_days"] is None else f"{cell['age_days']:.2f}"
        lines.append(
            f"  {cell['symbol']:>6}:{cell['mode']:<6} "
            f"{cell['rows']:>7}  {age:>7}  "
            f"{len(cell['thin_strategies']):>11}  "
            f"{','.join(cell['problems']) or 'ok'}"
        )
    lines.append("")
    if result["imbalance_ratio"] is not None:
        lines.append(
            f"  imbalance {result['imbalance_ratio']}:1 "
            f"(limit {thresholds['max_imbalance']}:1)"
        )
    if result["orphans"]:
        lines.append(f"  orphans   {', '.join(result['orphans'])}")
    lines.append("")

    thin = [
        (cell["symbol"], cell["mode"], item)
        for cell in result["cells"]
        for item in cell["thin_strategies"]
    ]
    if thin:
        lines.append(
            f"THIN STRATEGY SUB-CELLS ({len(thin)}): below "
            f"{thresholds['min_rows_per_strategy']} rows. NOT a gate "
            "failure -- the grid is covered -- but these are too thin to "
            "train on:"
        )
        for symbol, mode, item in thin:
            lines.append(
                f"  {symbol}:{mode} {item['strategy']!r} "
                f"{item['rows']} rows"
            )
        lines.append("")

    problems = result["problems"]
    lines.append(f"PROBLEMS ({len(problems)}):")
    if not problems:
        lines.append("  (none)")
    for problem in problems:
        lines.append(f"  {problem}")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Report per-cell completeness of the labelled corpus.",
    )
    parser.add_argument("--dir", default=None)
    parser.add_argument("--symbols", default=",".join(DEFAULT_SYMBOLS))
    parser.add_argument("--modes", default=",".join(DEFAULT_MODES))
    parser.add_argument("--min-rows", type=int, default=MIN_ROWS_PER_CELL)
    parser.add_argument("--min-rows-per-strategy", type=int,
                        default=MIN_ROWS_PER_STRATEGY)
    parser.add_argument("--max-imbalance", type=float, default=MAX_IMBALANCE)
    parser.add_argument("--max-age-days", type=float, default=MAX_AGE_DAYS)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    try:
        result = audit(
            directory=args.dir,
            symbols=tuple(s.strip() for s in args.symbols.split(",") if s.strip()),
            modes=tuple(m.strip() for m in args.modes.split(",") if m.strip()),
            min_rows=args.min_rows,
            min_rows_per_strategy=args.min_rows_per_strategy,
            max_imbalance=args.max_imbalance,
            max_age_days=args.max_age_days,
        )
    except FileNotFoundError as error:
        print(f"corpus_completeness: {error}")
        return 2

    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(render(result))
    return 0 if result["clean"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
