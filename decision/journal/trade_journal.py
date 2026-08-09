"""
Professional Trade Journal
"""


class TradeJournal:

    def __init__(self):

        self.trades = []

    def record(

        self,

        trade,

    ):

        self.trades.append(

            trade,

        )

    def history(

        self,

    ):

        return self.trades

    def clear(

        self,

    ):

        self.trades.clear()