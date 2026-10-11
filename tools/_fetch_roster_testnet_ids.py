"""Read-only: fetch testnet perpetual product_ids for the approved roster.

Places NO order. Signed public GET to /v2/products, filtered to the
roster in config/constants.py. Used to verify the static fallback map
in execution/order_manager.py so the sandbox autopilot can map every
roster symbol (not just BTC/ETH) to its testnet product_id.
"""
import json
import time
import hmac
import hashlib
import os
import urllib.request

# Load .env into this process so DELTA_TESTNET_* resolve the same way the
# app does at launch (the shell that runs this tool has no env vars set).
try:
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # noqa: BLE001
    pass

from execution.config import resolve_environment

env = resolve_environment("testnet")
key = env.api_key
sec = env.api_secret

ts = str(int(time.time()))
path = "/v2/products?contract_types=perpetual_futures"
msg = ts + "GET" + path
sig = hmac.new(sec.encode(), msg.encode(), hashlib.sha256).hexdigest()
req = urllib.request.Request(
    env.base_url + path,
    headers={"api-key": key, "signature": sig, "timestamp": ts},
)
data = json.load(urllib.request.urlopen(req, timeout=15))
rows = data.get("result", data) if isinstance(data, dict) else data

roster = {"BTCUSD", "ETHUSD", "SOLUSD", "DOGEUSD", "XRPUSD", "PAXGUSD"}
found = {}
for row in rows:
    sym = row.get("symbol")
    if sym in roster and row.get("contract_type") == "perpetual_futures":
        found[sym] = (row["id"], row.get("contract_value"), row.get("tick_size"))

print("ROSTER TESTNET PERPETUAL PRODUCT IDS")
for sym in sorted(found):
    pid, cv, tick = found[sym]
    print(f"  {sym:9s} id={pid:<7} contract_value={cv} tick={tick}")
missing = roster - set(found)
print("MISSING:", sorted(missing) if missing else "none")

