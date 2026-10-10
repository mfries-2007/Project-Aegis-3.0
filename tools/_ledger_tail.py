"""Print the mode + ready/entries of the last N ledger rows (WS1
verification: is the collection-demo loop stamping and trading?)."""
import json

count = 0
rows = []
with open("data/execution/autopilot_runs.jsonl", encoding="utf-8") as handle:
    for line in handle:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict):
            rows.append(row)

for row in rows[-6:]:
    results = row.get("results") or []
    ready = sum(1 for r in results if isinstance(r, dict) and r.get("ready"))
    entered = sum(
        1 for r in results
        if isinstance(r, dict)
        and isinstance(r.get("demo_note"), dict)
        and r["demo_note"].get("status") == "entered"
    )
    import datetime as _dt
    ts = _dt.datetime.fromtimestamp(float(row.get("ts") or 0)).strftime("%H:%M:%S")
    print(f"{ts}  mode={str(row.get('mode') or row.get('event') or '?'):16s} "
          f"pairs={len(results):2d} "
          f"ready={ready} entered={entered} "
          f"trades_today={row.get('trades_today')}")
    if entered:
        for r in results:
            note = r.get("demo_note")
            if isinstance(note, dict) and note.get("status") == "entered":
                print(f"    ENTERED {r.get('symbol')}|{r.get('mode')} "
                      f"side={r.get('side')} conf={r.get('confidence')} "
                      f"note={str(note)[:120]}")
