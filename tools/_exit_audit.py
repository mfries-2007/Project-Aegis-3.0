"""Why do TP cells 0.25/0.30/0.40 measure identically?

The frontier sweep returned byte-identical trade lists for three
different target sizes, which can only mean the target never reached the
position. This probe prints, per trade, the geometry the book actually
traded and the rule that closed it, so the answer is read rather than
guessed.

    python tools/_exit_audit.py [days]
"""

import os
import sys

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 15

os.environ["AEGIS_RESEARCH_STRATEGIES"] = ",".join([
    "Swing VWAP Reversion",
    "Swing Range Reversion",
])
os.environ["AEGIS_MIN_CONFLUENCE_REASONS"] = "1"
os.environ["AEGIS_MIN_RR"] = "0.2"
os.environ["AEGIS_REGIME_CONFLICT_GATE"] = "0"
os.environ["AEGIS_REVERSION_CONFIRM_BARS"] = "2"
os.environ["AEGIS_REVERSION_MIN_SCORE"] = "45"
os.environ["AEGIS_SWING_GOOD_CONF"] = "60"
os.environ["AEGIS_SWING_CONV_CONF"] = "70"
os.environ["AEGIS_SWING_INST_CONF"] = "85"
os.environ["AEGIS_MIN_ENTRY_CONFIDENCE_XRPUSD_SWING"] = "60"
os.environ["AEGIS_BACKTEST_ENTRY_LEG"] = "rest"
os.environ["AEGIS_BACKTEST_EXIT_LEG"] = "rest"
os.environ["AEGIS_MAKER_FILL_PROBABILITY"] = "1.0"

# The cell under audit.
os.environ["AEGIS_XRP_SWING_RESOLUTION"] = "15m"
os.environ["AEGIS_XRP_SWING_TP_PCT"] = os.environ.get("PROBE_TP", "0.0040")
os.environ["AEGIS_XRP_SWING_SL_PCT"] = "0.0046"
os.environ["AEGIS_XRP_SWING_MIN_STRETCH"] = "1.5"
os.environ["AEGIS_XRP_SWING_MAX_ADX"] = "25"
os.environ["AEGIS_XRP_SWING_GUARD_LEVERAGE"] = "100"

sys.path.insert(0, ".")

from core.paths import DATA_DIR  # noqa: E402
from storage.database.trade_database import TradeDatabase  # noqa: E402

TradeDatabase.DB_PATH = DATA_DIR / "research" / "aegis_research.db"

from app.services.analysis_service import AnalysisService  # noqa: E402
from backtesting.backtest_runner import BacktestRunner  # noqa: E402
from backtesting.cost_model import cost_model_for_leg  # noqa: E402
from decision.exit_policy import ExitPolicy  # noqa: E402
from market_data.candle_service import CandleService  # noqa: E402

runner = BacktestRunner(
    AnalysisService(),
    cost_model=cost_model_for_leg(symbol="XRPUSD", mode="SWING"),
    exit_policy=ExitPolicy.binary(),
)
candles = CandleService().load(symbol="XRPUSD", resolution="15m")
end = candles[-1]["time"]
window = [c for c in candles if c["time"] >= end - DAYS * 24 * 3600]
print(f"bars={len(window)}  TP={os.environ['AEGIS_XRP_SWING_TP_PCT']}")

result = runner.run(candles=window, balance=1.0, symbol="XRPUSD",
                    trade_mode="SWING")
report = result.get("report") or {}
trades = report.get("trade_summaries") or []
print(f"trades={len(trades)}")
print()

hdr = (f"{'#':>2} {'strategy':24s} {'side':4s} {'entry':>8s} {'exit':>8s} "
       f"{'stop':>8s} {'tp':>8s} {'reason':22s} {'pnl':>9s}")
print(hdr)
print("-" * len(hdr))

tps, sls, reasons = set(), set(), {}
for i, t in enumerate(trades, 1):
    entry = t.get("entry")
    ex = t.get("exit_price") or t.get("exit")
    sl = t.get("stop_loss") or t.get("stop")
    tp = t.get("take_profit") or t.get("target")
    reason = str(t.get("exit_reason") or t.get("reason") or "?")
    pnl = t.get("pnl")
    reasons[reason] = reasons.get(reason, 0) + 1
    if entry and sl:
        sls.add(round(abs(float(entry) - float(sl)) / float(entry) * 100, 3))
    if entry and tp:
        tps.add(round(abs(float(tp) - float(entry)) / float(entry) * 100, 3))
    print(
        f"{i:>2} {str(t.get('strategy'))[:24]:24s} {str(t.get('side'))[:4]:4s} "
        f"{float(entry or 0):8.4f} {float(ex or 0):8.4f} "
        f"{float(sl or 0):8.4f} {float(tp or 0):8.4f} {reason[:22]:22s} "
        f"{float(pnl or 0):+9.4f}"
    )

print()
print("distinct stop %%: ", sorted(sls))
print("distinct tp   %%: ", sorted(tps))
print("exit reasons  : ", reasons)

if trades:
    print()
    print("keys on a trade record:", sorted(trades[0].keys()))
