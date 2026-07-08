from decision.confidence import confidence
from decision.entry import entry_signal
from decision.stop_loss import stop_loss
from decision.take_profit import take_profit
from decision.risk import position_size


class DecisionEngine:

    def decide(
        self,
        analysis,
        current_price,
        account_balance,
    ):

        side = entry_signal(analysis)

        if side is None:

            return {

                "trade": False

            }

        atr = analysis["indicators"]["atr14"]

        sl = stop_loss(
            current_price,
            atr,
            side,
        )

        tp = take_profit(
            current_price,
            atr,
            side,
        )

        size = position_size(
            account_balance,
            0.01,
            current_price,
            sl,
        )

        return {

            "trade": True,

            "side": side,

            "entry": current_price,

            "stop_loss": sl,

            "take_profit": tp,

            "position_size": size,

            "confidence": confidence(
                analysis["score"]
            ),

            "analysis": analysis,

        }