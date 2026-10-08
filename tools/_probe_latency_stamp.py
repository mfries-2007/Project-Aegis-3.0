"""Where does decided_at_epoch_ms die between the engine and the trace?

Live journal rows written 2026-10-07T19:15 -- AFTER the projection fix --
still carry `decided_at_epoch_ms: null`, and every stamp-dependent
segment (decision_to_tick_ms / decision_to_ack_ms / decision_to_fill_ms)
is therefore null in all 251 rows. This drives the real analyze() path
and prints the stamp at each boundary so the break is located rather
than guessed.

Read-only: executors are stubbed, nothing is traded.
"""

import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services import demo_trading_service as demo_module
from app.services import paper_trading_service as paper_module
from market_data.candle_service import CandleService

captured = {}
paper_module.paper_trading_service.automation_tick = (
    lambda d: captured.setdefault("paper", d)
)
demo_module.demo_trading_service.tick = lambda d: captured.setdefault("demo", d)

from app.services.analysis_service import AnalysisService

candles = CandleService().load(symbol="XRPUSD", resolution="1m")
if not candles:
    raise SystemExit("no XRPUSD 1m candles")
candles = candles[-200:]

now_ms = time.time() * 1000.0
service = AnalysisService()
result = service.analyze(
    candles, balance=1.0, symbol="XRPUSD", timeframe="1m",
    trade_mode="SCALP",
)

decision = result["decision"]
print("=" * 66)
print("BOUNDARY 1: the engine's decision dict")
print("=" * 66)
print("  key present :", "decided_at_epoch_ms" in decision)
print("  value       :", repr(decision.get("decided_at_epoch_ms")))
print("  now (ms)    :", now_ms)
value = decision.get("decided_at_epoch_ms")
if value is not None:
    try:
        print("  age (ms)    :", now_ms - float(value))
    except (TypeError, ValueError):
        print("  age (ms)    : NOT NUMERIC ->", type(value).__name__)

for name in ("paper", "demo"):
    payload = captured.get(name)
    print()
    print("=" * 66)
    print(f"BOUNDARY 2: the payload handed to {name}_trading_service")
    print("=" * 66)
    if payload is None:
        print("  never called")
        continue
    print("  key present :", "decided_at_epoch_ms" in payload)
    print("  value       :", repr(payload.get("decided_at_epoch_ms")))

print()
print("=" * 66)
print("BOUNDARY 3: what trace_from_decision would see")
print("=" * 66)
payload = captured.get("demo") or captured.get("paper") or {}
from execution.latency import trace_from_decision

trace = trace_from_decision(payload, symbol=payload.get("symbol"))
print("  trace.decided_at_epoch_ms:", repr(trace.decided_at_epoch_ms))
trace.mark_tick()
trace.mark_guards_done()
trace.mark_ack(order_id=1)
print("  decision_to_tick_ms      :", trace.segments.get("decision_to_tick_ms"))
print("  decision_to_ack_ms       :", trace.segments.get("decision_to_ack_ms"))
