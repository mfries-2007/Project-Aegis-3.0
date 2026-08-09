"""
Backtesting Engine
"""


class BacktestEngine:

    def __init__(

        self,

        decision_engine,

    ):

        self.engine = decision_engine

    def run(

        self,

        history,

        balance,

    ):

        results = []

        position = None

        for candles in history:

            result = self.engine.decide(

                analysis=candles["analysis"],

                setup=candles["setup"],

                pullback=candles["pullback"],

                current_price=candles["price"],

                account_balance=balance,

                position=position,

            )

            results.append(result)

        return results