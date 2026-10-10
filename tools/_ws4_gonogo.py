"""WS2/WS4 Go-No-Go evidence: count ledger budget-halts vs confidence-skips.
Budget exhaustion = safety caps throttling an otherwise-working loop
(machine healthy); confidence-skips = gates binding (WS1 issue)."""
import json

stats = {"demo": 0, "demo+collection": 0}
budget_halt_rows = not_ready = entered_rows = 0

for line in open("data/execution/autopilot_runs.jsonl", encoding="utf-8"):
    if not line.strip():
        continue
    try:
        row = json.loads(line)
    except ValueError:
        continue
    mode = row.get("mode") or row.get("event") or "?"
    for res in row.get("results") or []:
        if not isinstance(res, dict):
            continue
        note = res.get("demo_note")
        if isinstance(note, dict) and note.get("status") == "entered":
            entered_rows += 1
        skip = res.get("skipped")
        if skip == "trade budget exhausted":
            budget_halt_rows += 1
        elif skip == "not execution_ready":
            not_ready += 1
    if mode in stats:
        stats[mode] += 1

print(f"ledger rows: demo={stats['demo']} demo+collection={stats['demo+collection']}")
print(f"entries={entered_rows} budget_halted={budget_halt_rows} not_ready={not_ready}")
