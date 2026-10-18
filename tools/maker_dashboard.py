"""
Live maker dashboard: what the maker lever is actually doing, per strategy.

    python -X utf8 -m tools.maker_dashboard
    python -X utf8 -m tools.maker_dashboard --watch --interval 5
    python -X utf8 -m tools.maker_dashboard --json

WHY A STANDALONE DASHBOARD
--------------------------
app/widgets/terminal/maker_panel.py already renders a maker panel, and it
is deliberately NOT reused or edited here. That file is owned by another
thread and is mid-change; coupling a new tool to it would make the tool
fail whenever that panel does, for reasons that have nothing to do with
the event log. This reads the same file the panel does
(data/execution/maker_events.jsonl) through decision/maker_trial.py, so
the two views agree on the numbers without sharing an owner.

THREE COLUMNS, THREE DIFFERENT QUESTIONS
----------------------------------------
Fill rate, adverse selection and fee drag answer different questions and
any two of them can look good while the third is a disaster:

    fill rate      did the rest fill? Nothing about WHAT it filled into.
    adverse        did the market keep going against us after it did?
                   A rest only fills when price trades through the level,
                   so some adverse movement is structural, not a
                   selection failure. The threshold is what separates
                   the two.
    fee drag       what did the fills cost against a taker baseline?
                   Positive means the lever paid for itself.

A strategy with a 90% fill rate and 0.8 ATR of adverse movement is
losing money and the fill rate is hiding it. That combination is the
reason this dashboard prints all three next to each other instead of
letting any one of them stand alone.

THE GATE IS VISIBLE, NOT ASSUMED
--------------------------------
The verdict column is decision/maker_trial.py's, which refuses to issue
one until a strategy has 30 FILLED rests. Until then the column reads
SUPPRESSED with the shortfall shown. The dashboard never displays a
fill rate as a verdict, because a fill rate over a handful of rests is
a number, not a conclusion.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from decision.maker_evidence import load_events  # noqa: E402
from decision.maker_trial import (  # noqa: E402
    MIN_FILLS_PER_STRATEGY,
    STATUS_SUPPRESSED,
    _load_candles_from_events,
    trial_rows,
)

WIDTH = 112
# Column widths. Kept in one place because the header and every row are
# built from them -- a header assembled with different literals than the
# rows is how a table ends up printing "fillsfill rate".
COL_STRATEGY = 16
_COL_COUNTS = 7
COL_RATE = 24
COL_ADVERSE = 11
COL_DRAG = 12


def _cell(value, width, align="<"):
    return f"{str(value):{align}{width}}"


def _bar(fraction, width=10):
    """A plain-ASCII meter. Unicode block glyphs render inconsistently
    across the Windows consoles this project runs on."""
    fraction = 0.0 if fraction is None else max(0.0, min(1.0, fraction))
    filled = int(round(fraction * width))
    return "#" * filled + "." * (width - filled)


def render(rows, min_fills=MIN_FILLS_PER_STRATEGY, stamp=None):
    """One screen. Returns a list of lines so callers can print, test, or
    diff them without capturing stdout."""
    lines = []
    lines.append("=" * WIDTH)
    title = "MAKER LEVER — LIVE DASHBOARD"
    if stamp:
        title = f"{title}  (as of {stamp})"
    lines.append(title.center(WIDTH))
    lines.append("=" * WIDTH)

    if not rows:
        lines.append("")
        lines.append("  No maker rests recorded yet.")
        lines.append("  The event log has produced no evidence to show.")
        lines.append("=" * WIDTH)
        return lines

    ready = [row for row in rows if row["gate_satisfied"]]
    lines.append("")
    lines.append(
        f"  {len(rows)} strategies    {len(ready)} past the "
        f"{min_fills}-fill gate    "
        f"{sum(row['placed'] for row in rows)} rests    "
        f"{sum(row['filled'] for row in rows)} fills"
    )
    lines.append("")

    # Header
    lines.append(
        "  "
        + _cell("strategy", COL_STRATEGY)
        + _cell("rests", _COL_COUNTS, ">")
        + _cell("fills", _COL_COUNTS, ">")
        + " " + _cell("fill rate", COL_RATE)
        + _cell("adverse", COL_ADVERSE, ">")
        + _cell("fee drag", COL_DRAG, ">")
        + "  verdict"
    )
    lines.append("  " + "-" * (WIDTH - 4))

    for row in rows:
        rate = row["fill_rate_pct"]
        rate_text = "n/a" if rate is None else f"{rate:.1f}%"
        meter = "" if rate is None else f" {_bar(rate / 100.0, 8)}"

        adverse = row["mean_adverse_atr"]
        adverse_text = "n/a" if adverse is None else f"{adverse:.3f}"

        drag = row["mean_fee_drag"]
        drag_text = "n/a" if drag is None else f"{drag:.4f}"

        lines.append(
            "  "
            + _cell(row["strategy"][:COL_STRATEGY - 1], COL_STRATEGY)
            + _cell(row["placed"], _COL_COUNTS, ">")
            + _cell(row["filled"], _COL_COUNTS, ">")
            + " " + _cell(rate_text + meter, COL_RATE)
            + _cell(adverse_text, COL_ADVERSE, ">")
            + _cell(drag_text, COL_DRAG, ">")
            + f"  {row['status']}"
        )

    # Legend -- the numbers are only interpretable against these.
    lines.append("  " + "-" * (WIDTH - 4))
    lines.append(
        "  adverse = ATR of adverse move after a fill (lower is better)"
    )
    lines.append(
        "  fee drag = entry fee saved per fill vs taker (higher is better)"
    )

    suppressed = [row for row in rows if row["status"] == STATUS_SUPPRESSED]
    lines.append("")
    if suppressed:
        lines.append(
            f"  VERDICT SUPPRESSED for {len(suppressed)} of {len(rows)} "
            f"strategies — below {min_fills} filled rests."
        )
        for row in suppressed:
            lines.append(
                f"    {row['strategy']:<{COL_STRATEGY - 2}} needs "
                f"{row['fills_remaining']:>3} more filled rest(s)"
            )
        lines.append("")
        lines.append(
            "  Fill rates above are shown as OBSERVATION, not as verdicts."
        )
    else:
        lines.append("  Every strategy has earned a verdict. See the "
                     "reason column in --json output.")
    lines.append("=" * WIDTH)
    return lines


def snapshot(min_fills=MIN_FILLS_PER_STRATEGY, timeframe="1m"):
    """Rows plus the event count, read fresh from disk every call."""
    events = load_events()
    candles = _load_candles_from_events(events, timeframe)
    return trial_rows(events, candles=candles, min_fills=min_fills), events


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Live per-strategy maker fill/adverse/drag dashboard.")
    parser.add_argument("--watch", action="store_true",
                        help="refresh until interrupted")
    parser.add_argument("--interval", type=float, default=5.0,
                        help="seconds between refreshes in --watch mode")
    parser.add_argument("--min-fills", type=int, default=MIN_FILLS_PER_STRATEGY)
    parser.add_argument("--timeframe", default="1m",
                        help="candle timeframe for adverse selection")
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--clear", action="store_true",
                        help="clear the screen between refreshes")
    args = parser.parse_args(argv)

    def emit():
        rows, events = snapshot(
            min_fills=args.min_fills, timeframe=args.timeframe)
        if args.json:
            json.dump(rows, sys.stdout, indent=2, default=str)
            print()
            return
        stamp = time.strftime("%Y-%m-%d %H:%M:%S")
        if args.watch and args.clear:
            # ANSI home + clear; harmless when redirected to a file.
            sys.stdout.write("\033[H\033[2J")
        for line in render(rows, min_fills=args.min_fills,
                           stamp=stamp):
            print(line)
        sys.stdout.flush()

    if not args.watch:
        emit()
        return 0

    try:
        while True:
            emit()
            time.sleep(max(args.interval, 0.5))
    except KeyboardInterrupt:
        print("\ndashboard stopped.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
