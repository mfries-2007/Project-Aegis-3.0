"""
Backtest status — the one command to check what is running.

    python -m tools.backtest_status

Prints every backtest process's live status: percent analyzed,
ETA, candles done/total, trades so far, balance. Reads the progress
files the engine heartbeats (data/backtests/progress/*.json) plus the
round log tail; never invents state. Replaces the old round_check
scripts that could only show whether a log line existed.
"""

import sys
from datetime import datetime

from backtesting.progress import load_progress_files

STATUS_LABEL = {
    "running": "RUNNING",
    "complete": "COMPLETE",
    "failed": "FAILED",
}


def _fmt_eta(seconds):
    if seconds is None:
        return "--"
    seconds = int(seconds)
    hours, remainder = divmod(seconds, 3600)
    minutes, secs = divmod(remainder, 60)
    if hours:
        return f"{hours}h {minutes:02d}m"
    if minutes:
        return f"{minutes}m {secs:02d}s"
    return f"{secs}s"


def _fmt_age(seconds):
    if seconds < 90:
        return "just now"
    if seconds < 3600:
        return f"{int(seconds // 60)}m ago"
    return f"{int(seconds // 3600)}h ago"


def print_status(stream=None):
    out = stream if stream is not None else sys.stdout

    entries = load_progress_files()

    print(
        f"Backtest status @ {datetime.now():%H:%M:%S}",
        file=out,
    )
    print("=" * 46, file=out)

    if not entries:
        print(
            "No backtest runs found on this machine.\n"
            "Start one with a launcher, then re-run this command.",
            file=out,
        )
        return

    for entry in entries:
        label = STATUS_LABEL.get(
            entry.get("status"), "?"
        )
        if entry.get("stale"):
            label = "DEAD (stale heartbeat)"

        symbol = entry.get("symbol", "?")
        mode = entry.get("mode", "?")
        analyzed = entry.get("analyzed", 0)
        total = entry.get("total", 0)
        percent = entry.get("percent")
        percent_text = (
            f"{percent:.1f}%" if percent is not None else "--"
        )

        print(
            f"{label:<22} {symbol} {mode}",
            file=out,
        )
        print(
            f"  Progress : {analyzed:,} / {total:,} candles "
            f"({percent_text})",
            file=out,
        )
        print(
            f"  ETA      : {_fmt_eta(entry.get('eta_seconds'))} "
            f"(elapsed {_fmt_eta(entry.get('elapsed_seconds'))})",
            file=out,
        )
        print(
            f"  Trades   : {entry.get('trades', 0)}"
            f"   Balance: {entry.get('balance', '--')}",
            file=out,
        )
        print(
            f"  Updated  : {_fmt_age(entry.get('age_seconds', 0))}",
            file=out,
        )
        if entry.get("error"):
            print(f"  Error    : {entry['error']}", file=out)
        print(file=out)


def main():
    print_status()


if __name__ == "__main__":
    main()
