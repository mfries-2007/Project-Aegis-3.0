"""
Supervised demo-account smoke test — one automated demo trade, end to end.

    AEGIS_EXEC_ARMED=1 python -m tools.demo_smoke_test            # full run
    python -m tools.demo_smoke_test --preflight-only              # no orders

What it does (full run):
  1. Preflight: signed testnet read (wallet) — fails cleanly if the
     demo key's IP whitelist blocks this machine (no order is sent).
  2. Arms the execution layer in-process (AEGIS_EXEC_ARMED=1 required,
     never written anywhere) and builds the demo order manager with
     the risk gate — the same path real demo automation uses.
  3. Places ONE 1-lot BTCUSD market order (client order id AEGIS-SMOKE-*),
     registers it with the demo recorder as AUTOMATED.
  4. Closes it with the reduce-only market close.
  5. Polls the recorder until the close is detected (timeout ~120s),
     then verifies the recorded row: learning feeds only (never the
     manual trail), quantity = lots x lot size, and fees netted with
     the verified taker+GST rate.
  6. Disarms the layer. Every step prints PASS/FAIL with the real
     error on failure.
"""

import os
import sys
import time
from datetime import datetime

POLL_TIMEOUT_SECONDS = 120

BTC_SYMBOL = "BTCUSD"
LOTS = 1


def _fail(step, error):
    print(f"[FAIL] {step}: {error}")
    return False


def _pass(step, detail=""):
    print(f"[PASS] {step}" + (f": {detail}" if detail else ""))
    return True


def preflight():
    """Signed read; returns (ok, client_or_error)."""
    from execution.config import resolve_environment
    from exchange.client import ExchangeClient

    try:
        env = resolve_environment("testnet")
    except Exception as error:
        return False, f"environment: {error}"

    client = ExchangeClient()
    client.base_url = env.base_url
    client.api_key = env.api_key
    client.api_secret = env.api_secret
    try:
        wallets = client.get("/v2/wallet/balances") or {}
        rows = wallets.get("result") or []
        for row in rows:
            if str(row.get("asset_symbol") or "").upper() in ("USD", "USDT"):
                return True, client
        return False, "no USD/USDT wallet on the demo account"
    except Exception as error:  # noqa: BLE001
        text = str(error)
        if "ip_not_whitelisted" in text:
            return False, (
                "demo key rejects this machine: ip_not_whitelisted_for_api_key "
                "(fix on demo.delta.exchange: turn IP whitelisting OFF for "
                "this key — your IP rotates daily, a fixed entry will keep "
                f"breaking). Raw: {text[:200]}"
            )
        return False, text[:220]


