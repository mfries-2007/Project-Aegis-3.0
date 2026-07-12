"""
Terminal State Service
"""

import time

from app.services.market_state_service import MarketStateService
from app.services.portfolio_service import PortfolioService
from app.services.position_service import PositionService
from app.services.analysis_service import AnalysisService

from app.models.ai_state import AIState
from app.models.terminal_state import TerminalState


class TerminalStateService:

    def __init__(self):

        self.market = MarketStateService()
        self.portfolio = PortfolioService()
        self.positions = PositionService()
        self.analysis = AnalysisService()

    def build(self):

        market = self.market.build()

        portfolio = self.portfolio.build()

        positions = self.positions.build()

        ai = AIState(
            recommendation="WAIT",
            confidence=0,
            entry=None,
            stop_loss=None,
            take_profit=None,
            market_pulse="Neutral",
            risk="Low",
            reasons="Waiting for market analysis",
            leverage="--",
        )

        try:

            end = int(time.time())
            start = end - (500 * 60)

            candles = self.market.candles.history(
                "BTCUSD",
                "1m",
                start,
                end,
            )

            if candles:

                result = self.analysis.analyze(
                    candles,
                    portfolio.balance,
                )

                decision = result["decision"]
                analysis = result["analysis"]

                market.recommendation = analysis["recommendation"]
                
                if decision["trade"]:

                    percent = decision["confidence"]

                    market.confidence = percent
                    print("AI COnfidence:",percent)
                    ai = AIState(
                        recommendation=decision["side"],
                        confidence=percent,
                        entry=decision["entry"],
                        stop_loss=decision["stop_loss"],
                        take_profit=decision["take_profit"],
                        market_pulse=analysis["recommendation"],
                        risk="Calculated",
                        reasons=decision["reasons"],
                        leverage="5x",
                    )

                else:

                    market.confidence = 0

                    ai = AIState(
                        recommendation="WAIT",
                        confidence=decision["confidence"],
                        entry=None,
                        stop_loss=None,
                        take_profit=None,
                        market_pulse=analysis["recommendation"],
                        risk="Low",
                        reasons=decision["reasons"],
                        leverage="--",
                    )

        except Exception as e:

            print("AI ERROR:", e)

        return TerminalState(

            market=market,

            portfolio=portfolio,

            positions=positions,

            orderbook=None,

            ai=ai,

        )