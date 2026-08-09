from collections import deque
from datetime import datetime


class SignalHistory:

    def __init__(self):

        self.history = deque(maxlen=10)

    def add(
        self,
        signal,
        confidence,
        price,
    ):

        self.history.appendleft(

            {

                "time": datetime.now().strftime("%H:%M:%S"),

                "signal": signal,

                "confidence": int(confidence),

                "price": float(price),

            }

        )

    def save(self, decision):

        if not decision["trade"]:
            return

        self.add(

            decision["side"],

            decision["confidence"],

            decision["entry"],

        )

    def load(self):

        return list(self.history)

    def get(self):

        return self.load()