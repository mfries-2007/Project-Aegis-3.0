"""
Terminal State Service
"""

import time

from app.services.market_state_service import (
    MarketStateService,
)
from app.services.portfolio_service import (
    PortfolioService,
)
from app.services.position_service import (
    PositionService,
)
from app.services.analysis_service import (
    AnalysisService,
)
from app.services.symbol_service import symbol_service
from app.services.trade_mode_service import (
    execution_mode_service,
    trade_mode_service,
)
from app.services.paper_trading_service import paper_trading_service
from exchange.ticker_service import TickerService

from app.models.ai_state import AIState
from app.models.terminal_state import TerminalState
from app.services.funding_goal_service import funding_goal_service
from app.services.active_wallet_service import active_wallet_service
from app.services.uptime_snapshot import snapshot as uptime_snapshot
from app.services.history_service import HistoryService
from app.services.decision_contract import validate_decision_payload
from decision import maker_evidence
from decision.decision_engine import funnel_snapshot


class TerminalStateService:

    def __init__(self):

        self.market = MarketStateService()

        self.portfolio = PortfolioService()

        self.positions = PositionService()

        self.analysis = AnalysisService()

        self.symbol = symbol_service

        self.trade_mode = trade_mode_service
        self.execution_mode = execution_mode_service
        self.paper = paper_trading_service

        self.ticker = TickerService()

        self.history = HistoryService()

    def build(self):

        market = self.market.build()

        live_price = self.ticker.price(
            self.symbol.current()
        )

        if live_price is not None:
            market.price = live_price
            self.paper.update_price(self.symbol.current(), live_price)
            # (Cross-symbol feed deliberately NOT done here: feeding one
            # symbol's price to another instantly fake-stops positions —
            # BTCUSD 84000 fed to an ETHUSD short at stop 3050 is an
            # instant stop-out. Each rotation symbol gets its own price
            # from the scanner tick, which fetches per-symbol prices.)

        portfolio = self.portfolio.build()

        positions = self.positions.build()

        # The decision engines' contract: position = the operator's
        # position on the ANALYZED symbol (one dict or None), not the
        # cross-symbol list the panel shows.
        symbol_positions = self.positions.for_symbol(
            positions, self.symbol.current()
        )

        ai = None

        try:

            end = int(time.time())

            # 1,000 minutes provides about 66 x 15m candles:
            # enough history for the EMA50-based 15m trend.
            start = end - (1000 * 60)

            symbol = self.symbol.current()

            trade_mode = self.trade_mode.current()

            print("=" * 60)
            print("TERMINAL STATE SYMBOL :", symbol)
            print("TRADE MODE            :", trade_mode)
            print("=" * 60)

            candles_1m = self.market.candles.history(
                symbol,
                "1m",
                start,
                end,
            )

            candles_5m = self.market.candles.history(
                symbol,
                "5m",
                start,
                end,
            )

            candles_15m = self.market.candles.history(
                symbol,
                "15m",
                start,
                end,
            )

            if (
                candles_1m
                and candles_5m
                and candles_15m
            ):

                higher_timeframes = {
                    "5m": self.analysis.timeframe_summary(
                        candles_5m,
                        "5m",
                        symbol,
                    ),
                    "15m": self.analysis.timeframe_summary(
                        candles_15m,
                        "15m",
                        symbol,
                    ),
                }

                # Pass the selected trading mode into
                # the analysis/decision pipeline.
                result = self.analysis.analyze(
                    candles_1m,
                    balance=portfolio.balance,
                    position=symbol_positions,
                    timeframe="1m",
                    symbol=symbol,
                    higher_timeframes=higher_timeframes,
                    trade_mode=trade_mode,
                )

                decision = result["decision"]
                validate_decision_payload(decision)

                print(
                    "\n================ DECISION KEYS ================"
                )
                print(decision.keys())
                print(
                    "==============================================="
                )

                analysis = result["analysis"]

                market.recommendation = analysis[
                    "recommendation"
                ]

                market.confidence = decision["confidence"]

                ai = AIState(
                    lifecycle=decision["lifecycle"]["stage"],
                    lifecycle_message=decision[
                        "lifecycle"
                    ]["message"],
                    prediction=decision["prediction"],
                    narrative=decision["narrative"],
                    score_breakdown=decision[
                        "score_breakdown"
                    ],
                    recommendation=decision["market_pulse"],
                    confidence=decision["confidence"],
                    strategy=decision["strategy"],
                    side=decision["side"],
                    entry=decision["entry"],
                    stop_loss=decision["stop_loss"],
                    take_profit=decision["take_profit"],
                    position_size=decision["position_size"],
                    risk=decision["risk"],
                    reasons=decision["reasons"],
                    analysis=decision["analysis"],
                    risk_score=decision["risk_score"],
                    recommended_leverage=decision[
                        "recommended_leverage"
                    ],
                    bull_probability=decision[
                        "bull_probability"
                    ],
                    bear_probability=decision[
                        "bear_probability"
                    ],
                    position_status=decision[
                        "position_status"
                    ],
                    position_message=decision[
                        "position_message"
                    ],
                    holding_confidence=decision[
                        "holding_confidence"
                    ],
                    position=decision["position"],
                    trade_quality=decision["trade_quality"],
                    trade_grade=decision["trade_grade"],
                    market_bias=decision["market_bias"],
                    market_state=decision["market_state"],
                    verdict=decision["verdict"],
                    trade_management=decision[
                        "trade_management"
                    ],
                    targets=decision["targets"],
                    trailing_stop=decision["trailing_stop"],
                    break_even=decision["break_even"],
                    partial_exit=decision["partial_exit"],
                    leverage=decision["leverage"],
                    action=decision["action"],
                    entry_quality=decision["entry_quality"],
                    exit_signal=decision["exit_signal"],
                    signal_history=decision["signal_history"],
                )

        except Exception:

            import traceback

            traceback.print_exc()

            raise

        if ai is None:

            ai = AIState(
                recommendation="WAIT",
                confidence=0,
                strategy="NONE",
                side="WAIT",
                entry=None,
                stop_loss=None,
                take_profit=None,
                position_size=0,
                risk="NONE",
                reasons=[],
                analysis={},
                risk_score=0,
                bull_probability=50,
                bear_probability=50,
                position_status="UNKNOWN",
                position_message="Waiting for analysis",
                holding_confidence=0,
                position={},
                trade_quality=0,
                trade_grade="--",
                market_bias={},
                market_state="UNKNOWN",
                verdict={},
                recommended_leverage=1,
                trade_management={},
                action="WAIT",
                entry_quality="--",
                exit_signal="--",
                signal_history=[],
                targets={},
                trailing_stop=None,
                break_even=None,
                partial_exit={},
                leverage=1,
                score_breakdown={},
                narrative=[],
                prediction=None,
                lifecycle="WAITING",
                lifecycle_message="Waiting for analysis",
            )

        history = self.history.build()

        # Closed trades and per-strategy PnL, SCOPED TO THE CURRENT
        # EXECUTION MODE (2026-10-03).
        #
        # Both of these used to read the paper ledger unconditionally,
        # whatever the session was set to. So a DEMO session displayed
        # paper PnL in "closed trades" and paper per-strategy numbers
        # next to testnet positions, with nothing on screen saying which
        # book the money belonged to. `PositionService.build()` was
        # already mode-aware, which is why the POSITIONS table looked
        # right while these two panels quietly did not -- and that gap
        # is what made the numbers look contradictory.
        #
        # Only PAPER has a closed-trade ledger today
        # (data/paper_trading/trades.jsonl, stamped
        # metadata.source = PAPER_SYSTEM / PAPER_MANUAL). The demo path
        # records entries and fills, not a closed-trade ledger, so there
        # is nothing correct to show for DEMO. An empty list is the
        # honest answer; the other mode's trades is not.
        execution_mode = self.execution_mode.current()
        recently_closed = []
        closed_trades_mode = None
        strategy_efficiency = {}
        if execution_mode == "PAPER":
            closed_trades_mode = "PAPER"
            try:
                from paper_trading.storage import PaperTradeStorage

                recently_closed = [
                    trade for trade in PaperTradeStorage().load()
                    if trade.get("closed_at")
                ]
                recently_closed.sort(
                    key=lambda t: str(t.get("closed_at") or ""),
                    reverse=True,
                )
            except Exception as error:  # noqa: BLE001
                # A storage problem must not blank the whole refresh,
                # but it must not silently widen the scope either: the
                # panel keeps its PAPER label with no rows rather than
                # falling back to some other ledger.
                print("TerminalStateService(closed trades):", error)
            strategy_efficiency = self.paper.strategy_efficiency()

        return TerminalState(
            market=market,
            portfolio=portfolio,
            positions=positions,
            orderbook=None,
            ai=ai,
            history=history,
            recently_closed=recently_closed,
            closed_trades_mode=closed_trades_mode,
            execution_mode=execution_mode,
            paper_account=self.paper.snapshot(),
            paper_report=self.paper.performance_report(),
            strategy_research=self.paper.strategy_research(),
            strategy_efficiency=strategy_efficiency,
            maker_trial=maker_evidence.summarize(
                maker_evidence.load_events()
            ),
            # Cumulative (non-destructive) so the panel can show a live
            # conversion rate; funnel_report() would clear the counters
            # the panel is about to read.
            funnel=funnel_snapshot(),
            uptime=uptime_snapshot(),
            funding_goal=funding_goal_service.progress(
                portfolio.realized_pnl + portfolio.unrealized_pnl
            ),
            # The slice of the balance the autopilot is allowed to size
            # against. Rendered as "approved X of Y" so the cap the
            # scanner is actually enforcing is always visible: an
            # unconfigured rail silently applies the 25% default, and a
            # silent cap is indistinguishable from a broken engine.
            active_wallet=active_wallet_service.snapshot(portfolio.balance),
        )