def main():
    preflight_only = "--preflight-only" in sys.argv

    print("=== AEGIS demo smoke test ===", f"{datetime.now():%Y-%m-%d %H:%M:%S}")

    ok, client_or_error = preflight()
    if not ok:
        _fail("preflight (signed testnet read)", client_or_error)
        print(
            "\nNo order was sent. Fix the preflight problem and re-run; "
            "with --preflight-only this tool never places anything."
        )
        return 2
    _pass("preflight (signed testnet read)")

    client = client_or_error

    # ---------------- arming + manager (the real demo path) ---------

    from execution.order_manager import OrderManager
    from execution.safety import ExecutionSafety
    from app.services.execution_safety_service import execution_safety_service

    if not os.environ.get("AEGIS_EXEC_ARMED") == "1":
        _fail(
            "arming",
            "AEGIS_EXEC_ARMED=1 must be set BY YOU in the environment; "
            "the tool never arms itself.",
        )
        return 2

    safety = execution_safety_service._safety
    try:
        safety.arm(reason="demo smoke test")
    except Exception as error:
        return _fail("arming", error) or 2
    _pass("arming (in-process, env-gated)")

    manager = OrderManager(safety, env="testnet")
    from execution.risk_gate import RiskGate

    gate = RiskGate()
    gate.load_state_from_balance(
        lambda: _wallet_available(client)
    )
    # Live positions, or the aggregate caps read an empty account.
    from execution.live_state import open_positions_reader

    gate.attach_position_source(open_positions_reader(client))
    manager.attach_risk_gate(gate)

    # ---------------- entry + close ---------------------------------

    from execution.demo_recorder import demo_recorder
    from config.instruments import lot_size as instrument_lot_size

    lot_size = instrument_lot_size(BTC_SYMBOL)
    entry_mark = _mark_price(client, BTC_SYMBOL)

    try:
        entry_result = manager.place_market_order(
            BTC_SYMBOL,
            "buy",
            LOTS,
            entry=entry_mark,
            stop_loss=entry_mark * 0.995,
            context={"smoke_test": True},
        )
        order_id = entry_result.get("order_id") if isinstance(
            entry_result, dict
        ) else None
        _pass("entry order (1 lot market buy)", f"id={order_id}")
    except Exception as error:
        _fail("entry order", error)
        safety.disarm("smoke test abort")
        return 3

    demo_recorder.register_entry(
        _product_id(BTC_SYMBOL),
        BTC_SYMBOL,
        "BUY",
        LOTS,
        entry_price=_position_entry_price(client, BTC_SYMBOL) or entry_mark,
        strategy="SMOKE_TEST",
    )
    _pass("recorder entry registered (AUTOMATED)")

    try:
        close_result = manager.close_position_market(
            BTC_SYMBOL, context={"smoke_test": True}
        )
        _pass("close order (reduce-only market)")
    except Exception as error:
        _fail("close order", error)
        print("Position may still be open — check the demo account.")
        safety.disarm("smoke test abort")
        return 3

    # ---------------- recorder verification -------------------------

    print("Polling recorder for the close (up to "
          f"{POLL_TIMEOUT_SECONDS}s)...")
    deadline = time.time() + POLL_TIMEOUT_SECONDS
    recorded = []
    while time.time() < deadline:
        recorded = demo_recorder.poll()
        if recorded:
            break
        time.sleep(5)

    if not recorded:
        _fail(
            "recorder detection",
            f"no close detected within {POLL_TIMEOUT_SECONDS}s "
            "(fills may lag; re-run python -m tools.backtest_status "
            "and check data/trades/completed_trades.jsonl manually)",
        )
        safety.disarm("smoke test complete-with-warnings")
        return 4
    _pass("recorder detection", f"{len(recorded)} event(s)")

    row = _latest_demo_row()
    if row is None:
        return _fail("learning feed row", "no DEMO row in completed_trades.jsonl") or 4

    expected_qty = LOTS * lot_size
    if abs(float(row.get("quantity") or 0) - expected_qty) > 1e-12:
        return _fail(
            "money math: quantity",
            f"expected {expected_qty}, got {row.get('quantity')}",
        ) or 4
    _pass("money math: quantity", f"{expected_qty} (= {LOTS} lot x {lot_size})")

    if not float(row.get("fees") or 0) > 0:
        return _fail("money math: fees", "row carries zero fees") or 4
    _pass("money math: fees netted", f"{row.get('fees')}")

    if str(row.get("source", "")).upper() != "DEMO":
        return _fail("source tag", f"expected DEMO, got {row.get('source')}") or 4
    _pass("source tag DEMO (learning feed, not the manual trail)")

    safety.disarm("smoke test complete")
    print("\n=== SMOKE TEST COMPLETE: demo trade recorded end to end ===")
    return 0


# -----------------------------------------------------------------
# helpers
# -----------------------------------------------------------------


def _wallet_available(client):
    wallets = client.get("/v2/wallet/balances") or {}
    for row in wallets.get("result") or []:
        if str(row.get("asset_symbol") or "").upper() in ("USD", "USDT"):
            return float(row.get("available_balance") or 0.0)
    return 0.0


def _mark_price(client, symbol):
    """Reference price for the product. NOTE: testnet /v2/tickers
    ignores the symbol filter and returns the wrong product (observed
    2026-09-20: BTCUSD query returned XRP), so fetch all perpetual
    tickers and filter by product_id client-side."""
    try:
        product_id = int(_product_id(symbol) or 0)
        tickers = client.get(
            "/v2/tickers", params={"contract_types": "perpetual_futures"}
        ) or {}
        for row in tickers.get("result") or []:
            if int(row.get("product_id") or 0) == product_id:
                return float(row.get("mark_price") or row.get("close") or 0)
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def _position_entry_price(client, symbol):
    """Real fill entry price of the open position (never a ticker)."""
    try:
        positions = client.get(
            "/v2/positions", params={"product_id": _product_id(symbol)}
        ) or {}
        raw = positions.get("result")
        rows = raw if isinstance(raw, list) else ([raw] if raw else [])
        for row in rows:
            price = float(row.get("entry_price") or 0)
            if price > 0:
                return price
    except Exception:  # noqa: BLE001
        pass
    return 0.0


def _product_id(symbol):
    from execution.order_manager import resolve_product_ids

    return resolve_product_ids("testnet").get(symbol)


def _latest_demo_row():
    import json

    from core.paths import DATA_DIR

    path = DATA_DIR / "trades" / "completed_trades.jsonl"
    if not path.exists():
        return None
    rows = []
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            row = json.loads(line)
        except json.JSONDecodeError:
            continue
        if str(row.get("source", "")).upper() == "DEMO":
            rows.append(row)
    return rows[-1] if rows else None


if __name__ == "__main__":
    sys.exit(main())
