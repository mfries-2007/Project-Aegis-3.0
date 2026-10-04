"""Newline-safe JSONL appends.

Every append-only log in this project (trade records, latency traces,
event journals, notifications) shares one failure mode that none of
them guarded against: a writer killed mid-line leaves a fragment with
no trailing newline, and the NEXT append concatenates onto it. The torn
line is lost, and so is the good record after it.

Found 2026-10-02 while testing execution/latency.py: a simulated crash
mid-write swallowed the following record. Anything that can be
interrupted - and a trading process absolutely can - loses two records
instead of one, and the second loss is silent.

One helper, used by every appender, so the guard cannot be forgotten in
the next file that needs one.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


def append_jsonl(record, path, *, sort_keys=True) -> bool:
    """Append one JSON record as a line. Never raises.

    Returns True on write, False if the target was unwritable. Callers
    on the trading path deliberately swallow the failure: a logging
    problem must never stop an order.

    The newline probe costs one seek and one byte read on a local file,
    which is nothing next to the network call that produced the record.
    """
    try:
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)

        needs_newline = False
        if path.exists() and path.stat().st_size:
            try:
                with open(path, "rb") as probe:
                    probe.seek(-1, os.SEEK_END)
                    needs_newline = probe.read(1) != b"\n"
            except OSError:
                needs_newline = False

        with open(path, "a", encoding="utf-8") as handle:
            if needs_newline:
                handle.write("\n")
            handle.write(json.dumps(record, sort_keys=sort_keys) + "\n")
        return True
    except (OSError, TypeError, ValueError):
        return False


def read_jsonl(path, *, skip_torn=True) -> list:
    """Read records back, optionally skipping unparseable lines.

    `skip_torn=True` (default) is what a crash-tolerant reader wants:
    one damaged line costs that line, not the file.
    """
    rows = []
    try:
        with open(path, encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    rows.append(json.loads(line))
                except json.JSONDecodeError:
                    if not skip_torn:
                        raise
                    continue
    except OSError:
        return []
    return rows