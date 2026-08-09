"""
Trade Journal
"""

from datetime import datetime


class TradeJournal:

    def __init__(self):

        self.trades = []

    def log(

        self,

        decision,

    ):

        self.trades.append(

            {

                "time": datetime.now().strftime(

                    "%Y-%m-%d %H:%M:%S"

                ),

                "strategy": decision.get(

                    "strategy"

                ),

                "side": decision.get(

                    "side"

                ),

                "entry": decision.get(

                    "entry"

                ),

                "stop_loss": decision.get(

                    "stop_loss"

                ),

                "take_profit": decision.get(

                    "take_profit"

                ),

                "confidence": decision.get(

                    "confidence"

                ),

                "risk": decision.get(

                    "risk"

                ),

                "trade_quality": decision.get(

                    "trade_quality"

                ),

                "reasons": decision.get(

                    "reasons"

                ),

            }

        )

    def history(self):

        return self.trades