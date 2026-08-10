"""
AEGIS Completed Trade Logger
"""

import json
from datetime import datetime

from storage.data_manager import DataManager



class TradeLogger:


    def __init__(self):

        self.manager = DataManager()



    def save(self, trade):

        record = {

            "time":
            datetime.now().isoformat(),

            "symbol":
            trade.get(
                "symbol",
                "BTCUSD"
            ),

            "side":
            trade.get(
                "side"
            ),

            "entry":
            trade.get(
                "entry"
            ),

            "exit":
            trade.get(
                "exit"
            ),

            "result":
            trade.get(
                "result"
            ),

            "pnl":
            trade.get(
                "pnl"
            ),

            "duration":
            trade.get(
                "duration"
            ),

        }


        with open(
            self.manager.trade_file,
            "a",
            encoding="utf-8"
        ) as file:

            file.write(
                json.dumps(record)
                + "\n"
            )