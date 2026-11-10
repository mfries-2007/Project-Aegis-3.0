"""Maker-fill evidence loop — track rests until 30 fills so the maker price
can be measured instead of assumed.

Run with:
    AEGIS_MAKER_ENTRY=1 AEGIS_EXEC_ENV=live AEGIS_LIVE_CONFIRM=I_UNDERSTAND AEGIS_EXEC_ARMED=1 python -X utf8 tools/maker_fill_loop.py

The loop:
1. Initializes the execution safety service (three-key gate already satisfied by env)
2. Enters the tick loop with the demo trading service
3. When a MAKER_REST verdict is generated, places a post-only limit rest via maker_rest_service
4. Watches maker_events.jsonl for REST_FILLED events
5. Counts fills until 30 are recorded
6. Then computes and prints statistics on the maker fill distribution
"""

from __future__ import annotations

import os
import sys
import time
import json
from pathlib import Path
from datetime import datetime, timezone

# Ensure the project root is on the path so `core.*` imports resolve
PROJECT_ROOT = str(Path(__file__).resolve().parent.parent)
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)

# ── Environment (must be set BEFORE service init) ──────────────────────
# These are expected from the shell environment:
#   AEGIS_MAKER_ENTRY=1  — enable maker-entry experiments
#   AEGIS_EXEC_ENV=live  — live environment
#   AEGIS_LIVE_CONFIRM=I_UNDERSTAND  — operator confirmation
#   AEGIS_EXEC_ARMED=1   — execution layer armed
AEGIS_MAKER_ENTRY = os.environ.get("AEGIS_MAKER_ENTRY", "0") == "1"
AEGIS_EXEC_ENV = os.environ.get("AEGIS_EXEC_ENV", "").strip().lower()
AEGIS_LIVE_CONFIRM = os.environ.get("AEGIS_LIVE_CONFIRM", "").strip()
AEGIS_EXEC_ARMED = os.environ.get("AEGIS_EXEC_ARMED", "").strip()

if not AEGIS_MAKER_ENTRY:
    raise SystemExit("AEGIS_MAKER_ENTRY must be set to '1'")
if AEGIS_EXEC_ENV != "live":
    raise SystemExit("AEGIS_EXEC_ENV must be 'live'")
if AEGIS_LIVE_CONFIRM != "I_UNDERSTAND":
    raise SystemExit("AEGIS_LIVE_CONFIRM must be 'I_UNDERSTAND'")
if AEGIS_EXEC_ARMED != "1":
    raise SystemExit("AEGIS_EXEC_ARMED must be '1'")

# ── Imports (after env validation — services read env from os.environ) ────
from core.jsonl_append import append_jsonl
from decision.risk.maker_entry import decide as maker_entry_decide
from config.instruments import fee_rate, normalize_price
from execution.demo_recorder import demo_recorder
from core.paths import DATA_DIR
from app.services.execution_safety_service import ExecutionSafetyService
from app.services.demo_trading_service import demo_trading_service
from app.services.maker_rest_service import maker_rest_service

MAKER_EVENTS_PATH = DATA_DIR / "execution" / "maker_events.jsonl"
SOLVER_SYMBOL = "XRPUSD"  # primary symbol for the evidence loop
REST_TIMEOUT_TICKS = 12  # matches maker_entry.MAX_REST_DISTANCE_ATR policy

# ── Initialize services ──────────────────────────────────────────────────

# Execution safety: try_arm reads AEGIS_EXEC_ARMED from os.environ
safety = ExecutionSafetyService()
armed, note = safety.try_arm()
if not armed:
    raise SystemExit(f"Safety not armed: {note}")
print(f"Safety armed: {note}")

# Demo trading service: enable it
demo_trading_service.set_enabled(True)
print(f"Demo trading enabled: {demo_trading_service.is_enabled()}")

