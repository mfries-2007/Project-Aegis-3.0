"""
Professional Decision Engine
"""


import strategy
from strategy.strategy_engine import StrategyEngine
from decision.signal_memory import SignalMemory

from decision.ai_score import AIScore
from decision.confluence_engine import ConfluenceEngine
from decision.dynamic_confidence import DynamicConfidence
from decision.probability import ProbabilityEngine
from decision.trade_quality import TradeQuality
from decision.market_bias import MarketBias
from decision.market_state import MarketState
from decision.signal_history import SignalHistory
from decision.trade_filter import TradeFilter

from decision.execution.position_evaluator import PositionEvaluator
from decision.execution.action_engine import ActionEngine
from decision.execution.entry_quality import EntryQuality
from decision.execution.exit_engine import ExitEngine
from decision.execution.volume_confirmation import VolumeConfirmation
from decision.execution.multi_timeframe_engine import MultiTimeframeEngine
from decision.execution.entry_trigger import EntryTrigger
from decision.execution.trade_manager import TradeManager
from decision.execution.dynamic_leverage import DynamicLeverage
from decision.execution.multi_target import MultiTarget
from decision.execution.trailing_stop import TrailingStop
from decision.execution.break_even import BreakEven
from decision.execution.partial_exit import PartialExit

from decision.lifecycle.trade_lifecycle import TradeLifecycle
from decision.statistics.trade_statistics import TradeStatistics
from decision.journal.trade_journal import TradeJournal

from decision.risk.market_risk import RiskScore
from decision.risk.portfolio_risk import PortfolioRisk
from decision.risk.performance_risk import PerformanceRisk
from decision.risk.execution_risk import ExecutionRisk
from decision.risk.final_risk import FinalRisk

from decision.risk.adaptive_stop import adaptive_stop_loss
from decision.risk.adaptive_target import adaptive_take_profit
from decision.risk.risk_reward import risk_reward

from decision.execution.risk import position_size

from decision.trend_strength import TrendStrength
from decision.volatility_classifier import VolatilityClassifier
from decision.session_engine import SessionEngine
from decision.verdict_engine import VerdictEngine
from decision.narrative_engine import NarrativeEngine
from decision.prediction.next_candle_predictor import NextCandlePredictor


