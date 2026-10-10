"""Count ready/not-ready executions across the ledger quickly."""
import json
import sys

total_rows = ready_cells = rows_with_ready = 0
for line in open("data/execution/autopilot_runs.jsonl", encoding="utf-8"):
    try:
        row = json.loads(line)
    except ValueError:
        continue
    total_rows += 1
    results = row.get("results") or []
    any_ready = False
    for res in results:
        if isinstance(res, dict) and res.get("ready"):
            ready_cells += 1
            any_ready = True
    if any_ready:
        rows_with_ready += 1
        print("READY ROW:", json.dumps(row)[:400])
print(f"rows={total_rows} ready_cells={ready_cells} rows_with_ready={rows_with_ready}")
