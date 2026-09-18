"""
Analysis Service
"""

from storage.trade_logger import TradeLogger
from storage.signal_logger import SignalLogger

from indicators.indicator_engine import IndicatorEngine
from market_intelligence.intelligence_engine import IntelligenceEngine

from decision.support_resistance import SupportResistance
from decision.structure.swing_detector import SwingDetector
from decision.structure.market_structure_engine import MarketStructureEngine
from decision.market_location import MarketLocation

from decision.setup.setup_engine import SetupEngine
from decision.pullback_engine import PullbackEngine
from decision.trigger.trigger_engine import TriggerEngine

from decision.trade_candidate import TradeCandidateEngine

from decision.decision_engine import DecisionEngine
from decision.market_snapshot import MarketSnapshot

from decision.structure.order_block import OrderBlock
from decision.structure.fvg_detector import FVGDetector
from decision.structure.liquidity_sweep import LiquiditySweep
from decision.structure.premium_discount import PremiumDiscount
from decision.structure.supply_demand import SupplyDemand

from decision.structure.breakout_detector import BreakoutDetector 
from app.services.symbol_service import symbol_service
from decision.structure.range_detector import RangeDetector


class AnalysisService:

    def __init__(self):

        self.logger = SignalLogger()

        self.trade_candidate = TradeCandidateEngine()

        # High-conviction alert state: remember the last fired verdict per
        # symbol so the notification fires on the transition into HIGH
        # CONVICTION, not on every repeat tick.
        self._last_conviction_alert = {}

        self.trade_logger = TradeLogger()

        self.indicators = IndicatorEngine()

        self.intelligence = IntelligenceEngine()

        self.support_resistance = SupportResistance()

        self.range_detector = RangeDetector()

        self.breakout_detector = BreakoutDetector()

        self.swing = SwingDetector()

        self.structure = MarketStructureEngine()

        self.order_block = OrderBlock()

        self.fvg = FVGDetector()

        self.liquidity_sweep = LiquiditySweep()

        self.premium_discount = PremiumDiscount()

        self.location = MarketLocation()

        self.setup = SetupEngine()

        self.pullback = PullbackEngine()

        self.trigger = TriggerEngine()

        self.decision = DecisionEngine()

        self.snapshot = MarketSnapshot()

        self.supply_demand = SupplyDemand()

    # ---------------------------------------------------------
    # Timeframe Summary
    # ---------------------------------------------------------

    def timeframe_summary(
        self,
        candles,
        timeframe,
        symbol,
    ):

        if not candles:
            raise ValueError(
                f"No candles available for {timeframe} analysis."
            )

        candles = sorted(
            candles,
            key=lambda candle: candle["time"],
        )

        indicator_data = self.indicators.calculate(
            candles
        )

        indicator_data["close"] = candles[-1]["close"]

        analysis = self.intelligence.analyze(
            indicator_data
        )

        print(
            "\n========== REGIME DEBUG =========="
        )

        print(
            "Trend      :",
            analysis.get("trend")
        )

        print(
            "Strength   :",
        analysis.get("strength")
)

        print(
            "Volatility :",
            analysis.get("volatility")
        )


        print(
            "Regime     :",
            analysis.get("regime")
        )

        print(
            "==================================\n"
        )

        analysis["close"] = candles[-1]["close"]

        analysis["timeframe"] = timeframe

        analysis["symbol"] = symbol

        return analysis

    # ---------------------------------------------------------
    # Main Analysis
    # ---------------------------------------------------------

    def analyze(
        self,
        candles,
        balance=None,
        position=None,
        timeframe="1m",
        symbol=None,
        higher_timeframes=None,
        trade_mode="SCALP",
        backtest=False,
    ):

        if not candles:
            raise ValueError(
                "Analysis requires at least one candle."
            )

        symbol = symbol or symbol_service.current()

        # -----------------------------------------------------
        # LIVE TRADE RECOVERY
        #
        # This must NEVER happen during backtesting.
        # -----------------------------------------------------

        if not backtest:

            active_signal = self.logger.active_for(
                symbol
            )

            if (
                active_signal
                and self.decision.trade_manager.current()
                is None
            ):

                self.decision.trade_manager.open_trade(
                    {
                        "signal_id": active_signal["id"],
                        "symbol": symbol,
                        "side": active_signal["side"],
                        "entry": active_signal["entry"],
                        "stop_loss": active_signal["stop_loss"],
                        "take_profit": active_signal["take_profit"],
                        "quantity": active_signal.get("quantity"),
                        "leverage": active_signal.get("leverage", 1),
                    }
                )

        # -----------------------------------------------------
        # Candle Ordering
        # -----------------------------------------------------

        candles = sorted(
            candles,
            key=lambda candle: candle["time"],
        )

        price = candles[-1]["close"]

        print(
            "\n========== CANDLE ORDER =========="
        )

        print(
            "First candle :",
            candles[0]["time"],
            candles[0]["close"],
        )

        print(
            "Last candle  :",
            candles[-1]["time"],
            candles[-1]["close"],
        )

        print(
            "=================================="
        )

        # -----------------------------------------------------
        # Indicators
        # -----------------------------------------------------

        indicator_data = self.indicators.calculate(
            candles
        )

        print(
            "\n========== INDICATORS =========="
        )

        print(
            "Close :",
            candles[-1]["close"],
        )

        print(
            "RSI   :",
            indicator_data["rsi14"],
        )

        print(
            "EMA20 :",
            indicator_data["ema20"],
        )

        print(
            "EMA50 :",
            indicator_data["ema50"],
        )

        print(
            "MACD  :",
            indicator_data["macd"],
        )

        print(
            "==============================="
        )

        indicator_data["close"] = price

        # -----------------------------------------------------
        # Market Intelligence
        # -----------------------------------------------------

        analysis = self.intelligence.analyze(
            indicator_data
        )

        analysis["close"] = price

        analysis["timeframe"] = timeframe

        analysis["symbol"] = symbol

        analysis["trade_mode"] = trade_mode

        analysis["backtest"] = backtest

        # -----------------------------------------------------
        # Higher Timeframes
        # -----------------------------------------------------

        if higher_timeframes is not None:

            analysis["higher_timeframes"] = (
                higher_timeframes
            )

        # -----------------------------------------------------
        # Support / Resistance
        # -----------------------------------------------------

        sr = self.support_resistance.calculate(
            candles
        )

        analysis["candles"] = candles

        analysis["support"] = sr["support"]

        analysis["resistance"] = sr["resistance"]

        # -----------------------------------------------------
        # Market Structure
        # -----------------------------------------------------

        swings = self.swing.detect(
            candles
        )

        structure = self.structure.analyze(
            {
                "candles": candles,
                "trend": analysis["trend"],
            }
        )

        # -----------------------------------------------------
        # Smart Money Concepts
        # -----------------------------------------------------

        order_block = self.order_block.detect(
            candles
        )

        fvg = self.fvg.detect(
            candles
        )

        liquidity = self.liquidity_sweep.detect(
            candles
        )

        premium_discount = self.premium_discount.detect(
            candles
        )

        supply_demand = self.supply_demand.detect(
            candles
        )

        range_data = self.range_detector.detect(
            candles
        )

        print(
            "\n========== RANGE DEBUG =========="
        )

        print(
            "Detected         :",
            range_data["detected"]
        )

        print(
            "Support          :",
            range_data["support"]
        )

        print(
            "Resistance       :",
            range_data["resistance"]
            )

        print(
            "Position         :",
            range_data["position"]
        )

        print(
            "Confirmed        :",
            range_data["confirmed"]
        )

        print(
            "Reaction         :",
            range_data["reaction"]
        )

        print(
            "Boundary Strength:",
            range_data["boundary_strength"]
        )

        print(
            "Quality          :",
            range_data["quality"]
        )

        print(
            "=================================\n"
        )

        breakout_data = self.breakout_detector.detect(
            candles
        )

        # -----------------------------------------------------
        # Market Location
        # -----------------------------------------------------

        location = self.location.calculate(
            analysis,
            price,
        )

        # -----------------------------------------------------
        # Store Structure Data
        # -----------------------------------------------------

        analysis["swings"] = swings

        analysis["range"] = range_data

        analysis["breakout"] = breakout_data

        analysis["structure"] = structure

        analysis["bos"] = structure["bos"]

        analysis["choch"] = structure["choch"]

        analysis["liquidity"] = structure["liquidity"]

        analysis["location"] = location

        analysis["supply_demand"] = supply_demand

        analysis["order_block"] = order_block

        analysis["fvg"] = fvg

        analysis["liquidity_sweep"] = liquidity

        analysis["premium_discount"] = premium_discount

        # -----------------------------------------------------
        # Setup
        # -----------------------------------------------------

        setup = self.setup.build(
            analysis,
            price,
        )

        # -----------------------------------------------------
        # Pullback
        # -----------------------------------------------------

        pullback = self.pullback.build(
            analysis,
            setup,
            price,
        )

        # -----------------------------------------------------
        # Trigger
        # -----------------------------------------------------

        trigger = self.trigger.build(
            analysis,
            setup,
            pullback,
            price,
        )

        # -----------------------------------------------------
        # Decision Engine
        # -----------------------------------------------------

        decision = self.decision.decide(
            analysis,
            price,
            balance,
            candles,
            structure,
            setup,
            pullback,
            trigger,
            order_block,
            fvg,
            liquidity,
            premium_discount,
            supply_demand,
            position,
            None,
            trade_mode,
            backtest,
        )

        # -----------------------------------------------------
        # TRADE CANDIDATE
        # -----------------------------------------------------

        trade_candidate = decision.get(
            "trade_candidate"
        )

        if trade_candidate is None:

            trade_candidate = {
                "valid": False,
                "side": None,
                "strategy": decision.get(
                    "strategy"
                ),
                "confidence": decision.get(
                    "confidence",
                    0,
                ),
                "reasons": [
                    "Trade candidate unavailable"
                ],
                "warnings": [],
            }

        decision["trade_candidate"] = trade_candidate

        print(
            "\n========== TRADE CANDIDATE =========="
        )

        print(
            "Valid       :",
            trade_candidate.get(
                "valid",
                False,
            ),
        )

        print(
            "Side        :",
            trade_candidate.get(
                "side"
            ),
        )

        print(
            "Strategy    :",
            trade_candidate.get(
                "strategy"
            ),
        )

        print(
            "Confidence  :",
            trade_candidate.get(
                "confidence",
                0,
            ),
        )

        print(
            "Reasons     :",
            trade_candidate.get(
                "reasons",
                [],
            ),
        )

        print(
            "Warnings    :",
            trade_candidate.get(
                "warnings",
                [],
            ),
        )

        print(
            "=====================================\n"
        )

        # -----------------------------------------------------
        # HIGH-CONVICTION ALERT (edge-triggered)
        #
        # Fires once per entry into HIGH CONVICTION for a symbol;
        # repeat ticks with the same verdict are suppressed by the
        # state check AND the notification dedup window.
        # -----------------------------------------------------

        if not backtest:

            verdict_name = (
                (decision.get("verdict") or {}).get("verdict")
            )

            if verdict_name == "HIGH CONVICTION":

                symbol = analysis.get("symbol")

                if (
                    symbol
                    and not self._last_conviction_alert.get(symbol)
                ):

                    self._last_conviction_alert[symbol] = True

                    try:

                        from app.services.notification_service import (
                            notification_service,
                        )

                        notification_service.high_conviction(
                            {
                                "symbol": symbol,
                                "side": decision.get("side"),
                                "strategy": decision.get("strategy"),
                                "confidence": decision.get("confidence"),
                                "entry": (
                                    decision.get("trade_candidate") or {}
                                ).get("entry")
                                or decision.get("entry"),
                            }
                        )

                    except Exception as error:

                        print("[NOTIFY CONVICTION]", error)

            else:

                # Verdict moved away from HIGH CONVICTION: re-arm so the
                # next entry into it fires again.

                symbol = analysis.get("symbol")

                if symbol and self._last_conviction_alert.get(symbol):

                    self._last_conviction_alert[symbol] = False

        # -----------------------------------------------------
        # AUTOMATED PAPER TRADING (PAPER_SYSTEM)
        #
        # One deterministic tick per analysis: manage the open paper
        # position per the decision's trade-management plan, then
        # auto-enter execution-ready decisions when paper automation is
        # enabled. Backtests must NEVER reach this path.
        # -----------------------------------------------------

        if not backtest:

            decision_for_automation = {
                "symbol": analysis.get("symbol"),
                "price": price,
                "execution_ready": bool(
                    trade_candidate.get("execution_ready", False)
                ),
                "side": trade_candidate.get("side"),
                "entry": trade_candidate.get("entry"),
                "stop_loss": trade_candidate.get("stop_loss"),
                "take_profit": trade_candidate.get("take_profit"),
                "position_size": decision.get("position_size"),
                "recommended_leverage": decision.get("recommended_leverage"),
                "leverage": decision.get("leverage"),
                "strategy": decision.get("strategy"),
                "confidence": decision.get("confidence"),
                "timeframe": analysis.get("timeframe"),
                "trade_mode": analysis.get("trade_mode"),
                "market_state": decision.get("market_state"),
                "risk": decision.get("risk"),
                "risk_score": decision.get("risk_score"),
                "indicators": {},
                "candles": [],
                "break_even": decision.get("break_even"),
                "trailing_stop": decision.get("trailing_stop"),
                "partial_exit": decision.get("partial_exit"),
                "trade_management": decision.get("trade_management"),
            }

            try:

                from app.services.paper_trading_service import (
                    paper_trading_service,
                )

                paper_trading_service.automation_tick(
                    decision_for_automation
                )

            except Exception as error:

                print("[PAPER AUTOMATION]", error)

            # Demo-account automation (Phase 12 rehearsal): real testnet
            # orders behind ARM + DEMO toggle; no-op when disabled.
            try:

                from app.services.demo_trading_service import (
                    demo_trading_service,
                )

                demo_trading_service.tick(decision_for_automation)

            except Exception as error:

                print("[DEMO AUTOMATION]", error)

        # -----------------------------------------------------
        # LIVE TRADE LOGGING
        #
        # Backtests must NEVER write to live logs.
        # -----------------------------------------------------

        if not backtest:

            closed_trade = decision[
                "trade_status"
            ].get("trade")

            if (
                decision["trade_status"].get("closed")
                and closed_trade
            ):

                self.logger.close(
                    closed_trade.get("signal_id"),
                    closed_trade.get("reason"),
                )

                self.trade_logger.save(
                    {
                        **closed_trade,
                        # Carry market context at write time so learning
                        # records never depend on legacy healing.
                        "regime": (
                            analysis.get("regime")
                            or closed_trade.get("regime")
                        ),
                    }
                )

            signal = self.logger.log(
                decision,
                analysis,
            )

            if signal:

                self.decision.trade_manager.open_trade(
                    {
                        "signal_id": signal["id"],
                        "symbol": signal["symbol"],
                        "side": signal["side"],
                        "entry": signal["entry"],
                        "stop_loss": signal["stop_loss"],
                        "take_profit": signal["take_profit"],
                        "quantity": signal.get("quantity"),
                        "leverage": signal.get("leverage", 1),
                        # Market context follows the trade for its whole
                        # lifecycle and lands in the trades table on close.
                        "regime": analysis.get("regime"),
                        "mode": signal.get("mode", analysis.get("trade_mode")),
                    }
                )

        # -----------------------------------------------------
        # Debug
        # -----------------------------------------------------

        print(
            "AnalysisService:",
            decision["side"],
            decision["confidence"],
        )

        # -----------------------------------------------------
        # Snapshot
        # -----------------------------------------------------

        snapshot = self.snapshot.build(
            analysis,
            decision,
        )

        # -----------------------------------------------------
        # Result
        # -----------------------------------------------------

        return {
            "price": price,
            "indicators": indicator_data,
            "analysis": analysis,
            "decision": decision,
            "snapshot": snapshot,
        }