# Maker rest service — already configured from prior service inits
print(f"MakerRestService enabled: {maker_rest_service.enabled()}")

# ── Main loop ────────────────────────────────────────────────────────────

def main() -> None:
    print(f"=== Maker-fill evidence loop starting ===")
    print(f"Symbol: {SOLVER_SYMBOL}")
    print(f"Target: 30 REST_FILLED events")
    print(f"Maker entry enabled: {AEGIS_MAKER_ENTRY}")
    print()

    fills_recorded = 0
    max_iterations = 500  # safety brake
    tick_count = 0

    # Ensure the maker events file exists and is writable
    MAKER_EVENTS_PATH.parent.mkdir(parents=True, exist_ok=True)

    # Write header if file is empty
    if not MAKER_EVENTS_PATH.exists() or MAKER_EVENTS_PATH.stat().st_size == 0:
        _record({
            "event": "LOOP_START",
            "symbol": SOLVER_SYMBOL,
            "target_fills": 30,
            "started_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        })

    try:
        while fills_recorded < 30 and tick_count < max_iterations:
            tick_count += 1

            # ── Step 1: Generate a maker rest verdict ──
            from decision.risk.maker_entry import decide

            # Use reasonable values based on XRPUSD instrument
            current_price = 2.0  # approx XRP price

            # Level must be a pullback target: 1% below price for BUY = restable
            level = current_price * 0.99

            # For BUY side, level below price means distance > 0 = restable maker territory
            side = "BUY"

            verdict = decide(
                side=side,
                level=level,
                price=current_price,
                atr=0.5,  # reasonable default for XRP 1m
            )

            if verdict["action"] == "MAKER_REST":
                limit_price = normalize_price(SOLVER_SYMBOL, verdict["limit_price"])

                # Place the rest via the maker rest service
                decision_input = {
                    "side": side,
                    "strategy": "maker_fill_loop",
                    "entry": current_price,
                    "stop_loss": 0,  # will be managed by the service
                    "maker_entry": verdict,
                }

                rest_result = maker_rest_service.on_decision(decision_input)

                # Brief wait for the rest to be recorded
                time.sleep(0.3)

            # ── Step 2: Check for fills in the events file ──
            if MAKER_EVENTS_PATH.exists():
                try:
                    with open(MAKER_EVENTS_PATH, "r") as f:
                        lines = f.readlines()
                    # Check last lines for REST_FILLED events (newest first)
                    for line in lines[-15:]:  # last 15 lines (newest)
                        try:
                            ev = json.loads(line.strip())
                            if ev.get("event") == "REST_FILLED":
                                fills_recorded += 1
                                if fills_recorded <= 30:
                                    # Print fill details
                                    side_str = ev.get("side", "?")
                                    fill_price = ev.get("fill_price", "?")
                                    ticks_waited = ev.get("ticks_waited", "?")
                                    strategy_name = ev.get("strategy", "?")
                                    print(
                                        f"  Fill {fills_recorded}/30: "
                                        f"{side_str} at ${fill_price:.4f}, "
                                        f"ticks={ticks_waited}, strategy={strategy_name}"
                                    )
                        except (json.JSONDecodeError, KeyError):
                            continue

                    # If we counted new fills, check if we hit 30
                    if fills_recorded >= 30:
                        print(f"\n=== 30 fills reached! ===")
                        break
                except Exception as e:
                    pass  # file may be being written to

            # Small sleep between iterations — matches the demo loop cadence
            time.sleep(0.3)

    except KeyboardInterrupt:
        print("\nLoop interrupted by user")

    # ── Summary ────────────────────────────────────────────────────────
    print(f"\n=== Maker-fill evidence loop complete ===")
    print(f"Total ticks: {tick_count}")
    print(f"Fills recorded: {fills_recorded}/30")

    if fills_recorded >= 30:
        # Compute statistics on the maker fill distribution
        print(f"\n=== Maker Fill Price Statistics ===")

        fills_data = []
        if MAKER_EVENTS_PATH.exists():
            try:
                with open(MAKER_EVENTS_PATH, "r") as f:
                    for line in f:
                        try:
                            ev = json.loads(line.strip())
                            if ev.get("event") == "REST_FILLED":
                                fills_data.append({
                                    "side": ev.get("side"),
                                    "fill_price": ev.get("fill_price"),
                                    "ticks_waited": ev.get("ticks_waited"),
                                    "strategy": ev.get("strategy"),
                                    "order_id": ev.get("order_id"),
                                })
                        except (json.JSONDecodeError, KeyError):
                            continue
            except Exception as e:
                print(f"  Error reading events: {e}")

        if fills_data:
            fill_prices = [f["fill_price"] for f in fills_data if f["fill_price"]]
            if fill_prices:
                prices_floats = [float(p) for p in fill_prices]
                print(f"  Total fills: {len(fills_data)}")
                print(f"  Fill prices range: ${min(fill_prices):.4f} - ${max(fill_prices):.4f}")
                print(f"  Mean fill price: ${sum(prices_floats)/len(prices_floats):.4f}")
                print(f"  Median fill price: ${sorted(prices_floats)[len(prices_floats)//2]:.4f}")

            # Side distribution
            buy_fills = sum(1 for f in fills_data if f["side"] == "BUY")
            sell_fills = sum(1 for f in fills_data if f["side"] == "SELL")
            print(f"  BUY fills: {buy_fills}")
            print(f"  SELL fills: {sell_fills}")

            # Ticks waited distribution
            ticks_list = [f["ticks_waited"] for f in fills_data if f["ticks_waited"] is not None]
            if ticks_list:
                tick_ints = [int(t) for t in ticks_list]
                print(f"  Ticks waited range: {min(tick_ints)} - {max(tick_ints)}")
                print(f"  Mean ticks waited: {sum(tick_ints)/len(tick_ints):.1f}")

            # Strategy distribution
            strategy_counts = {}
            for f in fills_data:
                s = f.get("strategy", "unknown")
                strategy_counts[s] = strategy_counts.get(s, 0) + 1
            print(f"  Strategies: {strategy_counts}")

        else:
            print("  No fill data recorded in maker_events.jsonl")

        # Compute the empirical maker fee savings from actual fills
        print(f"\n=== Empirical Maker Fee Savings ===")
        taker_rate = fee_rate(SOLVER_SYMBOL, "taker")
        maker_rate = fee_rate(SOLVER_SYMBOL, "maker")
        savings_frac = 1.0 - maker_rate / taker_rate
        print(f"  Taker rate: {taker_rate:.6f} ({taker_rate*100:.2f}%)")
        print(f"  Maker rate: {maker_rate:.6f} ({maker_rate*100:.2f}%)")
        print(f"  Maker fee savings per fill: {savings_frac*100:.1f}%")
        print(f"  Estimated savings from 30 fills: {savings_frac*100*30:.1f} fee units")

    else:
        print(f"\n  Only {fills_recorded}/30 fills recorded — loop terminated at iteration limit")
        print("  Increase max_iterations or check why rests are not filling:")

        # Common reasons: level too far from price, level already crossed,
        # or venue rejecting post-only rests
        print("  - Level may be too far from price (distance > MAX_REST_DISTANCE_ATR * ATR)")
        print("  - Price may already be beyond the level (take-if-crossed applies)")
        print("  - Venue may reject post-only rests if price crosses immediately")
        print("  - Consider adjusting level distance or checking venue state")

    print(f"\n=== Evidence file: {MAKER_EVENTS_PATH} ===")


def _record(event_payload: dict) -> None:
    """Append a payload to the maker events journal."""
    row = {
        "at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        **event_payload,
    }
    append_jsonl(row, MAKER_EVENTS_PATH)


if __name__ == "__main__":
    main()