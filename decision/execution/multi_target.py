"""
Professional Multi Target Engine
"""


class MultiTarget:

    def calculate(

        self,

        side,

        entry,

        stop,

    ):

        if (

            entry is None

            or stop is None

            or side == "WAIT"

        ):

            return {

                "tp1": None,

                "tp2": None,

                "tp3": None,

            }

        risk = abs(entry - stop)

        if risk == 0:

            return {

                "tp1": None,

                "tp2": None,

                "tp3": None,

            }

        if side == "BUY":

            tp1 = entry + risk

            tp2 = entry + (risk * 2)

            tp3 = entry + (risk * 3)

        else:

            tp1 = entry - risk

            tp2 = entry - (risk * 2)

            tp3 = entry - (risk * 3)

        return {

            "tp1": round(tp1, 2),

            "tp2": round(tp2, 2),

            "tp3": round(tp3, 2),

        }