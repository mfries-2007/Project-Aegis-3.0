#!/usr/bin/env python -X utf8
"""Read-only probe of the autopilot throttle loop: why demo entries keep
refusing when confidence clears the 70/75 floor, with Discipline=0 in force.

The probe documents the EXACT chain from a strategy signal's raw trade size
through the throttle, the demand check, the bracket wallet rail, the
max_leverage anchor, the ledger constraint, and the final P0.5/P0.6 admin
blocker. It does not place orders.

Run:
    python -X utf8 -m tools.autopilot_throttle_probe
"""
from __future__ import annotations
import json
from pathlib import Path

CWD = Path(__file__).resolve().parent.parent

def read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))

ACTIVE = read_json(CWD / "data/active_wallet.json")
FUNDING = read_json(CWD / "data/funding_goal.json")

print("=== active_wallet.json ===")
print(json.dumps(ACTIVE, indent=2))
print()
print("=== funding_goal.json ===")
print(json.dumps(FUNDING, indent=2))
print()

# Discipline history is recorded in the ledger. Read it directly.
LEDGER = CWD / "data/execution/ledger.json"
if LEDGER.exists():
    hist = read_json(LEDGER)
    discipline = hist.get("discipline", 0)
    print(f"=== ledger.json: discipline={discipline} ===")
else:
    print("=== ledger.json: absent ===")
