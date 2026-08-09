"""
Trade Statistics
"""


class TradeStatistics:

    def calculate(

        self,

        trades,

    ):

        total = len(trades)

        executed = len(

            [

                t

                for t in trades

                if t["trade"]

            ]

        )

        skipped = total - executed

        return {

            "total": total,

            "executed": executed,

            "skipped": skipped,

        }