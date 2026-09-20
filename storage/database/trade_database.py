"""
Trade Database
Stores completed trades for learning and analysis

PnL model (see Schema.md):
- `pnl` is the monetary PnL of the trade: quantity x price difference,
  net of fees. A 0.001 BTC trade from 60000 to 70000 realizes 10, not 10000.
- `pnl_per_unit` preserves the raw price difference for research.
- `r_multiple` is pnl / planned risk (planned risk = quantity x |entry - stop|).
"""

from pathlib import Path

from core.paths import DATA_DIR
import sqlite3
from datetime import datetime


class TradeDatabase:

    DB_PATH = DATA_DIR / "aegis.db"

    def __init__(self, db_path=None):

        # Optional path override (tests redirect to a temp database;
        # production always uses the default).
        self.DB_PATH = db_path or self.DB_PATH

        self.DB_PATH.parent.mkdir(
            parents=True,
            exist_ok=True
        )

        self.connection = sqlite3.connect(
            self.DB_PATH,
            check_same_thread=False,
            isolation_level=None,
        )
        try:
            self.connection.execute("PRAGMA journal_mode=WAL;")
            self.connection.execute("PRAGMA synchronous=FULL;")
        except Exception:
            pass

        self.create_table()
        self.migrate()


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

            result TEXT,            timestamp TEXT

            )
            """
        )

        self.connection.commit()

    def migrate(self):
        """
        Add quantity/leverage/fee columns to pre-existing databases.
        Old column order is irrelevant: every reader uses explicit column
        lists and maps rows to dictionaries by column name.
        """

        cursor = self.connection.cursor()

        cursor.execute(
            "PRAGMA table_info(trades)"
        )

        existing = {
            row[1] for row in cursor.fetchall()
        }

        additions = {
            "quantity": "REAL",
            "leverage": "REAL",
            "fees": "REAL",
            "pnl_per_unit": "REAL",
            "regime": "TEXT",
            "trade_mode": "TEXT",
            "source": "TEXT",
            # Execution-quality fields (Phase 10 slippage): intended
            # entry level vs realized fill. Positive slippage_bps =
            # adverse (worse than intended).
            "intended_entry": "REAL",
            "entry_fill_price": "REAL",
            "entry_slippage_bps": "REAL",
        }

        for column, column_type in additions.items():

            if column not in existing:

                cursor.execute(
                    f"ALTER TABLE trades ADD COLUMN {column} {column_type}"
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
            timestamp,
            quantity,
            leverage,
            fees,
            pnl_per_unit,
            regime,
            trade_mode,
            source,
            intended_entry,
            entry_fill_price,
            entry_slippage_bps

            )

            VALUES

            (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)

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
            datetime.now().isoformat(),            trade.get("quantity"),

            trade.get("leverage"),

            trade.get("fees"),

            trade.get("pnl_per_unit"),

            trade.get("regime"),

            trade.get("mode") or trade.get("trade_mode"),

            trade.get("source"),

            trade.get("intended_entry"),

            trade.get("entry_fill_price"),

            trade.get("entry_slippage_bps"),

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
            SELECT

            id,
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
            timestamp,
            quantity,
            leverage,
            fees,
            pnl_per_unit,
            regime,
            trade_mode,
            source,
            intended_entry,
            entry_fill_price,
            entry_slippage_bps

            FROM trades

            ORDER BY id DESC

            """
        )

        columns = [
            description[0] for description in cursor.description
        ]

        return [
            dict(zip(columns, row))
            for row in cursor.fetchall()
        ]

    def rows_missing_size(self):
        """
        Legacy records saved before quantity/leverage existed.
        """

        cursor = self.connection.cursor()

        cursor.execute(
            """
            SELECT

            id,
            symbol,
            strategy,
            side,
            entry,
            stop_loss,
            take_profit,
            exit_price,
            pnl,
            confidence,
            result,
            timestamp,
            regime,
            trade_mode

            FROM trades

            WHERE quantity IS NULL

            ORDER BY id ASC

            """
        )

        columns = [
            description[0] for description in cursor.description
        ]

        return [
            dict(zip(columns, row))
            for row in cursor.fetchall()
        ]

    def rows_below_minimum(self, threshold=0.01):
        """
        Closed rows that are unsized or sized below ``threshold`` — a
        superset of rows_missing_size(). Exact per-symbol decisions are
        made by the caller (config/instruments minimum lots).
        """

        cursor = self.connection.cursor()

        cursor.execute(
            """
            SELECT

            id,
            symbol,
            strategy,
            side,
            entry,
            stop_loss,
            take_profit,
            exit_price,
            pnl,
            confidence,
            result,
            timestamp,
            regime,
            trade_mode

            FROM trades

            WHERE exit_price IS NOT NULL
              AND (quantity IS NULL OR quantity < ?)

            ORDER BY id ASC

            """,
            (threshold,),
        )

        columns = [
            description[0] for description in cursor.description
        ]

        return [
            dict(zip(columns, row))
            for row in cursor.fetchall()
        ]

    def update_size_columns(
        self,
        trade_id,
        quantity,
        leverage,
        fees,
        pnl,
        pnl_per_unit,
        r_multiple,
        result,
    ):
        """
        Backfill size-derived fields on a legacy record.
        """

        cursor = self.connection.cursor()

        cursor.execute(
            """
            UPDATE trades

            SET quantity = ?,
                leverage = ?,
                fees = ?,
                pnl = ?,
                pnl_per_unit = ?,
                r_multiple = ?,
                result = ?

            WHERE id = ?
            """,

            (
                quantity,
                leverage,
                fees,
                pnl,
                pnl_per_unit,
                r_multiple,
                result,
                trade_id,
            ),

        )

        self.connection.commit()