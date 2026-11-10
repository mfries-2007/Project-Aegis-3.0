"""
Analysis Service
"""

from storage.trade_logger import TradeLogger
from storage.signal_logger import SignalLogger
from decision.risk.session_trip_cap import SessionTripCap
from decision.debug_gate import debug_enabled, maybe_print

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
from decision.automation_payload import automation_decision

from decision.structure.order_block import OrderBlock
from decision.structure.fvg_detector import FVGDetector
from decision.structure.liquidity_sweep import LiquiditySweep
from decision.structure.premium_discount import PremiumDiscount
from decision.structure.supply_demand import SupplyDemand

from decision.structure.breakout_detector import BreakoutDetector
from app.services.symbol_service import symbol_service
from decision.structure.range_detector import RangeDetector
from operator import itemgetter


class AnalysisService:

    def __init__(self):

        self.logger = SignalLogger()
        self.session_policy = SessionTripCap()

        self.trade_candidate = TradeCandidateEngine()

        # High-conviction alert state: remember the last fired verdict per
        # symbol so the notification fires on the transition into HIGH
        # CONVICTION, not on every repeat tick.
        self._last_conviction_alert = {}

        # Backtest-only series hook (None in the live app): when set,
        # per-candle indicators come from precomputed arrays.
        self._series = None
        self._series_context = None
        self._cached_indicator = None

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
        indicator_data=None,
    ):

        if not candles:
            raise ValueError(
                f"No candles available for {timeframe} analysis."
            )

        if indicator_data is None:
            candles = sorted(
                candles,
                key=itemgetter("time"),
            )

            indicator_data = self.indicators.calculate(
                candles
            )

        indicator_data["close"] = candles[-1]["close"]

        analysis = self.intelligence.analyze(
            indicator_data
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
        series=None,
        series_index=None,
        precomputed_5m=None,
        precomputed_15m=None,
    ):
        if not candles:
            raise ValueError(
                "Analysis requires at least one candle."
            )

        # Boundary normalization: the decision engines' contract is
        # "position = one dict or None". The live GUI path used to pass
        # the positions LIST here — an empty list is falsy-but-not-None,
        # so action_engine's `if position is not None` branch locked the
        # live action verdict into EXIT/HOLD/MONITOR forever (backtests
        # pass None when flat, which is why they always traded). First
        # truthy row wins (the operator's own position — exchange rows
        # are only present in DEMO, paper rows are the system's).
        if isinstance(position, list):
            position = position[0] if position else None

        # -------------------------------------------------------
        # ACTIVE WALLET (capital allocation rail) -- ENFORCED HERE
        #
        # This method is the EXECUTOR seam: it ticks the paper
        # automation and the demo (real-order) service below, so the
        # approved slice has to be applied at the entry to the
        # pipeline rather than at one call site. It was applied only in
        # always_on_scanner, and terminal_state_service then called this
        # same method with the RAW balance -- so every GUI refresh
        # sized against the whole account and the approval was bypassed
        # on that path. Enforcing here makes the rail unbypassable:
        # whatever a caller passes, the engine cannot size beyond the
        # amount the operator approved.
        #
        # Backtests pass their own balance deliberately (a backtest's
        # $1 is not the live account) and must never be clipped, and a
        # caller with no balance at all has nothing to clip.
        # -------------------------------------------------------
        if not backtest and balance is not None:
            from app.services.active_wallet_service import (
                active_wallet_service,
            )

            balance = active_wallet_service.effective_balance(balance)

        # Backtest hot path: precomputed series. The engine passes
        # the archive index of the current candle (window-relative
        # lengths cannot address a full-archive series — they freeze
        # at the saturation index once the lookback window stops
        # growing, silently pinning every indicator).
        if series is not None:
            if series_index is None:
                raise ValueError(
                    "series requires series_index (the current "
                    "candle's archive index)"
                )
            self._cached_indicator = series.at(series_index)
        else:
            self._series_context = None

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

            # can_open() is the slot-aware gate; at the default
            # (AEGIS_MAX_OPEN_POSITIONS=1) it is exactly the legacy
            # `current() is None` this replaced.
            if (
                active_signal
                and self.decision.trade_manager.can_open()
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
                        # A recovered trade opened when the SIGNAL was
                        # logged, not when this process restarted.
                        # Stamping the restart clock here would shrink
                        # every recovered hold and misprice its funding.
                        # open_trade keeps a caller-supplied value.
                        "opened_at": active_signal.get("time"),
                    }
                )

        # -----------------------------------------------------
        # Candle Ordering
        # -----------------------------------------------------

        if series is None:
            candles = sorted(
                candles,
                key=itemgetter("time"),
            )

        price = candles[-1]["close"]

        # -----------------------------------------------------
        # Indicators
        #
        # Backtest + series attached: read the precomputed
        # values (identical numbers, O(1) per candle).
        # -----------------------------------------------------

        if series is not None:
            indicator_data = dict(
                self._cached_indicator
            )
        else:
            indicator_data = self.indicators.calculate(
                candles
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

        # Zero-copy window arrays (2026-10-01): when the precomputed
        # series covers this window, strategies can read (closes, highs,
        # lows) as numpy SLICES of the archive arrays instead of
        # re-extracting floats from candle dicts every candle (profiled
        # at ~9.7s of a 75s 3k-candle slice). Identical values — both
        # sources read the same dicts. Live path (series=None) simply
        # omits the key and strategies keep their fromiter fallback.
        if series is not None and series_index is not None:
            closes_arr = getattr(series, "closes", None)
            if closes_arr is not None:
                start = series_index + 1 - len(candles)
                if 0 <= start and len(candles):
                    analysis["window_arrays"] = (
                        closes_arr[start : series_index + 1],
                        series.highs[start : series_index + 1],
                        series.lows[start : series_index + 1],
                    )

        analysis["support"] = sr["support"]

        analysis["resistance"] = sr["resistance"]

        # -----------------------------------------------------
        # Market Structure
        # -----------------------------------------------------

        swings = self.swing.detect(
            candles,
            window_arrays=analysis.get("window_arrays"),
        )

        # Swings computed above are handed in — the structure engine
        # used to re-run the identical detection per candle (profiled
        # 2026-10-01: 2 detects/candle, 9.2s of a 75s 3k-candle slice).
        structure = self.structure.analyze(
            {
                "candles": candles,
                "trend": analysis["trend"],
            },
            swings=swings,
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
            precomputed_5m,
            precomputed_15m,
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

        # Debug block (gated): backtests keep the evidence trail; live
        # ticks print nothing unless AEGIS_DEBUG=1. Was the largest
        # single contributor to 26 MB/day of scanner stdout.
        p = maybe_print(debug_enabled(backtest))

        p(
            "\n========== TRADE CANDIDATE =========="
        )

        p(
            "Valid       :",
            trade_candidate.get(
                "valid",
                False,
            ),
        )

        p(
            "Side        :",
            trade_candidate.get(
                "side"
            ),
        )

        p(
            "Strategy    :",
            trade_candidate.get(
                "strategy"
            ),
        )

        p(
            "Confidence  :",
            trade_candidate.get(
                "confidence",
                0,
            ),
        )

        p(
            "Reasons     :",
            trade_candidate.get(
                "reasons",
                [],
            ),
        )

        p(
            "Warnings    :",
            trade_candidate.get(
                "warnings",
                [],
            ),
        )

        p(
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
        # AUTOMATED EXECUTION DISPATCH — LIVE FIRST
        #
        # ORDER MATTERS, AND IT WAS WRONG (2026-11-05). The live
        # autopilot used to run LAST, after paper and demo, on the
        # reasoning that "a paper or demo fault can never skip it". The
        # intent was failure isolation, but the mechanism was ordering,
        # and ordering buys isolation by spending latency: every
        # real-money order waited behind paper bookkeeping and a demo
        # position read that can block for the client's full 10s
        # timeout.
        #
        # The journal says exactly that: decision_to_tick_ms (decision
        # finalised -> autopilot received it) has a 2127ms median and an
        # 8696ms max across data/execution/demo_latency.jsonl, and 8.7s
        # is the demo read's timeout with its overhead. That is our own
        # queueing, not the network.
        #
        # So the live path is dispatched FIRST and isolation is bought
        # with try/except per block instead of with position: every
        # block keeps its own guard, so a live fault still cannot skip
        # paper or demo, and a paper or demo fault still cannot skip
        # live. Same safety, none of the queueing.
        #
        # Backtests must NEVER reach this path.
        # -----------------------------------------------------

        if not backtest:

            decision_for_automation = automation_decision(
                analysis, decision, trade_candidate, price
            )

            # UNATTENDED LIVE AUTOPILOT (operator amendment 5b,
            # 2026-10-29): real-money orders behind arm() + kill switch
            # + the in-process toggle; a no-op when disabled, which is
            # the default in every fresh session.
            try:
                from app.services.live_autopilot_service import (
                    live_autopilot_service,
                )

                live_autopilot_service.tick(decision_for_automation)
            except Exception as error:
                print("[LIVE AUTOPILOT]", error)

            # Demo-account automation (Phase 12 rehearsal): real testnet
            # orders behind ARM + DEMO toggle; no-op when disabled.
            try:
                from app.services.demo_trading_service import (
                    demo_trading_service,
                )

                demo_trading_service.tick(decision_for_automation)
            except Exception as error:
                print("[DEMO AUTOMATION]", error)

            # Automated paper trading: one deterministic tick per
            # analysis; manages the open paper position, then
            # auto-enters execution-ready decisions when enabled.
            try:
                from app.services.paper_trading_service import (
                    paper_trading_service,
                )

                paper_trading_service.automation_tick(
                    decision_for_automation
                )
            except Exception as error:
                print("[PAPER AUTOMATION]", error)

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

                # Session discipline: a stop-out increments the session stop-out
                # counter, which may halt the session (max_session_stop_outs).
                # A TAKE PROFIT / manual close does NOT count as a stop-out.
                reason = str(closed_trade.get("reason") or "").upper()
                if "STOP" in reason:
                    self.session_policy.record_stop_out()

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
                symbol = signal.get("symbol") or analysis.get("symbol") if isinstance(analysis, dict) else None
                if symbol and not self.session_policy.may_open(symbol):
                    # Session discipline: trip cap or stop-out limit blocks the open.
                    # The signal is still logged (for the research backtest), but no
                    # live trade is opened. The caller (terminal) can read the policy
                    # snapshot for a human-readable block reason.
                    pass
                else:
                    trade = self.decision.trade_manager.open_trade(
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

                # Record the open in the session policy AFTER a successful open.
                # (The may_open check above already blocked the open if the session
                # is capped or halted; here we record the one that actually went through.)
                if trade is not None:
                    symbol_for_policy = trade.get("symbol") or signal.get("symbol")
                    if symbol_for_policy:
                        self.session_policy.record_open(symbol_for_policy)

        # -----------------------------------------------------
        # Debug (gated like the blocks above)
        # -----------------------------------------------------

        p(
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
