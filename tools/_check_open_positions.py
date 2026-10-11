"""Read-only testnet position check: is anything open from the smoke test?"""
import json

from exchange.client import ExchangeClient
from execution.config import resolve_environment

env = resolve_environment("testnet")
c = ExchangeClient()
c.base_url = env.base_url
c.api_key = env.api_key
c.api_secret = env.api_secret

# /v2/positions requires product_id or underlying_asset_symbol.
for label, pid in (("BTCUSD", 84), ("XRPUSD", 93723)):
    try:
        r = c.get("/v2/positions", params={"product_id": pid}) or {}
        print(f"{label} POSITIONS RAW:", json.dumps(r)[:600])
    except Exception as e:  # noqa: BLE001
        print(f"{label} positions error:", repr(e))

try:
    w = c.get("/v2/wallet/balances") or {}
    rows = w.get("result") or []
    bal = [
        {k: x.get(k) for k in ("asset_symbol", "available_balance", "balance")}
        for x in rows
        if str(x.get("asset_symbol") or "").upper() in ("USD", "USDT")
    ]
    print("WALLET:", json.dumps(bal))
except Exception as e:  # noqa: BLE001
    print("wallet error:", repr(e))

# Also look up the specific smoke-test order's live state.
try:
    o = c.get("/v2/orders/history", params={}) or {}
    orders = o.get("result") or []
    mine = [
        {k: x.get(k) for k in ("id", "product_symbol", "side", "state", "size")}
        for x in orders
        if str(x.get("id")) == "2175012589"
    ]
    print("SMOKE_ORDER_STATE:", json.dumps(mine))
except Exception as e:  # noqa: BLE001
    print("orders error:", repr(e))
