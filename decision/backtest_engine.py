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
    # Aggregate lower timeframe candles
    # ---------------------------------------------------------

    def _aggregate_candles(
        self,
        candles,
        minutes,
    ):

        if not candles:
            return []

        interval = minutes * 60

        buckets = {}

        for candle in candles:

            timestamp = int(
                candle["time"]
            )

            bucket_time = (
                timestamp // interval
            ) * interval

            if bucket_time not in buckets:

                buckets[bucket_time] = {
                    "time": bucket_time,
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

                current = buckets[
                    bucket_time
                ]

                current["high"] = max(
                    current["high"],
                    candle["high"],
                )

                current["low"] = min(
                    current["low"],
                    candle["low"],
                )

                current["close"] = candle[
                    "close"
                ]

                current["volume"] += candle.get(
                    "volume",
                    0,
                )

        return [
            buckets[key]
            for key in sorted(buckets)
        ]

    # ---------------------------------------------------------
    # Check historical TP / SL
    # ---------------------------------------------------------

    def _check_exit(
        self,
        position,
        candle,
    ):

        if position is None:
            return None

        side = position["side"]

        sl = position["stop_loss"]
        tp = position["take_profit"]

        high = candle["high"]
        low = candle["low"]

        # -----------------------------------------------------
        # BUY
        # -----------------------------------------------------

        if side == "BUY":

            sl_hit = low <= sl
            tp_hit = high >= tp

        # -----------------------------------------------------
        # SELL
        # -----------------------------------------------------

        else:

            sl_hit = high >= sl
            tp_hit = low <= tp

        # -----------------------------------------------------
        # Both levels touched in the same candle.
        #
        # We cannot know which occurred first because OHLC data
        # does not contain intrabar sequencing.
        #
        # Conservative assumption:
        # count STOP LOSS first.
        # -----------------------------------------------------

        if sl_hit:

            return {
                "exit": sl,
                "reason": "STOP LOSS",
            }

        if tp_hit:

            return {
                "exit": tp,
                "reason": "TAKE PROFIT",
            }

        return None

    # ---------------------------------------------------------
    # Calculate PnL
    # ---------------------------------------------------------

    def _pnl(
        self,
        position,
        exit_price,
    ):

        if position["side"] == "BUY":

            return (
                exit_price
                - position["entry"]
            )

        return (
            position["entry"]
            - exit_price
        )

    # ---------------------------------------------------------
    # Create completed backtest trade
    # ---------------------------------------------------------

    def _complete_trade(
        self,
        position,
        candle,
        exit_data,
    ):

        entry = position["entry"]
        exit_price = exit_data["exit"]

        pnl = self._pnl(
            position,
            exit_price,
        )

        if position["side"] == "BUY":

            risk_per_unit = (
                entry
                - position["stop_loss"]
            )

        else:

            risk_per_unit = (
                position["stop_loss"]
                - entry
            )

        if risk_per_unit > 0:

            r_multiple = (
                pnl / risk_per_unit
            )

        else:

            r_multiple = 0

        opened_at = position[
            "opened_at"
        ]

        closed_at = candle[
            "time"
        ]

        return {
            "signal_id": (
                position["signal_id"]
            ),
            "symbol": position[
                "symbol"
            ],
            "strategy": position[
                "strategy"
            ],
            "side": position[
                "side"
            ],
            "entry": entry,
            "exit": exit_price,
            "stop_loss": position[
                "stop_loss"
            ],
            "take_profit": position[
                "take_profit"
            ],
            "opened_at": opened_at,
            "closed_at": closed_at,
            "duration_seconds": (
                closed_at
                - opened_at
            ),
            "exit_reason": exit_data[
                "reason"
            ],
            "pnl": pnl,
            "risk_per_unit": risk_per_unit,
            "r_multiple": r_multiple,
            "confidence": position[
                "confidence"
            ],
            "timeframe": position[
                "timeframe"
            ],
            "mode": position[
                "mode"
            ],
            "backtest": True,
        }

    # ---------------------------------------------------------
    # Run backtest
    # ---------------------------------------------------------

    def run(
        self,
        candles,
        balance,
        symbol,
        trade_mode="SCALP",
    ):

        candles = sorted(
            candles,
            key=lambda candle: candle["time"],
        )

        decisions = []

        completed_trades = []

        position = None

        self.analysis.decision.trade_manager.active_trade = None

        # -----------------------------------------------------
        # Minimum history
        # -----------------------------------------------------

        for index in range(
            100,
            len(candles),
        ):

            visible = candles[
                : index + 1
            ]

            current_candle = visible[-1]

            # -------------------------------------------------
            # Build ONLY from candles currently available.
            # -------------------------------------------------

            candles_5m = (
                self._aggregate_candles(
                    visible,
                    5,
                )
            )

            candles_15m = (
                self._aggregate_candles(
                    visible,
                    15,
                )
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
            # First check whether an already-open trade has
            # reached TP or SL.
            #
            # This uses the CURRENT candle only.
            # -------------------------------------------------

            if position is not None:

                exit_data = self._check_exit(
                    position,
                    current_candle,
                )

                if exit_data:

                    completed_trade = (
                        self._complete_trade(
                            position,
                            current_candle,
                            exit_data,
                        )
                    )

                    completed_trades.append(
                        completed_trade
                    )

                    position = None

            # -------------------------------------------------
            # Analyze current market.
            # -------------------------------------------------

            result = self.analysis.analyze(
                visible,
                balance=balance,
                position=position,
                timeframe="1m",
                symbol=symbol,
                higher_timeframes=higher_timeframes,
                trade_mode=trade_mode,
                backtest=True,
            )

            decision = result[
                "decision"
            ]

            decisions.append(
                {
                    "time": current_candle[
                        "time"
                    ],
                    "price": current_candle[
                        "close"
                    ],
                    "symbol": symbol,
                    "mode": trade_mode,
                    "decision": deepcopy(
                        decision
                    ),
                }
            )

            # -------------------------------------------------
            # Open ONLY a genuinely approved signal.
            # -------------------------------------------------

            if position is None:

                approved = decision.get(
                    "valid",
                    False,
                )

                side = decision.get(
                    "side"
                )

                entry = decision.get(
                    "entry"
                )

                stop_loss = decision.get(
                    "stop_loss"
                )

                take_profit = decision.get(
                    "take_profit"
                )

                if (
                    approved
                    and side in (
                        "BUY",
                        "SELL",
                    )
                    and entry is not None
                    and stop_loss is not None
                    and take_profit is not None
                ):

                    position = {
                        "signal_id": (
                            f"BT-{symbol}-"
                            f"{trade_mode}-"
                            f"{current_candle['time']}"
                        ),
                        "symbol": symbol,
                        "strategy": decision.get(
                            "strategy"
                        ),
                        "side": side,
                        "entry": entry,
                        "stop_loss": stop_loss,
                        "take_profit": take_profit,
                        "opened_at": current_candle[
                            "time"
                        ],
                        "confidence": decision.get(
                            "confidence",
                            0,
                        ),
                        "timeframe": "1m",
                        "mode": trade_mode,
                    }

        return {
            "symbol": symbol,
            "mode": trade_mode,
            "decisions": decisions,
            "completed_trades": completed_trades,
            "open_position": position,
        }