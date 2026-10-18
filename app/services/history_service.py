from decision.signal_history import SignalHistory


class HistoryService:

    def __init__(self):

        self.history = SignalHistory()

    def build(self):

        return self.history.load()
