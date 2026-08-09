"""
Professional Partial Exit Engine
"""


class PartialExit:

    def calculate(

        self,

        side,

        entry,

        take_profit,

    ):

        result = {

            "enabled": False,

            "targets": [],

        }

        if (

            side == "WAIT"

            or entry is None

            or take_profit is None

        ):

            return result

        distance = abs(

            take_profit - entry

        )

        if side == "BUY":

            t1 = entry + distance * 0.30
            t2 = entry + distance * 0.60
            t3 = take_profit

        else:

            t1 = entry - distance * 0.30
            t2 = entry - distance * 0.60
            t3 = take_profit

        result["enabled"] = True

        result["targets"] = [

            {

                "price": t1,

                "close": 30,

            },

            {

                "price": t2,

                "close": 30,

            },

            {

                "price": t3,

                "close": 40,

            },

        ]

        return result