class DecisionEngine:

    def __init__(self):

        self.strategy = StrategyEngine()

        self.ai_score = AIScore()

        self.confluence = ConfluenceEngine()

        self.dynamic_confidence = DynamicConfidence()

        self.risk_score = RiskScore()

        self.portfolio_risk = PortfolioRisk()

        self.performance_risk = PerformanceRisk()

        self.execution_risk = ExecutionRisk()

        self.final_risk = FinalRisk()

        self.probability = ProbabilityEngine()

        self.trade_quality = TradeQuality()

        self.market_bias = MarketBias()

        self.market_state = MarketState()

        self.history = SignalHistory()

        self.signal_memory = SignalMemory()

        self.trade_filter = TradeFilter()

        self.position = PositionEvaluator()

        self.action = ActionEngine()

        self.entry_quality = EntryQuality()

        self.exit_engine = ExitEngine()

        self.volume = VolumeConfirmation()

        self.multi_timeframe = MultiTimeframeEngine()

        self.entry_trigger = EntryTrigger()

        self.trade_manager = TradeManager()

        self.dynamic_leverage = DynamicLeverage()

        self.multi_target = MultiTarget()

        self.trailing = TrailingStop()

        self.break_even = BreakEven()

        self.partial_exit = PartialExit()

        self.lifecycle = TradeLifecycle()

        self.statistics = TradeStatistics()

        self.journal = TradeJournal()

        self.trend_strength = TrendStrength()

        self.volatility = VolatilityClassifier()

        self.session = SessionEngine()

        self.verdict = VerdictEngine()

        self.narrative = NarrativeEngine()

        self.predictor = NextCandlePredictor()

    def decide(

        self,

        analysis,

        current_price,

        account_balance,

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

        position=None,

        higher_timeframe=None,

        trade_mode="SCALP",

        backtest=False,

    ):
        # -------------------------------------------------
        # Strategy
        # -------------------------------------------------

        strategy = self.strategy.evaluate(

            analysis,

        )

        side = strategy["side"] if strategy["valid"] else "WAIT"

        # -------------------------------------------------
        # Volume Confirmation
        # -------------------------------------------------

        volume = self.volume.confirm(

            candles,

        )

        # -------------------------------------------------
        # Multi Timeframe Confirmation
        # -------------------------------------------------

        higher = analysis.get(

            "higher_timeframes",

            {},

        )

        if "5m" in higher and "15m" in higher:

            mtf = self.multi_timeframe.analyze(

                analysis,

                higher["5m"],

                higher["15m"],

            )

        else:

            mtf = {

                "confirmed": False,

                "score": 0,

                "reasons": [],

            }

        # -------------------------------------------------
        # Entry Trigger
        # -------------------------------------------------

        trigger_confirmation = self.entry_trigger.confirm(

            candles,

            side,

        )

        # -------------------------------------------------
        # Stop Loss / Take Profit
        # -------------------------------------------------

        if side != "WAIT":

            atr = analysis["indicators"]["atr14"]

            sl = adaptive_stop_loss(

                side,

                current_price,

                atr,

            )

            tp = adaptive_take_profit(

                side,

                current_price,

                sl,

            )

            rr = risk_reward(

                current_price,

                sl,

                tp,

            )

        else:

            sl = None

            tp = None

            rr = 0

        # -------------------------------------------------
        # Trade Filter
        # -------------------------------------------------

        filter_result = self.trade_filter.evaluate(

            setup,

            pullback,

            trigger_confirmation,

            volume,

            mtf,

            rr,

            order_block,

            fvg,

            liquidity,

            mode=trade_mode,

            strategy=strategy,

        )

        # -------------------------------------------------
        # Confluence
        # -------------------------------------------------

        confluence = self.confluence.calculate(

            structure,

            order_block,

            fvg,

            liquidity,

            premium_discount,

            supply_demand,

            volume,

            mtf,

        )

        # -------------------------------------------------
        # AI Score
        # -------------------------------------------------

        ai_score = self.ai_score.calculate(

            setup,

            structure,

            pullback,

            trigger,

            volume,

            mtf,

            rr,

        )

        # -------------------------------------------------
        # Market Analysis
        # -------------------------------------------------
        
        trend_strength = self.trend_strength.calculate(
        
            analysis,
        
            structure,
        
        )
        
        volatility = self.volatility.calculate(
        
            analysis,
        
        )
        
        session = self.session.calculate()

        regime = {

            "score": 0

        }

        if analysis.get("recommendation") == "STRONG BUY":

            regime["score"] = 100

        elif analysis.get("recommendation") == "BUY":

            regime["score"] = 75

        elif analysis.get("recommendation") == "WAIT":

            regime["score"] = 50

        elif analysis.get("recommendation") == "SELL":

            regime["score"] = 25

        elif analysis.get("recommendation") == "STRONG SELL":

            regime["score"] = 0

        # -------------------------------------------------
        # Dynamic Confidence
        # -------------------------------------------------

        base_confidence = self.dynamic_confidence.calculate(

            analysis,

            strategy,

        )

        confidence = (

            base_confidence * 0.25 +

            confluence["score"] * 0.25 +

            ai_score["score"] * 0.20 +

            trend_strength["score"] * 0.15 +

            regime["score"] * 0.10 +

            volatility["score"] * 0.05

        )

        

        # -------------------------------------------------
        # Market Risk
        # -------------------------------------------------

        market_risk = self.risk_score.calculate(

            analysis,

        )

        # -------------------------------------------------
        # Statistics
        # -------------------------------------------------

        stats = self.statistics.summary()

        # -------------------------------------------------
        # Portfolio Risk
        # -------------------------------------------------

        portfolio_risk = self.portfolio_risk.calculate(

            account_balance,

            stats,

        )

        # -------------------------------------------------
        # Performance Risk
        # -------------------------------------------------

        performance_risk = self.performance_risk.calculate(

            stats,

        )

        # -------------------------------------------------
        # Execution Risk
        # -------------------------------------------------

        execution_risk = self.execution_risk.calculate(

            rr,

            volume,

            mtf,

        )

        # -------------------------------------------------
        # Final Risk
        # -------------------------------------------------

        final_risk = self.final_risk.calculate(

            market_risk,

            portfolio_risk["score"],

            performance_risk["score"],

            execution_risk["score"],

        )

        risk_score = final_risk["score"]

        confidence -= risk_score * 0.20

        confidence = round(

            max(

                0,

                min(

                    confidence,

                    100,

                ),

            )

        )

        risk_level = final_risk["level"]

        # -------------------------------------------------
        # Market Probability
        # -------------------------------------------------

        probability = self.probability.calculate(

            analysis,

            structure,

            order_block,

            fvg,

            liquidity,

            volume,

            mtf,

        )

        # -------------------------------------------------
        # Trade Quality
        # -------------------------------------------------

        trade_quality = self.trade_quality.calculate(

            analysis,

            strategy,

            confidence,

            probability,

            risk_score,

            confluence,

        )

        # -------------------------------------------------
        # Market Information
        # -------------------------------------------------

        market_edge = max(

            probability["bull"],

            probability["bear"],

        )

        market_bias = self.market_bias.calculate(

            analysis,

        )

        market_state = self.market_state.calculate(

            analysis,

        )

        # -------------------------------------------------
        # Dynamic Leverage
        # -------------------------------------------------

        leverage = self.dynamic_leverage.calculate(

            confidence,

            risk_score,

            market_state,

        )

        # -------------------------------------------------
        # Final Verdict
        # -------------------------------------------------

        verdict = self.verdict.calculate(

            confidence,

            probability,

            trade_quality,

            leverage,

            risk_score,

            market_state,

        )

        # -------------------------------------------------
        # FINAL EXECUTION AUTHORITY
        # -------------------------------------------------
        #
        # VerdictEngine is the final authority for whether
        # the strategy candidate is allowed to become a trade.
        #
        # TradeFilter only determines structural eligibility.
        #

        execution_side = "WAIT"

        if filter_result["approved"]:

            verdict_name = verdict.get(
                "verdict",
                "NO TRADE",
            )

            if verdict_name in (
                "EXECUTE",
                "HIGH CONVICTION",
                "GOOD",
            ):

                execution_side = side

        # -------------------------------------------------
        # Position Size
        # -------------------------------------------------

        if side != "WAIT":

            risk_percent = {

                "LOW": 0.02,

                "MEDIUM": 0.015,

                "HIGH": 0.01,

            }.get(

                risk_level,

                0.01,

            )

            qty = position_size(

                account_balance,

                risk_percent,

                current_price,

                sl,

            )

        else:

            qty = 0

                # -------------------------------------------------
        # Position State
        # -------------------------------------------------

        position_state = self.position.evaluate(

            position,

            {

                "side": execution_side,

            },

        )

        # -------------------------------------------------
        # Action
        # -------------------------------------------------

        action = self.action.calculate(

            strategy,

            confidence,

            probability,

            risk_score,

            position,

        )

        # -------------------------------------------------
        # Entry Quality
        # -------------------------------------------------

        entry_quality = self.entry_quality.calculate(

            confidence,

            probability,

            risk_score,

        )

        # -------------------------------------------------
        # Exit Signal
        # -------------------------------------------------

        exit_signal = self.exit_engine.calculate(

            position,

            confidence,

            probability,

        )

        # -------------------------------------------------
        # Trade Management
        # -------------------------------------------------

        if backtest:

            trade_status = {
                "status": "BACKTEST",
                "closed": False,
                "trade": None,
            }

        else:

            trade_status = self.trade_manager.manage(
                current_price,
            )

        # -------------------------------------------------
        # Targets
        # -------------------------------------------------

        targets = self.multi_target.calculate(

            execution_side,

            current_price,

            sl,

        )

        # -------------------------------------------------
        # Trailing Stop
        # -------------------------------------------------

        trailing_stop = self.trailing.calculate(

            execution_side,

            current_price,

            current_price,

            sl,

            analysis["indicators"]["atr14"],

        )

        # -------------------------------------------------
        # Break Even
        # -------------------------------------------------

        break_even_stop = self.break_even.calculate(

            execution_side,

            current_price,

            current_price,

            trailing_stop,

        )

        # -------------------------------------------------
        # Partial Exit
        # -------------------------------------------------

        partial_exit = self.partial_exit.calculate(

            execution_side,

            current_price,

            tp,

        )

        # -------------------------------------------------
        # Lifecycle
        # -------------------------------------------------

        lifecycle = self.lifecycle.evaluate(

            position,

            {

                "side": execution_side,

            },

        )

        prediction = self.predictor.predict(

            analysis,

            structure,

            setup,

            trigger,

        )

        narrative = self.narrative.build(

            analysis,

            structure,

            order_block,

            fvg,

            liquidity,

            premium_discount,

            volume,

            mtf,

            strategy,

            rr,

            confidence,

        )

        trade_management = trade_status

        # -------------------------------------------------
        # Journal
        # -------------------------------------------------

        if (
            execution_side != "WAIT"
            and not backtest
        ):

            self.journal.record(
                {
                    "symbol": analysis["symbol"],
                    "strategy": strategy["strategy"],
                    "side": execution_side,
                    "entry": current_price,
                    "exit": None,
                    "stop_loss": sl,
                    "take_profit": tp,
                    "confidence": confidence,
                    "risk": risk_level,
                    "pnl": 0,
                    "result": "OPEN",
                }
            )

        journal = self.journal.history()

        # -------------------------------------------------
        # Statistics Update
        # -------------------------------------------------

        # -------------------------------------------------
        # Signal Memory
        #    -------------------------------------------------
        #
        # Signal memory is a LIVE execution protection layer.
        # It must not suppress historical backtest signals.
        #

        if backtest:

            memory_allowed = True

        else:

            memory_allowed = self.signal_memory.check(
                execution_side,
                current_price,
            )

            if not memory_allowed:

                execution_side = "WAIT"

        decision_data = {

            "trade": execution_side != "WAIT",

            "side": execution_side,

            "confidence": confidence,

            "entry": current_price,

            "position": position,

        }

        if not backtest:
            self.history.save(

                decision_data,

            )

        signal_history = (
            []
            if backtest
            else self.history.get()
        )

        print("\n===== DECISION ENGINE =====")
        print("Strategy :", strategy["strategy"])
        print("Side     :", side)
        print("Approved :", filter_result["approved"])
        print("===========================\n")

        print("\n========== FILTER ==========")
        print(filter_result)
        print("============================")

        # -------------------------------------------------
        # Decision Validation
        # -------------------------------------------------

        required_keys = [

            "side",
            "confidence",
            "entry",
            "stop_loss",
            "take_profit",
            "risk",
            "position_size",
            "strategy",

        ]

        for key in required_keys:

            if key not in locals().get("decision_data", {}):

                pass

        return {

            "market_pulse": analysis["recommendation"],

            "strategy": strategy["strategy"],

            "valid": filter_result["approved"],

            "bias": side,

            "side": execution_side,

            "entry": current_price if execution_side != "WAIT" else None,

            "stop_loss": sl if execution_side != "WAIT" else None,

            "take_profit": tp if execution_side != "WAIT" else None,

            "leverage": leverage if execution_side != "WAIT" else 1,

            "position_size": qty if execution_side != "WAIT" else 0,

            "confidence": confidence,

            "holding_confidence": confidence,

            "position": position,

            "risk": risk_level,

            "risk_score": risk_score,

            "bull_probability": probability["bull"],

            "bear_probability": probability["bear"],

            "trade_quality": trade_quality,

            "trade_grade": trade_quality,

            "market_edge": market_edge,

            "market_bias": market_bias,

            "market_state": market_state,

            "action": action,

            "entry_quality": entry_quality,

            "exit_signal": exit_signal,

            "position_status": position_state["status"],

            "position_message": position_state["message"],

            "analysis": analysis,

            "signal_history": signal_history,

            "journal": journal,

            "statistics": stats,

            "lifecycle": lifecycle,

            "trade_status": trade_status,

            "reasons": (

                confluence["reasons"]

                + filter_result["reasons"]

                + portfolio_risk["reasons"]

                + performance_risk["reasons"]

                + execution_risk["reasons"]

            ),

            "score": ai_score["score"],

            "score_breakdown": ai_score["breakdown"],

            "confluence": confluence,

            "filter": filter_result,

            "probability": probability,

            "volume": volume,

            "mtf": mtf,

            "rr": rr,

            "trend_strength": trend_strength,

            "volatility": volatility,

            "session": session,

            "recommended_leverage": (
                leverage if execution_side != "WAIT" else 1
            ),

            "prediction": prediction,

            "narrative": narrative,

            "trade_management": trade_management,

            "verdict": verdict,

            "targets": targets,

            "trailing_stop": trailing_stop,

            "break_even": break_even_stop,

            "partial_exit": partial_exit,

            "win_rate": stats["win_rate"],

            "profit_factor": stats["profit_factor"],

            "expectancy": stats["expectancy"],

            "trade": filter_result["approved"],

        }
