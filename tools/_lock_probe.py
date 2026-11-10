"""Backtest engine lock debug probe."""
import os
import sys
from datetime import datetime, timezone

lock_path = "data/backtest_engine.lock"
print("lock file:", lock_path, "exists:", os.path.exists(lock_path))
if os.path.exists(lock_path):
    try:
        payload = open(lock_path, "r", encoding="utf-8").read()
        print("lock payload:", repr(payload))
    except Exception as e:
        print("lock read error:", e)

from core.engine_lock import machine_guard, EngineBusy
print("\ncalling machine_guard() directly...")
try:
    with machine_guard():
        print("MACHINE GUARD OPENED - engine is free")
except EngineBusy as e:
    print("ENGINE BUSY:", e)
except Exception as e:
    print("guard error:", type(e).__name__, e)
