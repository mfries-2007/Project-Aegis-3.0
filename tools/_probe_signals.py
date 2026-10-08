import os
import sys

LOG = open(os.path.join(os.path.dirname(os.path.abspath(__file__)), "_sig_log.txt"), "w", encoding="utf-8")


def say(*a):
    print(*a)
    LOG.write(" ".join(str(x) for x in a) + "\n")
    LOG.flush()


sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from app.services.analysis_service import AnalysisService
from market_data.candle_service import CandleService

symbol = "BTCUSD"
candles = CandleService().load(symbol=symbol, resolution="1m")[-6000:]
say("candles", len(candles))

analysis_service = AnalysisService()
say("built AnalysisService")

analysis = analysis_service.analyze(
    candles, balance=10000.0, symbol=symbol, trade_mode="SWING", backtest=True
)
say("analysis keys", sorted(analysis.keys())[:20])
say("symbol in analysis", analysis.get("symbol"))
say("indicators present", bool(analysis.get("indicators")))
say("structure present", bool(analysis.get("structure")))

from decision.strategy_engine import StrategyEngine  # noqa: E402

try:
    engine = StrategyEngine()
    say("StrategyEngine built", type(engine).__name__)
    say("engine attrs", [a for a in dir(engine) if not a.startswith("_")][:20])
except Exception as exc:  # noqa: BLE001
    say("StrategyEngine FAILED:", repr(exc))

# The decision layer's own call, on the last candle only.
try:
    from decision.decision_engine import DecisionEngine

    de = DecisionEngine()
    say("DecisionEngine built")
    out = de.decide(
        analysis=analysis,
        current_price=candles[-1].get("close"),
        account_balance=10000.0,
        candles=candles,
        structure=analysis.get("structure"),
        setup=analysis.get("setup"),
        pullback=analysis.get("pullback"),
        trigger=analysis.get("trigger"),
        order_block=analysis.get("order_block"),
        fvg=analysis.get("fvg"),
        liquidity=analysis.get("liquidity"),
        premium_discount=analysis.get("premium_discount"),
        supply_demand=analysis.get("supply_demand"),
        position=None,
        trade_mode="SWING",
        backtest=True,
    )
    say("decide() keys", sorted(out.keys())[:25] if isinstance(out, dict) else type(out))
    say("action", out.get("action") if isinstance(out, dict) else None)
    say("side", out.get("side") if isinstance(out, dict) else None)
    say("confidence", out.get("confidence") if isinstance(out, dict) else None)
    say("reason", str(out.get("reason") if isinstance(out, dict) else None)[:200])
except Exception as exc:  # noqa: BLE001
    import traceback

    say("decide() FAILED:", repr(exc))
    say(traceback.format_exc()[-1500:])

LOG.close()
