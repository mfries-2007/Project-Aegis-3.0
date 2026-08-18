"""
AEGIS Signal Database
Persistent storage for BTC/ETH signals across SCALP/SWING modes.
"""

import json
from pathlib import Path
from datetime import datetime, timezone


class SignalDatabase:

    def __init__(self):

        self.base_path = (
            Path(__file__).resolve().parent
        )

        self.file_path = (
            self.base_path / "signals.json"
        )

        self._ensure_database()


    # ---------------------------------------------------------
    # Database initialization
    # ---------------------------------------------------------

    def _ensure_database(self):

        self.base_path.mkdir(
            parents=True,
            exist_ok=True,
        )

        if not self.file_path.exists():

            self.file_path.write_text(
                "[]",
                encoding="utf-8",
            )


    # ---------------------------------------------------------
    # Read database
    # ---------------------------------------------------------

    def _read(self):

        try:

            data = json.loads(
                self.file_path.read_text(
                    encoding="utf-8"
                )
            )

            if isinstance(data, list):

                return data

        except (
            json.JSONDecodeError,
            OSError,
        ):

            pass

        return []


    # ---------------------------------------------------------
    # Write database
    # ---------------------------------------------------------

    def _write(self, data):

        self.file_path.write_text(
            json.dumps(
                data,
                indent=4,
                default=str,
            ),
            encoding="utf-8",
        )


    # ---------------------------------------------------------
    # Save signal
    # ---------------------------------------------------------

    def save(self, signal):

        if not signal:

            return None


        data = self._read()


        record = dict(signal)


        record.setdefault(
            "id",
            f"SIG-{int(datetime.now(timezone.utc).timestamp() * 1000)}",
        )


        record.setdefault(
            "created_at",
            datetime.now(
                timezone.utc
            ).isoformat(),
        )


        record.setdefault(
            "symbol",
            "UNKNOWN",
        )


        record.setdefault(
            "mode",
            "SCALP",
        )


        record.setdefault(
            "status",
            "OPEN",
        )


        data.append(record)


        self._write(data)


        return record


    # ---------------------------------------------------------
    # Get all signals
    # ---------------------------------------------------------

    def get_all(self):

        return self._read()


    # ---------------------------------------------------------
    # Get signals by symbol
    # ---------------------------------------------------------

    def by_symbol(
        self,
        symbol,
    ):

        return [

            signal

            for signal in self._read()

            if signal.get(
                "symbol"
            ) == symbol

        ]


    # ---------------------------------------------------------
    # Get signals by mode
    # ---------------------------------------------------------

    def by_mode(
        self,
        mode,
    ):

        return [

            signal

            for signal in self._read()

            if signal.get(
                "mode"
            ) == mode

        ]


    # ---------------------------------------------------------
    # Get signals by symbol + mode
    # ---------------------------------------------------------

    def filter(
        self,
        symbol=None,
        mode=None,
    ):

        signals = self._read()


        if symbol is not None:

            signals = [

                signal

                for signal in signals

                if signal.get(
                    "symbol"
                ) == symbol

            ]


        if mode is not None:

            signals = [

                signal

                for signal in signals

                if signal.get(
                    "mode"
                ) == mode

            ]


        return signals


    # ---------------------------------------------------------
    # Find signal
    # ---------------------------------------------------------

    def get(
        self,
        signal_id,
    ):

        for signal in self._read():

            if signal.get(
                "id"
            ) == signal_id:

                return signal

        return None


    # ---------------------------------------------------------
    # Update signal
    # ---------------------------------------------------------

    def update(
        self,
        signal_id,
        updates,
    ):

        data = self._read()


        for signal in data:

            if signal.get(
                "id"
            ) == signal_id:

                signal.update(
                    updates
                )

                self._write(data)

                return signal


        return None


    # ---------------------------------------------------------
    # Close signal
    # ---------------------------------------------------------

    def close(
        self,
        signal_id,
        reason=None,
        result=None,
    ):

        updates = {

            "status": "CLOSED",

            "closed_at": datetime.now(
                timezone.utc
            ).isoformat(),

        }


        if reason is not None:

            updates[
                "close_reason"
            ] = reason


        if result is not None:

            updates[
                "result"
            ] = result


        return self.update(
            signal_id,
            updates,
        )


    # ---------------------------------------------------------
    # Latest signals
    # ---------------------------------------------------------

    def latest(
        self,
        limit=50,
    ):

        signals = self._read()

        return signals[-limit:]


    # ---------------------------------------------------------
    # Statistics
    # ---------------------------------------------------------

    def statistics(
        self,
        symbol=None,
        mode=None,
    ):

        signals = self.filter(
            symbol=symbol,
            mode=mode,
        )


        total = len(signals)


        buy = sum(

            1

            for signal in signals

            if signal.get(
                "side"
            ) == "BUY"

        )


        sell = sum(

            1

            for signal in signals

            if signal.get(
                "side"
            ) == "SELL"

        )


        closed = sum(

            1

            for signal in signals

            if signal.get(
                "status"
            ) == "CLOSED"

        )


        return {

            "total": total,

            "buy": buy,

            "sell": sell,

            "closed": closed,

        }