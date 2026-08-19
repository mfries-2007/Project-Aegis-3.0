"""
Trade Database
Stores completed trades for learning and analysis
"""

from pathlib import Path
import sqlite3
from datetime import datetime


class TradeDatabase:

    DB_PATH = Path("data") / "aegis.db"

    def __init__(self):

        self.DB_PATH.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        self.connection = sqlite3.connect(
            self.DB_PATH,
            check_same_thread=False
        )

        self.create_table()


    def create_table(self):

        cursor = self.connection.cursor()

        cursor.execute(
            """
            CREATE TABLE IF NOT EXISTS trades
            (

            id INTEGER PRIMARY KEY AUTOINCREMENT,

            symbol TEXT,

            strategy TEXT,

            side TEXT,

            entry REAL,

            stop_loss REAL,

            take_profit REAL,

            exit_price REAL,

            pnl REAL,

            r_multiple REAL,

            confidence INTEGER,

            result TEXT,

            timestamp TEXT

            )

            """
        )

        self.connection.commit()


    def save(
        self,
        trade: dict
    ):

        cursor = self.connection.cursor()

        cursor.execute(
            """
            INSERT INTO trades
            (

            symbol,
            strategy,
            side,
            entry,
            stop_loss,
            take_profit,
            exit_price,
            pnl,
            r_multiple,
            confidence,
            result,
            timestamp

            )

            VALUES

            (?,?,?,?,?,?,?,?,?,?,?,?)

            """,

            (

            trade.get("symbol"),

            trade.get("strategy"),

            trade.get("side"),

            trade.get("entry"),

            trade.get("stop_loss"),

            trade.get("take_profit"),

            trade.get("exit"),

            trade.get("pnl"),

            trade.get("r"),

            trade.get("confidence"),

            trade.get("result"),

            datetime.now().isoformat()

            )

        )

        self.connection.commit()



    def save_trade(
        self,
        trade: dict
    ):
        """
        Wrapper used by TradeManager
        """

        self.save(trade)



    def all(self):

        cursor = self.connection.cursor()

        cursor.execute(
            """
            SELECT *

            FROM trades

            ORDER BY id DESC

            """
        )

        return cursor.fetchall()