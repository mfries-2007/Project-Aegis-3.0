"""
Professional Decision Pipeline
"""


class DecisionPipeline:

    def build(

        self,

        trade_manager,

        strategy,

        decision,

    ):

        if not trade_manager["approved"]:

            return {

                "trade": False,

                "side": "WAIT",

                "entry": None,

                "stop_loss": None,

                "take_profit": None,

                "position_size": 0,

                "reason": trade_manager["reason"],

            }

        return {

            "trade": True,

            "side": strategy["side"],

            "entry": decision["entry"],

            "stop_loss": decision["stop_loss"],

            "take_profit": decision["take_profit"],

            "position_size": decision["position_size"],

            "reason": trade_manager["reason"],

        }