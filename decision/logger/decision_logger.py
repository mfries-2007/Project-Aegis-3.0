import json
import os
from datetime import datetime


class DecisionLogger:

    def __init__(self):

        self.file = "data/signals.json"

        os.makedirs(
            "data",
            exist_ok=True
        )


    def log(self, decision, symbol):

        if not decision.get("trade"):
            return


        record = {

            "time":
            datetime.now().strftime(
                "%Y-%m-%d %H:%M:%S"
            ),

            "symbol":
            symbol,

            "side":
            decision.get("side"),

            "entry":
            decision.get("entry"),

            "stop_loss":
            decision.get("stop_loss"),

            "take_profit":
            decision.get("take_profit"),

            "confidence":
            decision.get("confidence"),

            "risk":
            decision.get("risk"),

            "reason":
            decision.get("reason"),

        }


        data = []


        if os.path.exists(self.file):

            with open(
                self.file,
                "r"
            ) as f:

                data = json.load(f)


        data.append(record)


        with open(
            self.file,
            "w"
        ) as f:

            json.dump(
                data,
                f,
                indent=4
            )