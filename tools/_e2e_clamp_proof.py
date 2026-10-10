"""End-to-end proof: the sandbox clamp flips a vetoed XRP entry to ready.

Feeds the exact geometry the diagnosis measured (100x solver leverage vs a
0.472% fee-wall stop) through the real TradeCandidateEngine.evaluate() and
prints execution_ready / liquidation_veto / resolved leverage.
"""

import os

os.environ.setdefault("AEGIS_EXEC_ENV", "testnet")

from decision.risk.liquidation import check_entry
from decision.trade_candidate import TradeCandidateEngine

E = 1.4078
S = E * (1 - 0.00472)
strat = {
    "strategy": "XRP Order Block",
    "valid": True,
    "side": "BUY",
    "confidence": 76,
}
conf = {
    "bias": "BUY",
    "bull_score": 62,
    "bear_score": 20,
    "reasons": ["BUY OB", "BUY FVG"],
}
filt = {
    "approved": True,
    "trigger_confirmed": True,
    "volume_confirmed": True,
    "mtf_confirmed": True,
    "rr": 2.5,
    "risk": "LOW",
}
proj = {
    "valid": True,
    "affordable": True,
    "entry": E,
    "stop_loss": S,
    "take_profit": E * 1.02,
    "leverage": 100.0,
}
verd = {
    "verdict": "EXECUTE",
    "confirmations": {"trigger": True, "volume": True, "mtf": True},
}

eng = TradeCandidateEngine()
kw = dict(
    strategy=strat,
    confidence=76,
    confluence=conf,
    trade_filter=filt,
    account_projection=proj,
    entry=E,
    stop_loss=S,
    take_profit=E * 1.02,
    verdict=verd,
    trade_mode="SWING",
)
import inspect

sig = inspect.signature(eng.evaluate)
kw = {k: v for k, v in kw.items() if k in sig.parameters}
cand = eng.evaluate(**kw)

lev = cand.get("liquidation_leverage")
print("RESULT execution_ready =", cand.get("execution_ready"))
print("RESULT liquidation_veto =", cand.get("liquidation_veto"))
print("RESULT resolved leverage =", lev)
if lev:
    print(
        "RESULT check_entry at resolved =",
        check_entry("BUY", E, S, float(lev)).get("passed"),
    )
