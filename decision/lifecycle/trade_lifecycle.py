"""
Professional Trade Lifecycle
"""


class TradeLifecycle:

    def evaluate(

        self,

        position,

        signal,

    ):

        if position is None:

            return {

                "stage": "NO_POSITION",

                "message": "No active trade",

            }

        if isinstance(

            position,

            list,

        ):

            if len(position) == 0:

                return {

                    "stage": "NO_POSITION",

                    "message": "No active trade",

                }

            position = position[0]

        if signal["side"] == "WAIT":

            return {

                "stage": "HOLD",

                "message": "Maintain current trade",

            }

        if position.get(

            "side",

        ) != signal["side"]:

            return {

                "stage": "EXIT",

                "message": "Opposite signal detected",

            }

        return {

            "stage": "MANAGE",

            "message": "Manage existing position",

        }