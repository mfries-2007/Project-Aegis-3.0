"""
AEGIS Historical Backtesting Engine
"""

from copy import deepcopy


class BacktestEngine:

    # ---------------------------------------------------------
    # Configuration
    # ---------------------------------------------------------

    LOT_SIZE = {
        "BTCUSD": 0.001,
        "ETHUSD": 0.001,
    }

    # Fee rate is configurable.
    # Example:
    # 0.0005 = 0.05%
    #
    # This is intentionally NOT hard-coded to a Delta fee because
    # the existing AEGIS fee configuration was not present in the
    # supplied backtest code.
    DEFAULT_FEE_RATE = 0.00059
    # Do not accept setups whose target cannot cover realistic round-trip
    # fees plus a meaningful fraction of the stop risk.
    MIN_NET_REWARD_R = 1.0

    # ---------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------

    def __init__(
        self,
        analysis_service,
        fee_rate=None,
    ):
        self.analysis = analysis_service

        if fee_rate is None:
            fee_rate = self.DEFAULT_FEE_RATE

        self.fee_rate = float(fee_rate)

    # ---------------------------------------------------------
    # Lot Size
    # ---------------------------------------------------------

    def _lot_size(
        self,
        symbol,
    ):
        return float(
            self.LOT_SIZE.get(
                symbol.upper(),
                0.001,
            )
        )

    # ---------------------------------------------------------
    # Convert lots to BTC quantity
    # ---------------------------------------------------------

    def _lots_to_quantity(
        self,
        symbol,
        lots,
    ):
        lot_size = self._lot_size(
            symbol
        )

        return (
            float(lots)
            * lot_size
        )

    # ---------------------------------------------------------
    # Normalize lots
    # ---------------------------------------------------------

    def _normalize_lots(
        self,
        lots,
    ):
        try:
            lots = float(lots)
        except (
            TypeError,
            ValueError,
        ):
            return 0

        if lots <= 0:
            return 0

        return max(
            1,
            int(lots),
        )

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
        # Both levels touched in same candle.
        #
        # OHLC data cannot tell us which occurred first.
        #
        # Conservative assumption:
        # STOP LOSS first.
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
    # Calculate Gross PnL
    #
    # IMPORTANT:
    #
    # PnL is now based on actual BTC quantity.
    #
    # Example:
    #
    # BTC = $80,000
    # Move = $100
    # 1 lot = 0.001 BTC
    #
    # Gross PnL:
    #
    # $100 × 0.001 = $0.10
    #
    # ---------------------------------------------------------

    def _gross_pnl(
        self,
        position,
        exit_price,
    ):
        entry = float(
            position["entry"]
        )

        exit_price = float(
            exit_price
        )

        quantity = float(
            position["quantity"]
        )

        if position["side"] == "BUY":

            price_difference = (
                exit_price
                - entry
            )

        else:

            price_difference = (
                entry
                - exit_price
            )

        return (
            price_difference
            * quantity
        )

    # ---------------------------------------------------------
    # Calculate Trading Fee
    # ---------------------------------------------------------

    def _fee(
        self,
        price,
        quantity,
    ):
        return (
            float(price)
            * float(quantity)
            * self.fee_rate
        )

    def _fee_efficient(
        self,
        side,
        entry,
        stop_loss,
        take_profit,
        quantity,
    ):
        """Reject minimum-lot trades whose expected reward is fee-negative."""
        risk = abs(float(entry) - float(stop_loss)) * float(quantity)
        if risk <= 0:
            return False

        round_trip_fees = (
            self._fee(entry, quantity)
            + self._fee(take_profit, quantity)
        )
        if side == "BUY":
            gross_reward = (
                float(take_profit) - float(entry)
            ) * float(quantity)
        else:
            gross_reward = (
                float(entry) - float(take_profit)
            ) * float(quantity)

        net_reward = gross_reward - round_trip_fees
        return net_reward / risk >= self.MIN_NET_REWARD_R

    # ---------------------------------------------------------
    # Complete Trade
    # ---------------------------------------------------------

    def _complete_trade(
        self,
        position,
        candle,
        exit_data,
        balance_before,
    ):
        entry = float(
            position["entry"]
        )

        exit_price = float(
            exit_data["exit"]
        )

        quantity = float(
            position["quantity"]
        )

        lots = int(
            position["lots"]
        )

        # -----------------------------------------------------
        # Gross PnL
        # -----------------------------------------------------

        gross_pnl = self._gross_pnl(
            position,
            exit_price,
        )

        # -----------------------------------------------------
        # Fees
        # -----------------------------------------------------

        entry_fee = self._fee(
            entry,
            quantity,
        )

        exit_fee = self._fee(
            exit_price,
            quantity,
        )

        total_fees = (
            entry_fee
            + exit_fee
        )

        # -----------------------------------------------------
        # Net PnL
        # -----------------------------------------------------

        net_pnl = (
            gross_pnl
            - total_fees
        )

        # -----------------------------------------------------
        # Risk
        # -----------------------------------------------------

        if position["side"] == "BUY":

            risk_per_unit = (
                entry
                - float(
                    position["stop_loss"]
                )
            )

        else:

            risk_per_unit = (
                float(
                    position["stop_loss"]
                )
                - entry
            )

        # -----------------------------------------------------
        # Monetary Risk
        #
        # Price risk × actual quantity
        # -----------------------------------------------------

        risk_amount = (
            risk_per_unit
            * quantity
        )

        # -----------------------------------------------------
        # R Multiple
        #
        # Fees are deliberately excluded from R calculation.
        # R represents the price-risk structure of the trade.
        # -----------------------------------------------------

        if risk_amount > 0:

            r_multiple = (
                gross_pnl
                / risk_amount
            )

        else:

            r_multiple = 0.0

        # -----------------------------------------------------
        # Balance after trade
        # -----------------------------------------------------

        balance_after = (
            float(balance_before)
            + net_pnl
        )

        opened_at = position[
            "opened_at"
        ]

        closed_at = candle[
            "time"
        ]

        return {
            "signal_id": position[
                "signal_id"
            ],

            "symbol": position[
                "symbol"
            ],

            "strategy": position[
                "strategy"
            ],

            "side": position[
                "side"
            ],

            # -------------------------------------------------
            # Price
            # -------------------------------------------------

            "entry": entry,

            "exit": exit_price,

            "stop_loss": position[
                "stop_loss"
            ],

            "take_profit": position[
                "take_profit"
            ],

            # -------------------------------------------------
            # Lot Accounting
            # -------------------------------------------------

            "lots": lots,

            "lot_size": position[
                "lot_size"
            ],

            "quantity": quantity,

            # -------------------------------------------------
            # Balance Accounting
            # -------------------------------------------------

            "balance_before": (
                float(balance_before)
            ),

            "balance_after": (
                balance_after
            ),

            # -------------------------------------------------
            # PnL
            # -------------------------------------------------

            "gross_pnl": gross_pnl,

            "entry_fee": entry_fee,

            "exit_fee": exit_fee,

            "total_fees": total_fees,

            "pnl": net_pnl,

            # -------------------------------------------------
            # Risk
            # -------------------------------------------------

            "risk_per_unit": (
                risk_per_unit
            ),

            "risk_amount": (
                risk_amount
            ),

            "r_multiple": (
                r_multiple
            ),

            # -------------------------------------------------
            # Timing
            # -------------------------------------------------

            "opened_at": opened_at,

            "closed_at": closed_at,

            "duration_seconds": (
                closed_at
                - opened_at
            ),

            # -------------------------------------------------
            # Exit
            # -------------------------------------------------

            "exit_reason": exit_data[
                "reason"
            ],

            # -------------------------------------------------
            # Decision Information
            # -------------------------------------------------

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
    # Extract Lots From Decision
    # ---------------------------------------------------------

    def _extract_lots(
        self,
        decision,
        balance,
        entry,
    ):
        """
        Extract the number of lots from the decision.

        Priority:

        1. decision["lots"]
        2. decision["position_size"]
        3. fallback = 1 lot

        position_size may represent lots in the current AEGIS
        decision system. If it is not available, one lot is used.
        """

        lots = decision.get(
            "lots"
        )

        if lots is None:

            lots = decision.get(
                "position_size"
            )

        if lots is None:

            lots = 1

        lots = self._normalize_lots(
            lots
        )

        if lots <= 0:

            lots = 1

        return lots

    # ---------------------------------------------------------
    # Run Backtest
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

        # -----------------------------------------------------
        # IMPORTANT
        #
        # This is the actual evolving backtest balance.
        #
        # It starts with the supplied starting balance and is
        # updated after every completed trade.
        # -----------------------------------------------------

        current_balance = float(
            balance
        )

        starting_balance = float(
            balance
        )

        # -----------------------------------------------------
        # Reset live trade manager state
        # -----------------------------------------------------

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

            current_candle = visible[
                -1
            ]

            # -------------------------------------------------
            # Build 5m candles
            # -------------------------------------------------

            candles_5m = (
                self._aggregate_candles(
                    visible,
                    5,
                )
            )

            # -------------------------------------------------
            # Build 15m candles
            # -------------------------------------------------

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

            # -------------------------------------------------
            # Higher timeframe analysis
            # -------------------------------------------------

            higher_timeframes = {

                "5m": (
                    self.analysis.timeframe_summary(
                        candles_5m,
                        "5m",
                        symbol,
                    )
                ),

                "15m": (
                    self.analysis.timeframe_summary(
                        candles_15m,
                        "15m",
                        symbol,
                    )
                ),
            }

            # -------------------------------------------------
            # First check existing position
            #
            # TP / SL must be checked BEFORE creating a new
            # decision for the current candle.
            # -------------------------------------------------

            if position is not None:

                exit_data = (
                    self._check_exit(
                        position,
                        current_candle,
                    )
                )

                if exit_data:

                    completed_trade = (
                        self._complete_trade(
                            position,
                            current_candle,
                            exit_data,
                            current_balance,
                        )
                    )

                    completed_trades.append(
                        completed_trade
                    )

                    # -----------------------------------------
                    # IMPORTANT:
                    #
                    # Balance now includes the completed
                    # trade's NET PnL after fees.
                    # -----------------------------------------

                    current_balance = (
                        completed_trade[
                            "balance_after"
                        ]
                    )

                    position = None

            # -------------------------------------------------
            # Analyze Current Market
            #
            # IMPORTANT:
            #
            # Pass the CURRENT balance, not the original
            # starting balance.
            # -------------------------------------------------

            result = self.analysis.analyze(
                visible,

                balance=current_balance,

                position=position,

                timeframe="1m",

                symbol=symbol,

                higher_timeframes=(
                    higher_timeframes
                ),

                trade_mode=trade_mode,

                backtest=True,
            )

            decision = result[
                "decision"
            ]

            # -------------------------------------------------
            # Store decision
            # -------------------------------------------------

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

                    "balance": (
                        current_balance
                    ),

                    "decision": deepcopy(
                        decision
                    ),
                }
            )

            # -------------------------------------------------
            # Open ONLY approved signal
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

                # -------------------------------------------------
                # Validate basic decision
                # -------------------------------------------------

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

                    entry = float(
                        entry
                    )

                    # ---------------------------------------------
                    # Determine lot count
                    # ---------------------------------------------

                    lots = self._extract_lots(
                        decision,
                        current_balance,
                        entry,
                    )

                    # ---------------------------------------------
                    # Determine actual BTC quantity
                    # ---------------------------------------------

                    lot_size = self._lot_size(
                        symbol
                    )

                    quantity = (
                        lots
                        * lot_size
                    )

                    # ---------------------------------------------
                    # Do not allow zero quantity
                    # ---------------------------------------------

                    if quantity <= 0:
                        continue

                    if not self._fee_efficient(
                        side,
                        entry,
                        stop_loss,
                        take_profit,
                        quantity,
                    ):
                        continue

                    # ---------------------------------------------
                    # Entry fee
                    #
                    # This is recorded immediately as a cost
                    # associated with opening the position.
                    #
                    # We don't deduct it from current_balance
                    # yet because the position has not closed.
                    #
                    # The final completed trade deducts both
                    # entry and exit fees from realized PnL.
                    # ---------------------------------------------

                    entry_fee = self._fee(
                        entry,
                        quantity,
                    )

                    # ---------------------------------------------
                    # Create position
                    # ---------------------------------------------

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

                        "stop_loss": float(
                            stop_loss
                        ),

                        "take_profit": float(
                            take_profit
                        ),

                        # -----------------------------------------
                        # LOT SYSTEM
                        # -----------------------------------------

                        "lots": lots,

                        "lot_size": lot_size,

                        "quantity": quantity,

                        # -----------------------------------------
                        # Balance snapshot
                        # -----------------------------------------

                        "balance_before": (
                            current_balance
                        ),

                        # -----------------------------------------
                        # Entry fee snapshot
                        # -----------------------------------------

                        "entry_fee": entry_fee,

                        # -----------------------------------------
                        # Timing
                        # -----------------------------------------

                        "opened_at": (
                            current_candle[
                                "time"
                            ]
                        ),

                        # -----------------------------------------
                        # Decision information
                        # -----------------------------------------

                        "confidence": decision.get(
                            "confidence",
                            0,
                        ),

                        "timeframe": "1m",

                        "mode": trade_mode,
                    }

        # A position still open at the end of the dataset is an explicit
        # timeout, not an omitted trade. This keeps the report honest.
        if position is not None and candles:
            final_candle = candles[-1]
            completed_trade = self._complete_trade(
                position,
                final_candle,
                {
                    "exit": final_candle["close"],
                    "reason": "TIMEOUT",
                },
                current_balance,
            )
            completed_trades.append(completed_trade)
            current_balance = completed_trade["balance_after"]
            position = None

        # ---------------------------------------------------------
        # Final Result
        # ---------------------------------------------------------

        return {

            "symbol": symbol,

            "mode": trade_mode,

            # -----------------------------------------------------
            # Balance
            # -----------------------------------------------------

            "starting_balance": (
                starting_balance
            ),

            "ending_balance": (
                current_balance
            ),

            "net_pnl": (
                current_balance
                - starting_balance
            ),

            # -----------------------------------------------------
            # Decisions / Trades
            # -----------------------------------------------------

            "decisions": decisions,

            "completed_trades": (
                completed_trades
            ),

            "open_position": position,

            # -----------------------------------------------------
            # Fee Information
            # -----------------------------------------------------

            "fee_rate": self.fee_rate,

            # -----------------------------------------------------
            # Lot Information
            # -----------------------------------------------------

            "lot_size": self._lot_size(
                symbol
            ),
        }