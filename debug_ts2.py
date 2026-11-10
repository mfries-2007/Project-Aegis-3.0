from strategy.xrp_scalp.xrp_trend_scalper import XRPTrendScalper
import json
import os
import sys

sys.path.insert(0, os.getcwd())
os.environ["AEGIS_TS_LEVERAGE"] = "100.0"
os.environ["AEGIS_TS_MERTON_MAX_RISK"] = "999"

s = XRPTrendScalper()
with open("data/candles/XRPUSD/1m.json") as f:
    data = json.load(f)
if isinstance(data, dict): candles = data.get("candles", data)
elif isinstance(data, list): candles = data
else: candles = list(data)
candles = candles[-1129:]

# Try more aggressive overrides
import strategy.xrp_scalp.xrp_trend_scalper as ts
ts.TS_MERTON_MAX_RISK = 999
ts.TS_MIN_CONFIDENCE = 10
ts.TS_DEVIATION_ENTRY = 0.0001
ts.TS_BS_MIN_PROB = 0.3
ts.TS_COOLDOWN_CANDLES = 0
ts.TS_STOP_PCT = 0.0005
ts.TS_TREND_EXTENSION = 0.001

for i in range(80, min(600, len(candles))):
    window_candles = candles[max(0,i-150):i+1]
    res = s.evaluate({"candles":window_candles,"indicators":{},"regime":"TREND","balance":5.0,"symbol":"XRPUSD"})
    print(f"{i}: valid={res.get('valid')} side={res.get('side')} reason={res.get('reason')} conf={res.get('confidence')}")
    if res.get('valid'):
        break
