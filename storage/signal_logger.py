"""
AEGIS Signal Logger

Stores every generated BUY/SELL signal.
"""

import json
from datetime import datetime

from storage.data_manager import DataManager


class SignalLogger:


    def __init__(self):

        self.manager = DataManager()


    def save(self, decision, analysis=None):

        if decision.get("side") not in (
            "BUY",
            "SELL",
        ):
            return


        record = {

            "id":
            datetime.now().strftime(
                "%Y%m%d_%H%M%S"
            ),

            "time":
            datetime.now().isoformat(),

            "symbol":
            decision.get(
                "symbol",
                "BTCUSD"
            ),

            "side":
            decision.get(
                "side"
            ),

            "entry":
            decision.get(
                "entry"
            ),

            "stop_loss":
            decision.get(
                "stop_loss"
            ),

            "take_profit":
            decision.get(
                "take_profit"
            ),

            "confidence":
            decision.get(
                "confidence",
                0
            ),

            "strategy":
            decision.get(
                "strategy",
                "UNKNOWN"
            ),

            "status":
            "OPEN",

            "analysis":
            analysis or {},

        }


        with open(
            self.manager.signal_file,
            "a",
            encoding="utf-8"
        ) as file:

            file.write(
                json.dumps(record)
                + "\n"
            )