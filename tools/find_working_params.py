#!/usr/bin/env python3
"""Find working params on quiet XRP data."""
import os
import json
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper

CANDLE_PATH = "data/candles/XRPUSD/1m.json"

with open(CANDLE_PATH) as f:
    data = json.load(f)
if isinstance(data, dict):
    candles = data.get("candles", data)
elif isinstance(data, list):
    candles = data
else:
    candles = list(data)

print(f"Loaded {len(candles)} candles")

combos = [
    # (dev, bs, conf, stop, ext, merton_max_risk)
    {"dev": 0.0002, "bs": 0.45, "conf": 40, "stop": 0.0015, "ext": 0.002, "merton": 100},
    {"dev": 0.0002, "bs": 0.40, "conf": 40, "stop": 0.0015, "ext": 0.002, "merton": 100},
    {"dev": 0.0001, "bs": 0.45, "conf": 40, "stop": 0.0015, "ext": 0.002, "merton": 100},
    {"dev": 0.0005, "bs": 0.45, "conf": 40, "stop": 0.0015, "ext": 0.002, "merton": 100},
    {"dev": 0.0002, "bs": 0.50, "conf": 50, "stop": 0.001, "ext": 0.002, "merton": 100},
]

for c in combos:
    os.environ["AEGIS_QS_DEVIATION_ENTRY"] = str(c["dev"])
    os.environ["AEGIS_QS_BS_MIN_PROB"] = str(c["bs"])
    os.environ["AEGIS_QS_MIN_CONFIDENCE"] = str(c["conf"])
    os.environ["AEGIS_QS_MERTON_MAX_RISK"] = str(c["merton"])
    os.environ["AEGIS_QS_COOLDOWN_CANDLES"] = "2"
    os.environ["AEGIS_QS_LEVERAGE"] = "100"
    os.environ["AEGIS_QS_MAX_RISK_PER_TRADE"] = "0.10"
    os.environ["AEGIS_QS_MIN_DATA_CANDLES"] = "30"
    os.environ["AEGIS_QS_STOP_PCT"] = str(c["stop"])
    os.environ["AEGIS_QS_SL_R"] = "1.0"
    os.environ["AEGIS_QS_MR_SPEED"] = "0.20"
    os.environ["AEGIS_QS_TARGET_EXTENSION"] = str(c["ext"])

    # Reimport to pick up new env defaults
    import importlib
    import strategy.xrp_scalp.xrp_quantum_scalp as qs_mod
    importlib.reload(qs_mod)
    from strategy.xrp_scalp.xrp_quantum_scalp import XRPQuantumScalper as QS

    strategy = QS()
    signals = 0
    rejections = {}

    for i in range(len(candles)):
        analysis = {
            "candles": candles[:i + 1],
            "indicators": {},
            "regime": "RANGING",
            "balance": 1.0,
            "symbol": "XRPUSD",
        }
        r = strategy.evaluate(analysis)
        if r.get("valid"):
            signals += 1
        else:
            reason = r.get("reason", "unknown")
            gate = reason.split(":")[0] if ":" in reason else reason.split(" ")[0]
            rejections[gate] = rejections.get(gate, 0) + 1

    print(f"dev={c['dev']} bs={c['bs']} conf={c['conf']} stop={c['stop']} ext={c['ext']} merton={c['merton']} | signals={signals} | top rejections: {dict(list(sorted(rejections.items(), key=lambda x: -x[1]))[:3])}")
