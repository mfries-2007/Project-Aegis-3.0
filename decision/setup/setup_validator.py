"""
Professional Setup Validator
"""


class SetupValidator:

    def validate(

        self,

        side,

        current_price,

        zone,

    ):

        if side == "BUY":

            if current_price < zone["minimum"]:

                return "WAIT"

            if current_price > zone["maximum"]:

                return "CHASING"

            return "READY"

        if side == "SELL":

            if current_price > zone["maximum"]:

                return "WAIT"

            if current_price < zone["minimum"]:

                return "CHASING"

            return "READY"

        return "WAIT"