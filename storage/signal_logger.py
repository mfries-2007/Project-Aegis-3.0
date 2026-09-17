"""
AEGIS Signal Logger
"""

import json
from datetime import datetime
from uuid import uuid4

from storage.data_manager import DataManager


class SignalLogger:

    def __init__(self):

        self.manager = DataManager()

        self._active_signals = (
            self._load_active_signals()
        )

    # =================================================
    # LOG SIGNAL
    # =================================================

    def log(
        self,
        decision,
        analysis=None,
    ):

        if not isinstance(
            decision,
            dict,
        ):

            return None

        side = decision.get("side")

        if side not in (
            "BUY",
            "SELL",
        ):

            return None

        # -------------------------------------------------
        # SYMBOL
        # -------------------------------------------------

        symbol = decision.get(
            "symbol"
        )

        if not symbol and isinstance(
            analysis,
            dict,
        ):

            symbol = analysis.get(
                "symbol"
            )

        # Never assume BTC or any other coin.
        if not symbol:

            return None

        symbol = str(
            symbol
        ).upper()

        # -------------------------------------------------
        # EXISTING ACTIVE SIGNAL
        # -------------------------------------------------

        active = self._active_signals.get(
            symbol
        )

        if active is not None:

            if active.get("status") == "OPEN":

                print(
                    "SIGNAL LOGGER BLOCK:",
                    symbol,
                    side,
                    "already has active signal:",
                    active.get("side")
                )

                return None
        # -------------------------------------------------
        # CREATE SIGNAL
        # -------------------------------------------------

        now = datetime.now().isoformat()

        record = {

            "id":
                (
                    f"{symbol}-"
                    f"{side}-"
                    f"{uuid4().hex[:12]}"
                ),

            "time":
                now,

            "symbol":
                symbol,

            "side":
                side,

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
                    0,
                ),

            "strategy":
                decision.get(
                    "strategy",
                    "UNKNOWN",
                ),

            "mode":
                decision.get(
                    "mode",
                    "SWING",
                ),

            "quantity":
                decision.get(
                    "position_size",
                ),

            "leverage":
                decision.get(
                    "recommended_leverage",
                    1,
                ),

            "status":
                "OPEN",

            "analysis":
                analysis or {},

        }

        # -------------------------------------------------
        # SAVE TO SIGNAL JSONL
        # -------------------------------------------------

        try:

            with open(
                self.manager.signal_file,
                "a",
                encoding="utf-8",
            ) as file:

                file.write(
                    json.dumps(
                        record,
                        default=str,
                    )
                    + "\n"
                )

        except OSError as error:

            print(
                "SIGNAL LOGGER ERROR:",
                error,
            )

            return None

        # -------------------------------------------------
        # UPDATE ACTIVE SIGNAL
        # -------------------------------------------------

        self._active_signals[
            symbol
        ] = record

        self._save_active_signals()

        # -------------------------------------------------
        # DEBUG
        # -------------------------------------------------

        print(
            "\n========== SIGNAL LOGGER =========="
        )

        print(
            "SIGNAL SAVED"
        )

        print(
            "File       :",
            self.manager.signal_file,
        )

        print(
            "Symbol     :",
            symbol,
        )

        print(
            "Side       :",
            side,
        )

        print(
            "Strategy   :",
            record["strategy"],
        )

        print(
            "Confidence :",
            record["confidence"],
        )

        print(
            "Entry      :",
            record["entry"],
        )

        print(
            "Stop Loss  :",
            record["stop_loss"],
        )

        print(
            "Take Profit:",
            record["take_profit"],
        )

        print(
            "===================================\n"
        )

        return record

    # =================================================
    # LOG VALID TRADE CANDIDATE
    #
    # This is used BEFORE the Decision Engine can
    # convert the candidate into WAIT.
    # =================================================

    # =================================================
# FORCE LOG CANDIDATE
#
# Used BEFORE DecisionEngine converts the signal
# into WAIT.
# =================================================

    def log_candidate(
        self,
        candidate,
        analysis=None,
    ):

        if not isinstance(candidate, dict):

            return None

        if not candidate.get("valid", False):

            return None

        side = candidate.get("side")

        if side not in ("BUY", "SELL"):

            return None

        # -------------------------------------------------
        # SYMBOL
        # -------------------------------------------------

        symbol = candidate.get("symbol")

        if not symbol and isinstance(analysis, dict):

            symbol = analysis.get("symbol")

        if not symbol:

            return None

        # -------------------------------------------------
        # DECISION
        # -------------------------------------------------

        decision = {

            "side":
                side,

            "entry":
                candidate.get("entry"),

            "stop_loss":
                candidate.get("stop_loss"),

            "take_profit":
                candidate.get("take_profit"),

            "confidence":
                candidate.get("confidence", 0),

            "strategy":
                candidate.get(
                    "strategy",
                    "UNKNOWN",
                ),

            "mode":
                candidate.get(
                    "mode",
                    "SWING",
                ),

            "symbol":
                symbol,

        }

        return self.log(
            decision,
            analysis,
        )

    # =================================================
    # ACTIVE SIGNAL
    # =================================================

    def active_for(
        self,
        symbol,
    ):

        if not symbol:

            return None

        return self._active_signals.get(
            str(
                symbol
            ).upper()
        )

    # =================================================
    # CLOSE SIGNAL
    # =================================================

    def close(
        self,
        signal_id,
        outcome,
    ):

        symbol, active = (
            self._find_active_signal(
                signal_id
            )
        )

        if active is None:

            return None

        event = {

            "event":
                "LIFECYCLE",

            "signal_id":
                signal_id,

            "symbol":
                symbol,

            "status":
                "CLOSED",

            "time":
                datetime.now().isoformat(),

            "outcome":
                outcome,

        }

        try:

            with open(
                self.manager.signal_file,
                "a",
                encoding="utf-8",
            ) as file:

                file.write(
                    json.dumps(
                        event,
                        default=str,
                    )
                    + "\n"
                )

        except OSError as error:

            print(
                "SIGNAL LOGGER CLOSE ERROR:",
                error,
            )

            return None

        # Remove from active signals so that
        # the next BUY or SELL can be generated.

        del self._active_signals[
            symbol
        ]

        self._save_active_signals()

        return event

    # =================================================
    # FIND ACTIVE SIGNAL
    # =================================================

    def _find_active_signal(
        self,
        signal_id,
    ):

        for (
            symbol,
            record,
        ) in self._active_signals.items():

            if record.get(
                "id"
            ) == signal_id:

                return (
                    symbol,
                    record,
                )

        return (
            None,
            None,
        )

    # =================================================
    # LOAD ACTIVE SIGNALS
    # =================================================

    def _load_active_signals(
        self,
    ):

        path = (
            self.manager.active_signal_file
        )

        if not path.exists():

            return {}

        try:

            with open(
                path,
                encoding="utf-8",
            ) as file:

                data = json.load(
                    file
                )

        except (
            OSError,
            json.JSONDecodeError,
        ):

            return {}

        if not isinstance(
            data,
            dict,
        ):

            return {}

        return data

    # =================================================
    # SAVE ACTIVE SIGNALS
    # =================================================

    def _save_active_signals(
        self,
    ):

        try:

            with open(
                self.manager.active_signal_file,
                "w",
                encoding="utf-8",
            ) as file:

                json.dump(
                    self._active_signals,
                    file,
                    indent=2,
                    default=str,
                )

        except OSError as error:

            print(
                "SIGNAL LOGGER ACTIVE FILE ERROR:",
                error,
            )