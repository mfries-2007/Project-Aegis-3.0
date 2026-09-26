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

        # Legacy-shape tolerance (2026-09-26): the live pipeline used to
        # pass the positions LIST; analyze() now normalizes to one dict
        # or None, but the list branch stays for any direct caller.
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