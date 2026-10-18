"""Run the R-4 corpus sweep: 4 symbols x 2 modes.

WHY A DRIVER
------------
`tools/research_scan.py` already takes --symbol/--mode/--write. This
only sequences the eight combinations so the sweep survives a long
unattended run, and so BTCUSD SWING is APPENDED rather than
overwritten: `data/research/candidates_BTCUSD_swing.jsonl` already
holds 278KB of labelled candidates and a plain --write would destroy
them. Losing a corpus to a re-run is the exact failure the recorder's
own per-symbol/mode comment says it was written to stop.

Sequential, never parallel: `machine_guard` admits one engine run on
this box, and these are ~90% CPU each.

WHY --candles IS BOUNDED BY DEFAULT
----------------------------------
ResearchRecorder flushes its corpus at the END of a run, so a run
that is killed writes NOTHING. Measured on this box: ~9ms/candle
uncontended, so the full 138k archive is ~21 minutes per symbol-mode,
and a session-level kill at 65% discards all of it. R-4's stated bar
is "at least 50k candles per symbol"; 50k costs ~8 minutes and
COMPLETES, which a 138k run does not reliably do. Raise it with
--candles 0 (whole archive) when the machine is free and the session
is stable.

Usage:
    python -X utf8 -m tools.run_corpus_sweep
    python -X utf8 -m tools.run_corpus_sweep --only ETHUSD:SWING
    python -X utf8 -m tools.run_corpus_sweep --candles 0   # full archive
"""

import argparse
import os
import subprocess
import sys
import time

RESEARCH_DIR = os.path.join("data", "research")
SYMBOLS = ("BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD")
MODES = ("SWING", "SCALP")

# Existing corpora must not be destroyed by this sweep.
PRESERVE = {("BTCUSD", "SWING")}


def corpus_path(symbol, mode):
    return os.path.join(
        RESEARCH_DIR, f"candidates_{symbol}_{mode.lower()}.jsonl"
    )


def existing_candidates(path):
    if not os.path.exists(path):
        return 0
    with open(path, encoding="utf-8") as handle:
        return sum(1 for line in handle if line.strip())


def run_one(symbol, mode, candles, dry_run=False):
    path = corpus_path(symbol, mode)
    before = existing_candidates(path)
    append = (symbol, mode) in PRESERVE and before > 0
    cmd = [
        sys.executable, "-X", "utf8", "-m", "tools.research_scan",
        "--symbol", symbol, "--mode", mode, "--write",
    ]
    if candles:
        cmd += ["--candles", str(candles)]
    if append:
        cmd.append("--append")
    label = f"{symbol} {mode}"
    print(f"\n{'=' * 70}\n{label}  ->  {path}")
    print(f"  before={before:,} candidates   mode={'append' if append else 'replace'}")
    print(f"  {' '.join(cmd)}\n{'=' * 70}", flush=True)
    if dry_run:
        return 0
    start = time.time()
    proc = subprocess.run(cmd)
    elapsed = time.time() - start
    after = existing_candidates(path)
    print(
        f"\n[{label}] exit={proc.returncode} in {elapsed / 60:.1f} min"
        f"   candidates {before:,} -> {after:,}  (+{after - before:,})",
        flush=True,
    )
    return proc.returncode


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--only", help="run just SYMBOL:MODE, e.g. ETHUSD:SWING")
    parser.add_argument(
        "--candles", type=int, default=50000,
        help="candles per run; 0 = whole archive (see module docstring)",
    )
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    if args.only:
        symbol, _, mode = args.only.partition(":")
        jobs = [(symbol.strip(), mode.strip().upper())]
    else:
        jobs = [(s, m) for m in MODES for s in SYMBOLS]

    print(f"CORPUS SWEEP: {len(jobs)} run(s)")
    for symbol, mode in jobs:
        path = corpus_path(symbol, mode)
        have = existing_candidates(path)
        if args.dry_run:
            try:
                from market_data.candle_service import CandleService

                count = len(
                    CandleService().load(
                        symbol=symbol, resolution="1m"
                    ) or []
                )
            except Exception as error:  # noqa: BLE001 - planning only
                count = f"?({type(error).__name__})"
        else:
            count = "-"
        print(
            f"  {symbol:8} {mode:6} 1m_candles={str(count):>9}"
            f"  existing_candidates={have:,}"
            f"  mode={'append' if (symbol, mode) in PRESERVE and have else 'replace'}"
        )

    failures = []
    for symbol, mode in jobs:
        code = run_one(symbol, mode, args.candles, dry_run=args.dry_run)
        if code != 0:
            failures.append(f"{symbol}:{mode} (exit {code})")

    print(f"\n{'=' * 70}\nSWEEP COMPLETE")
    print(f"  runs={len(jobs)}  failures={len(failures)}")
    for item in failures:
        print(f"  FAILED {item}")
    return 1 if failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
