from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
import json
import os

os.environ["AEGIS_TS_LEVERAGE"] = "100.0"
os.environ["AEGIS_TS_MARGIN_CAP"] = "0.25"
os.environ["AEGIS_TS_MAX_RISK_PER_TRADE"] = "0.10"
os.environ["AEGIS_TS_MIN_CONFIDENCE"] = "55"
os.environ["AEGIS_TS_DEVIATION_ENTRY"] = "0.0005"
os.environ["AEGIS_TS_BS_MIN_PROB"] = "0.55"
os.environ["AEGIS_TS_STOP_PCT"] = "0.0015"
os.environ["AEGIS_TS_TREND_EXTENSION"] = "0.003"
os.environ["AEGIS_TS_COOLDOWN_CANDLES"] = "5"

with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)
candles = candles[-1129:]

s = XRPTrendScalper()
for i in range(60, min(200, len(candles))):
    window_candles = candles[max(0, i-200):i+1]
    analysis = {"candles": window_candles, "indicators": {}, "regime": "TREND", "balance": 5.0, "symbol": "XRPUSD"}
    res = s.evaluate(analysis)
    if res.get("valid"):
        print(f"TRADE at {i}: {res}")
        break
    elif i % 20 == 0:
        print(f"i={i}: {res.get('reason')}")
