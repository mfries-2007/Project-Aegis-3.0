import os, importlib
import config.instruments as ci

def show(tag):
    print("=== %s ===" % tag)
    print("  offer active       :", ci.scalper_offer_active())
    print("  entry rate BTCUSD  : %.6f%%" % (ci.fee_rate("BTCUSD","taker",leg=ci.LEG_ENTRY)*100))
    print("  exit  rate BTCUSD  : %.6f%%" % (ci.fee_rate("BTCUSD","taker",leg=ci.LEG_EXIT)*100))
    from decision.risk import fee_wall as fw
    print("  round trip taker   : %.6f%%" % (fw.round_trip_rate("BTCUSD")*100))
    print("  floor taker entry  : %.4f%%" % (fw.min_stop_fraction("BTCUSD")*100))
    print("  floor maker p=1    : %.4f%%" % (fw.min_stop_fraction("BTCUSD",entry_leg="maker")*100))
    print("  required fill p    :", fw.required_fill_probability(100000, 300.0, "BTCUSD"))
    from decision.risk import scalp_geometry as sg, swing_geometry as wg
    print("  scalp clamp        : %.4f%%" % (sg.stop_fraction_floor(symbol="BTCUSD")*100))
    print("  swing clamp        : %.4f%%" % (wg.stop_fraction_floor(symbol="BTCUSD")*100))
    from backtesting.cost_model import CostModel
    m = CostModel(symbol="BTCUSD")
    print("  costmodel entry_fee:", m.entry_fee("BTCUSD", 100000, 0.001, "t0"))
    print("  costmodel exit_fee :", m.exit_fee("BTCUSD", 100000, 0.001))
    print("  round_trip_fee     : %.6f" % ci.round_trip_fee("BTCUSD", 0.001, 100000, 100100))
    print("  net_pnl            : %.6f" % ci.net_pnl("BTCUSD","BUY",100000,100100,0.001))

os.environ.pop("AEGIS_SCALPER_OFFER", None)
show("OFF (default)")
os.environ["AEGIS_SCALPER_OFFER"] = "1"
importlib.reload(ci)
import decision.risk.fee_wall, decision.risk.scalp_geometry, decision.risk.swing_geometry, backtesting.cost_model
for m in (decision.risk.fee_wall, decision.risk.scalp_geometry, decision.risk.swing_geometry, backtesting.cost_model):
    importlib.reload(m)
from decision.risk import fee_wall as fw
from decision.risk import scalp_geometry as sg, swing_geometry as wg
show("ON")
print("  label              :", __import__("backtesting.cost_model",fromlist=["x"]).CostModel(symbol="BTCUSD").label())
print("  describe           :", __import__("backtesting.cost_model",fromlist=["x"]).CostModel(symbol="BTCUSD").describe())
os.environ["AEGIS_SCALPER_OFFER"] = "maybe"
try:
    ci.scalper_offer_active()
    print("  BAD: no raise")
except ValueError as e:
    print("  typo raises        : OK")
