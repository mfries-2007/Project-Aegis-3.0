"""WS1 day-one measurement: per-cell funnel + skip reasons from today's
autopilot ledger. Read-only; prints a compact breakdown.

Why: the live loop shows 0 ready / 1500 scans today. Before planning
signal-frequency work we must know whether candidates die at the
positive-cell gate, the strategy layer, or the veto layer.
"""
import collections
import json
import time
from datetime import datetime

now = time.time()
midnight = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

skip = collections.Counter()
cells = collections.Counter()
ready = collections.Counter()
errors = collections.Counter()
rows = 0

with open("data/execution/autopilot_runs.jsonl", encoding="utf-8") as handle:
    for line in handle:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if not isinstance(row, dict) or float(row.get("ts") or 0) < midnight:
            continue
        rows += 1
        for item in row.get("results") or []:
            if not isinstance(item, dict):
                continue
            key = f"{item.get('symbol')}|{item.get('mode')}"
            cells[key] += 1
            if item.get("ready"):
                ready[key] += 1
            elif item.get("error"):
                errors[str(item.get("error"))[:110]] += 1
            else:
                skip[str(item.get("skipped") or "?")[:110]] += 1

print(f"rows_today={rows}  distinct_cells={len(cells)}")
print("--- SKIP REASONS (top 12) ---")
for reason, count in skip.most_common(12):
    print(f"{count:5d} x {reason}")
if errors:
    print("--- ERRORS ---")
    for reason, count in errors.most_common(5):
        print(f"{count:5d} x {reason}")
print("--- CELLS: scans ready ---")
for key in sorted(cells):
    print(f"  {key:24s} {cells[key]:5d} {ready[key]:4d}")
