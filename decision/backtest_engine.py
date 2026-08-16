"""
AEGIS Historical Backtesting Engine
"""

from copy import deepcopy


class BacktestEngine:

    def __init__(
        self,
        analysis_service,
    ):

        self.analysis = analysis_service

    # ---------------------------------------------------------
    # Candle aggregation
    # ---------------------------------------------------------

    def _aggregate_candles(
        self,
        candles,
        timeframe_minutes,
    ):

        if not candles:
            return []

        timeframe_seconds = timeframe_minutes * 60

        buckets = {}

        for candle in candles:

            timestamp = int(candle["time"])

            bucket = (
                timestamp // timeframe_seconds
            ) * timeframe_seconds

            if bucket not in buckets:

                buckets[bucket] = {
                    "time": bucket,
                    "open": candle["open"],
                    "high": candle["high"],
                    "low": candle["low"],
                    "close": candle["close"],
                    "volume": candle.get(
                        "volume",
                        0,
                    ),
                }

            else:

                current = buckets[bucket]

                current["high"] = max(
                    current["high"],
                    candle["high"],
                )

                current["low"] = min(
                    current["low"],
                    candle["low"],
                )

                current["close"] = candle["close"]

                current["volume"] += candle.get(
                    "volume",
                    0,
                )

        return [
            buckets[key]
            for key in sorted(buckets)
        ]

    # ---------------------------------------------------------
    # Higher timeframe context
    # ---------------------------------------------------------

    def _higher_timeframes(
        self,
        candles,
    ):

        candles_5m = self._aggregate_candles(
            candles,
            5,
        )

        candles_15m = self._aggregate_candles(
            candles,
            15,
        )

        if not candles_5m or not candles_15m:
            return None

        return {
            "5m": self.analysis.timeframe_summary(
                candles_5m,
                "5m",
                self._symbol,
            ),
            "15m": self.analysis.timeframe_summary(
                candles_15m,
                "15m",
                self._symbol,
            ),
        }

    # ---------------------------------------------------------
    # Run
    # ---------------------------------------------------------

    def run(
        self,
        candles,
        balance,
        symbol,
        trade_mode="SCALP",
    ):

        self._symbol = symbol

        candles = sorted(
            candles,
            key=lambda candle: candle["time"],
        )

        results = []

        completed_trades = []

        position = None

        # -----------------------------------------------------
        # Candle-by-candle simulation
        # -----------------------------------------------------

        for index in range(
            0,
            len(candles),
        ):

            # Never analyze until enough history exists.
            if index < 100:
                continue

            # IMPORTANT:
            # The current candle is the newest candle available
            # to the decision.
            #
            # No candles after this index are visible.
            visible_candles = candles[
                : index + 1
            ]

            current_price = visible_candles[-1][
                "close"
            ]

            # -------------------------------------------------
            # Build higher-timeframe context from ONLY candles
            # available up to this point.
            # -------------------------------------------------

            candles_5m = self._aggregate_candles(
                visible_candles,
                5,
            )

            candles_15m = self._aggregate_candles(
                visible_candles,
                15,
            )

            if (
                len(candles_5m) < 60
                or len(candles_15m) < 60
            ):
                continue

            higher_timeframes = {

                "5m": self.analysis.timeframe_summary(
                    candles_5m,
                    "5m",
                    symbol,
                ),

                "15m": self.analysis.timeframe_summary(
                    candles_15m,
                    "15m",
                    symbol,
                ),
            }

            # -------------------------------------------------
            # Run the SAME live analysis pipeline.
            # -------------------------------------------------

            result = self.analysis.analyze(
                visible_candles,
                balance=balance,
                position=position,
                timeframe="1m",
                symbol=symbol,
                higher_timeframes=higher_timeframes,
                trade_mode=trade_mode,
            )

            decision = result["decision"]

            # -------------------------------------------------
            # Record every decision separately.
            #
            # This is BACKTEST output only.
            # It is NOT written to live signal storage.
            # -------------------------------------------------

            results.append(
                {
                    "time": visible_candles[-1]["time"],
                    "price": current_price,
                    "symbol": symbol,
                    "mode": trade_mode,
                    "decision": deepcopy(
                        decision
                    ),
                }
            )

            # -------------------------------------------------
            # Position lifecycle
            # -------------------------------------------------

            trade_status = decision.get(
                "trade_status",
                {},
            )

            if trade_status.get("closed"):

                trade = trade_status.get(
                    "trade"
                )

                if trade:

                    completed_trades.append(
                        deepcopy(trade)
                    )

                position = None

            # -------------------------------------------------
            # Open a position only when AEGIS actually
            # approves a BUY/SELL signal.
            # -------------------------------------------------

            side = decision.get(
                "side"
            )

            approved = decision.get(
                "valid",
                False,
            )

            if (
                approved
                and side in (
                    "BUY",
                    "SELL",
                )
                and position is None
            ):

                position = {
                    "symbol": symbol,
                    "side": side,
                    "entry": decision.get(
                        "entry"
                    ),
                    "stop_loss": decision.get(
                        "stop_loss"
                    ),
                    "take_profit": decision.get(
                        "take_profit"
                    ),
                    "opened_at": visible_candles[-1][
                        "time"
                    ],
                    "strategy": decision.get(
                        "strategy"
                    ),
                    "confidence": decision.get(
                        "confidence"
                    ),
                    "timeframe": "1m",
                    "mode": trade_mode,
                }

        return {
            "symbol": symbol,
            "mode": trade_mode,
            "decisions": results,
            "completed_trades": completed_trades,
        }