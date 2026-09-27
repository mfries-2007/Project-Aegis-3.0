from datetime import datetime


class SignalMemory:

    def __init__(self):

        self.last_signal = None
        self.last_price = None
        self.last_time = None


    def check(self, signal, price):

        if signal == "WAIT":
            return True


        if self.last_signal is None:

            self.update(signal, price)

            return True


        # Same direction signal
        if signal == self.last_signal:

            return True


        # Opposite signal protection
        # (deliberately NOT a per-tick print: this fires on every live
        # tick while an opposite position exists — stdout bloat. The
        # block reason already reaches the candidate's reasons list.)


        return False



    def update(self, signal, price):

        self.last_signal = signal

        self.last_price = price

        self.last_time = datetime.now()