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

from storage.database.writer_queue import writer_for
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
            timeout=2.0,
        )
        self._writer = None
        try:
            self.connection.execute("PRAGMA journal_mode=WAL;")
            self.connection.execute("PRAGMA synchronous=FULL;")
            # 2026-11-12: open_trade() died with "database is locked" inside the
            # analysis path because a checkpoint held the write lock past the
            # default 5 s wait. The fix is not patience here -- a 30 s wait
            # freezes the GUI's analysis tick, which is worse than failing fast.
            # Writes go through the single writer thread (writer_queue) and this
            # read connection waits at most WRITE_TIMEOUT for anything.
            self.connection.execute("PRAGMA busy_timeout=2000")
            self.connection.execute("PRAGMA journal_size_limit=67108864")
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
            # Close reason (TAKE PROFIT / STOP / MANUAL). Legacy tables
            # built before the column existed get it here.
            "reason": "TEXT",
            # The hold span's opening edge, stamped at open_trade time.
            # Without it a closed row has one instant (timestamp) where
            # two are needed, and every funding cost and holding-period
            # feature prices as unmeasurable.
            "opened_at": "TEXT",
            "closed_at": "TEXT",
        }

        for column, column_type in additions.items():

            if column not in existing:

                cursor.execute(
                    f"ALTER TABLE trades ADD COLUMN {column} {column_type}"
                )

        self.connection.commit()


    # The analysis tick calls open_trade() -> save_open() -> save(). It must
    # never wait on the SQLite write lock: the write is queued to the single
    # writer thread and this call gives up after WRITE_TIMEOUT with a clear
    # error rather than freezing the GUI.
    WRITE_TIMEOUT = 2.0

    @property
    def writer(self):
        # getattr, not `self._writer`: subclasses in the tests build their own
        # connection without calling __init__, and the lazy writer used to
        # raise AttributeError on them (6 multislot tests, found 2026-11-13).
        current = getattr(self, "_writer", None)
        if current is None:
            current = writer_for(self.DB_PATH)
            self._writer = current
        return current

    def save(
        self,
        trade: dict
    ):
        return self.writer.submit(
            lambda connection: self._save_row(connection, trade),
            timeout=self.WRITE_TIMEOUT,
        )

    def _save_row(self, connection, trade: dict):

        cursor = connection.cursor()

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
            reason,
            timestamp,
            opened_at,
            closed_at,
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

            (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)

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
            trade.get("reason") or (datetime.now().isoformat() if trade.get("exit") is None else None),
            # `timestamp` is stamped by the CALLER for closed rows (the
            # close time). It used to be stamped here at INSERT time,
            # which in the A2 lifecycle path is the OPEN time -- the
            # corpus then read that open instant back as `closed_at`,
            # which is how every hold period collapsed to a point and
            # leakage_safe stayed UNKNOWN. An open row keeps it NULL
            # until close_trade's update fills it.
            trade.get("time"),
            trade.get("opened_at"),
            trade.get("closed_at") or trade.get("time"),
            trade.get("quantity"),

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

        connection.commit()



    def save_trade(
        self,
        trade: dict
    ):
        """
        Wrapper used by TradeManager
        """

        self.save(trade)

    # -----------------------------
    # Lifecycle writes (A2 fix):
    # open_trade used to INSERT and every stop-move/close INSERTED AGAIN,
    # so each real trade left phantom twin rows (result=NULL, no exit)
    # that polluted the learning ingest. Lifecycle writes now upsert:
    # one row per trade, mutated in place.
    # -----------------------------

    OPEN_UPDATE_FIELDS = (
        "stop_loss",
        "take_profit",
        "regime",
        "confidence",
        "strategy",
        "trade_mode",
        "mode",
        "source",
        "intended_entry",
        "entry_fill_price",
        "entry_slippage_bps",
        "quantity",
        "leverage",
        "fees",
    )

    CLOSE_UPDATE_FIELDS = (
        "exit",
        "reason",
        "result",
        "fees",
        "pnl",
        "pnl_per_unit",
        "r",
        "stop_loss",
        "regime",
        "confidence",
        "quantity",
        "leverage",
        # The closing edge of the hold span: close_trade stamps it and
        # this update is what persists it. Without it the row kept the
        # open edge but lost the close one -- a hold that never ends.
        "closed_at",
                # Close time under the display name (the trade dict's key; the
        # column is `timestamp`). Same instant as closed_at for A2 rows;
        # the caller stamps it for legacy direct saves.
        "time",
    )

    COLUMN_FOR_FIELD = {
        "exit": "exit_price",
        "r": "r_multiple",
        "mode": "trade_mode",
        # The trade dict's display key -> the column the reports read.
        "time": "timestamp",
    }

    def save_open(self, trade: dict):
        """
        Insert an open trade row and stamp its database id back onto the
        dict (key `id`). TradeManager mutations then target this row.
        """

        def job(connection):
            self._save_row(connection, trade)
            row_id = connection.execute(
                "SELECT last_insert_rowid()"
            ).fetchone()[0]
            trade["id"] = row_id
            return row_id

        return self.writer.submit(job, timeout=self.WRITE_TIMEOUT)

    def update_trade(self, trade_id, trade: dict):
        return self.writer.submit(
            lambda connection: self._update_trade_row(connection, trade_id, trade),
            timeout=self.WRITE_TIMEOUT,
        )

    def _update_trade_row(self, connection, trade_id, trade: dict):
        """
        Update the lifecycle-mutable columns of one trade row in place.
        Immutable identity columns (symbol, side, entry, id) and unknown
        keys are ignored. `timestamp` is mutable in exactly one sense: an
        A2 row is inserted open (timestamp NULL) and its close stamps it.
        No-op when nothing mutable changed.
        """

        assignments = []
        values = []
        # dict.fromkeys dedupes while preserving order (several fields
        # are mutable both mid-trade and at close).
        for field in dict.fromkeys(self.CLOSE_UPDATE_FIELDS + self.OPEN_UPDATE_FIELDS):
            if field not in trade:
                continue
            column = self.COLUMN_FOR_FIELD.get(field, field)
            assignments.append(f"{column} = ?")
            values.append(trade.get(field))

        if not assignments or trade_id is None:
            return 0

        values.append(trade_id)
        cursor = connection.execute(
            f"UPDATE trades SET {', '.join(assignments)} WHERE id = ?",
            values,
        )
        connection.commit()

        return cursor.rowcount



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
            reason,
            timestamp,
            opened_at,
            closed_at,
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