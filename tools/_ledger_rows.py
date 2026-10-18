"""Print demo+collection rows from the autopilot ledger (WS1/W3
verification of the collection-gated evidence loop)."""
import json
import sys

path = sys.argv[1] if len(sys.argv) > 1 else "data/execution/autopilot_runs.jsonl"
rows = []
with open(path, encoding="utf-8") as handle:
    for line in handle:
        if not line.strip():
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            continue

cdemo = [r for r in rows if (r.get("mode") or r.get("event")) == "demo+collection"]
print(f"demo+collection rows: {len(cdemo)}")
for row in cdemo[-3:]:
    print("----")
    print(json.dumps(row)[:1800])
