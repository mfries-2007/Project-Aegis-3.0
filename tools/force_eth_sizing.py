"""Force one ETH tick through the LIVE sizing path and open the paper entry.

The live tick at 08:38 was `action = NO TRADE` (conf 42, WAIT), so nothing
admits on its own. This drives the same functions the tick uses -- the risk
tier, the sizing engine, the leverage engine and PaperAutomation.enter -- with
the launcher's environment, and opens the position in a TEMPORARY paper ledger
so the real one is not polluted.
"""
import os
import sys
import tempfile
from pathlib import Path

os.environ["AEGIS_PAPER_BALANCE"] = "30"
os.environ["AEGIS_MAX_RISK_PER_TRADE_ETHUSD"] = os.environ.get(
    "PROBE_CAP", "0.05"
)
os.environ["AEGIS_SMALL_ACCOUNT_RISK_BELOW"] = "35"
sys.path.insert(0, ".")

from config.instruments import lot_size, max_leverage
from decision.decision_engine import risk_percent_for
from decision.execution.dynamic_leverage import DynamicLeverage
from decision.risk.position_size import PositionSize
from market_data.candle_service import CandleService
from paper_trading.automation import PaperAutomation
from paper_trading.engine import PaperTradingEngine
from paper_trading.storage import PaperTradeStorage

BALANCE = 30.0
rows = CandleService().load(symbol="ETHUSD", resolution="1m")[-5:]
entry = float(rows[-1]["close"])
if os.environ.get("PROBE_ENTRY"):
    # The 2026-11-12 trade's own geometry, to show the 0.05 case exactly.
    entry = float(os.environ["PROBE_ENTRY"])

# Geometry of the 2026-11-12 ETH ADX Pullback trade: stop 1.264% away,
# target 4.42% away (2013.4357 / 1900.325 around 1988.3).
risk = risk_percent_for(BALANCE, "LOW")
stop = round(entry * 1.01264, 2)
take = round(entry * 0.95580, 2)
leverage = DynamicLeverage().calculate(
    balance=BALANCE, entry=entry, stop_loss=stop,
    risk_percent=risk, maximum_leverage=max_leverage("ETHUSD"),
)
quantity = PositionSize().calculate(
    BALANCE, entry, stop, risk_percent=risk, leverage=leverage, symbol="ETHUSD"
)

print(f"env          AEGIS_MAX_RISK_PER_TRADE_ETHUSD={os.environ['AEGIS_MAX_RISK_PER_TRADE_ETHUSD']} "
      f"AEGIS_SMALL_ACCOUNT_RISK_BELOW={os.environ['AEGIS_SMALL_ACCOUNT_RISK_BELOW']}")
print(f"tier         risk_percent_for($30, LOW) = {risk:.0%}")
print(f"geometry     entry {entry}  stop {stop}  target {take}  "
      f"stop distance {abs(entry-stop):.2f} ({abs(entry-stop)/entry*100:.2f}%)")
print(f"leverage     {leverage:.2f}")
print(f"engine size  {quantity:.5f} ETH = {round(quantity/lot_size('ETHUSD'))} lots")

decision = {
    "symbol": "ETHUSD", "side": "SELL", "entry": entry, "stop_loss": stop,
    "take_profit": take, "position_size": quantity, "strategy": "ETH ADX Pullback",
    "confidence": 74, "timeframe": "1m", "leverage": leverage,
    "recommended_leverage": leverage, "market_state": "EXPANSION",
    "risk": "LOW", "risk_score": 18, "trade_mode": "SWING",
    "candles": [], "indicators": {},
}

tmp = Path(tempfile.mkdtemp()) / "paper_probe.jsonl"
engine = PaperTradingEngine(initial_balance=BALANCE, storage=PaperTradeStorage(path=tmp))
paper = type("Paper", (), {"engine": engine})()
automation = PaperAutomation(paper)

opened = automation.enter(decision)
print(f"log line     {automation.last_action}")
if opened is None:
    raise SystemExit("no position opened")

position = engine.positions[next(iter(engine.positions))]
margin = position.entry_price * position.quantity / position.leverage
stop_cost = abs(position.entry_price - position.stop_loss) * position.quantity
print(f"open position {position.symbol} {position.side} qty {position.quantity} "
      f"@ {position.entry_price} stop {position.stop_loss}")
print(f"margin       ${margin:.2f} ({margin/BALANCE*100:.1f}% of balance)")
print(f"one stop     ${stop_cost:.2f} ({stop_cost/BALANCE*100:.2f}% of the account)")
print(f"ledger       {tmp} -> {len(engine.storage.load_latest())} row(s)")
