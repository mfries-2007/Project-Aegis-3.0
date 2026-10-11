"""
AEGIS Backtest Report
"""


class BacktestReport:

    # ---------------------------------------------------------
    # Initialization
    # ---------------------------------------------------------

    def __init__(self):
        pass

    # ---------------------------------------------------------
    # Safe float conversion
    # ---------------------------------------------------------

    def _float(
        self,
        value,
        default=0.0,
    ):
        try:
            return float(value)
        except (
            TypeError,
            ValueError,
        ):
            return default

    # ---------------------------------------------------------
    # Best trade
    # ---------------------------------------------------------

    def _best_trade(
        self,
        trades,
        side,
    ):
        side_trades = [
            trade
            for trade in trades
            if trade.get("side") == side
        ]

        if not side_trades:
            return None

        return max(
            side_trades,
            key=lambda trade: self._float(
                trade.get("pnl", 0)
            ),
        )

    # ---------------------------------------------------------
    # Worst trade
    # ---------------------------------------------------------

    def _worst_trade(
        self,
        trades,
        side,
    ):
        side_trades = [
            trade
            for trade in trades
            if trade.get("side") == side
        ]

        if not side_trades:
            return None

        return min(
            side_trades,
            key=lambda trade: self._float(
                trade.get("pnl", 0)
            ),
        )

    # ---------------------------------------------------------
    # Trade summary
    # ---------------------------------------------------------

    def _trade_summary(
        self,
        trade,
        trade_number,
    ):
        pnl = self._float(
            trade.get("pnl", 0)
        )

        gross_pnl = self._float(
            trade.get("gross_pnl", pnl)
        )

        entry_fee = self._float(
            trade.get("entry_fee", 0)
        )

        exit_fee = self._float(
            trade.get("exit_fee", 0)
        )

        total_fees = self._float(
            trade.get(
                "total_fees",
                entry_fee + exit_fee,
            )
        )

        duration = self._float(
            trade.get(
                "duration_seconds",
                0,
            )
        )

        duration_minutes = (
            duration / 60.0
        )

        duration_hours = (
            duration / 3600.0
        )

        balance_before = self._float(
            trade.get(
                "balance_before",
                0,
            )
        )

        balance_after = self._float(
            trade.get(
                "balance_after",
                balance_before + pnl,
            )
        )

        lots = self._float(
            trade.get(
                "lots",
                0,
            )
        )

        quantity = self._float(
            trade.get(
                "quantity",
                0,
            )
        )

        leverage = trade.get(
            "leverage"
        )

        if leverage is None:
            leverage = "--"

        return {
            "trade_number": trade_number,

            "signal_id": trade.get(
                "signal_id"
            ),

            "symbol": trade.get(
                "symbol"
            ),

            "side": trade.get(
                "side"
            ),

            "strategy": trade.get(
                "strategy",
                "UNKNOWN",
            ),

            "mode": trade.get(
                "mode"
            ),

            # -------------------------------------------------
            # Market context (AI learning factors)
            # -------------------------------------------------

            "regime": trade.get(
                "regime"
            ),

            "entry_factors": trade.get(
                "entry_factors"
            ),

            # -------------------------------------------------
            # Position
            # -------------------------------------------------

            "lots": int(lots)
            if lots >= 0
            else 0,

            "lot_size": self._float(
                trade.get(
                    "lot_size",
                    0,
                )
            ),

            "quantity": quantity,

            # -------------------------------------------------
            # Price
            # -------------------------------------------------

            "entry": self._float(
                trade.get(
                    "entry",
                    0,
                )
            ),

            "exit": self._float(
                trade.get(
                    "exit",
                    0,
                )
            ),

            "stop_loss": self._float(
                trade.get(
                    "stop_loss",
                    0,
                )
            ),

            "take_profit": self._float(
                trade.get(
                    "take_profit",
                    0,
                )
            ),

            # -------------------------------------------------
            # PnL
            # -------------------------------------------------

            "gross_pnl": gross_pnl,

            "entry_fee": entry_fee,

            "exit_fee": exit_fee,

            "total_fees": total_fees,

            "pnl": pnl,

            "outcome": (
                "WIN"
                if pnl > 0
                else "LOSS"
                if pnl < 0
                else "BREAKEVEN"
            ),

            # -------------------------------------------------
            # Balance
            # -------------------------------------------------

            "balance_before": balance_before,

            "balance_after": balance_after,

            # -------------------------------------------------
            # Risk
            # -------------------------------------------------

            "risk_per_unit": self._float(
                trade.get(
                    "risk_per_unit",
                    0,
                )
            ),

            "risk_amount": self._float(
                trade.get(
                    "risk_amount",
                    0,
                )
            ),

            "r_multiple": self._float(
                trade.get(
                    "r_multiple",
                    0,
                )
            ),

            # -------------------------------------------------
            # Decision information
            # -------------------------------------------------

            "confidence": self._float(
                trade.get(
                    "confidence",
                    0,
                )
            ),

            "leverage": leverage,

            "timeframe": trade.get(
                "timeframe"
            ),

            # -------------------------------------------------
            # Timing
            # -------------------------------------------------

            "opened_at": trade.get(
                "opened_at"
            ),

            "closed_at": trade.get(
                "closed_at"
            ),

            "duration_seconds": duration,

            "duration_minutes": round(
                duration_minutes,
                2,
            ),

            "duration_hours": round(
                duration_hours,
                4,
            ),

            # -------------------------------------------------
            # Exit
            # -------------------------------------------------

            "exit_reason": trade.get(
                "exit_reason"
            ),

            "backtest": trade.get(
                "backtest",
                True,
            ),
        }

    # ---------------------------------------------------------
    # Generate report
    # ---------------------------------------------------------

    def generate(
        self,
        result,
    ):

        # The runner wraps the engine output one level deeper:
        #   runner_result = {"result": engine_output, "report": ..., ...}
        # The engine itself returns {"completed_trades": [...], ...}.
        # Read from the engine layer when present; fall back to legacy
        # top-level keys so callers that pass either shape both work.
        engine_result = (
            result.get("result")
            if isinstance(result, dict)
            and "result" in result
            else result
        )
        trades = (
            engine_result.get("completed_trades")
            if isinstance(engine_result, dict)
            else result.get("completed_trades")
        ) or []

        decisions = (
            engine_result.get("decisions")
            if isinstance(engine_result, dict)
            else result.get("decisions")
        ) or []

        symbol = result.get(
            "symbol"
        )

        mode = result.get(
            "mode"
        )

        # -----------------------------------------------------
        # Balance
        # -----------------------------------------------------

        starting_balance = self._float(
            result.get(
                "starting_balance",
                0,
            )
        )

        ending_balance = self._float(
            result.get(
                "ending_balance",
                starting_balance,
            )
        )

        net_pnl = self._float(
            result.get(
                "net_pnl",
                ending_balance - starting_balance,
            )
        )

        if starting_balance > 0:

            return_percent = (
                net_pnl
                / starting_balance
            ) * 100

        else:

            return_percent = 0.0

        # -----------------------------------------------------
        # Basic statistics
        # -----------------------------------------------------

        total_trades = len(
            trades
        )

        wins = 0
        losses = 0
        breakeven = 0

        long_trades = 0
        short_trades = 0

        long_wins = 0
        long_losses = 0

        short_wins = 0
        short_losses = 0

        long_pnl = 0.0
        short_pnl = 0.0

        total_gross_pnl = 0.0
        total_fees = 0.0
        total_r = 0.0

        durations = []

        strategy_stats = {}

        # -----------------------------------------------------
        # Process trades
        # -----------------------------------------------------

        trade_summaries = []

        for index, trade in enumerate(
            trades,
            start=1,
        ):

            summary = self._trade_summary(
                trade,
                index,
            )

            trade_summaries.append(
                summary
            )

            pnl = summary["pnl"]

            gross_pnl = summary[
                "gross_pnl"
            ]

            fees = summary[
                "total_fees"
            ]

            r_multiple = summary[
                "r_multiple"
            ]

            side = summary[
                "side"
            ]

            duration = summary[
                "duration_seconds"
            ]

            total_gross_pnl += (
                gross_pnl
            )

            total_fees += fees

            total_r += r_multiple

            durations.append(
                duration
            )

            # -------------------------------------------------
            # Outcome
            # -------------------------------------------------

            if pnl > 0:

                wins += 1

            elif pnl < 0:

                losses += 1

            else:

                breakeven += 1

            # -------------------------------------------------
            # Side
            # -------------------------------------------------

            if side == "BUY":

                long_trades += 1

                long_pnl += pnl

                if pnl > 0:

                    long_wins += 1

                elif pnl < 0:

                    long_losses += 1

            elif side == "SELL":

                short_trades += 1

                short_pnl += pnl

                if pnl > 0:

                    short_wins += 1

                elif pnl < 0:

                    short_losses += 1

            # -------------------------------------------------
            # Strategy
            # -------------------------------------------------

            strategy = summary.get(
                "strategy",
                "UNKNOWN",
            )

            if strategy not in strategy_stats:

                strategy_stats[
                    strategy
                ] = {
                    "trades": 0,
                    "wins": 0,
                    "losses": 0,
                    "breakeven": 0,
                    "pnl": 0.0,
                    "gross_pnl": 0.0,
                    "fees": 0.0,
                    "r": 0.0,
                    "long_trades": 0,
                    "long_wins": 0,
                    "long_pnl": 0.0,
                    "short_trades": 0,
                    "short_wins": 0,
                    "short_pnl": 0.0,
                }

            stats = strategy_stats[
                strategy
            ]

            stats["trades"] += 1

            if pnl > 0:

                stats["wins"] += 1

            elif pnl < 0:

                stats["losses"] += 1

            else:

                stats["breakeven"] += 1

            stats["pnl"] += pnl

            stats["gross_pnl"] += (
                gross_pnl
            )

            stats["fees"] += fees

            stats["r"] += r_multiple

            # -------------------------------------------------
            # Per-strategy long / short split
            # -------------------------------------------------

            if side == "BUY":

                stats["long_trades"] += 1
                stats["long_pnl"] += pnl

                if pnl > 0:
                    stats["long_wins"] += 1

            elif side == "SELL":

                stats["short_trades"] += 1
                stats["short_pnl"] += pnl

                if pnl > 0:
                    stats["short_wins"] += 1

        # -----------------------------------------------------
        # Skipped decisions
        # -----------------------------------------------------

        executed_decisions = sum(
            1
            for decision in decisions
            if decision.get(
                "decision",
                {},
            ).get(
                "side"
            )
            in (
                "BUY",
                "SELL",
            )
        )

        skipped = max(
            0,
            len(decisions)
            - executed_decisions,
        )

        # -----------------------------------------------------
        # Win rate
        # -----------------------------------------------------

        if total_trades > 0:

            win_rate = (
                wins
                / total_trades
            ) * 100

        else:

            win_rate = 0.0

        # -----------------------------------------------------
        # Long win rate
        # -----------------------------------------------------

        if long_trades > 0:

            long_win_rate = (
                long_wins
                / long_trades
            ) * 100

        else:

            long_win_rate = 0.0

        # -----------------------------------------------------
        # Short win rate
        # -----------------------------------------------------

        if short_trades > 0:

            short_win_rate = (
                short_wins
                / short_trades
            ) * 100

        else:

            short_win_rate = 0.0

        # -----------------------------------------------------
        # Average PnL
        # -----------------------------------------------------

        if total_trades > 0:

            average_pnl = (
                net_pnl
                / total_trades
            )

            average_r = (
                total_r
                / total_trades
            )

        else:

            average_pnl = 0.0
            average_r = 0.0

        # -----------------------------------------------------
        # Profit Factor
        # -----------------------------------------------------

        gross_profit = sum(
            trade["pnl"]
            for trade in trades
            if self._float(
                trade.get("pnl", 0)
            ) > 0
        )

        gross_loss = abs(
            sum(
                trade["pnl"]
                for trade in trades
                if self._float(
                    trade.get("pnl", 0)
                ) < 0
            )
        )

        if gross_loss > 0:

            profit_factor = (
                gross_profit
                / gross_loss
            )

        elif gross_profit > 0:

            profit_factor = float(
                "inf"
            )

        else:

            profit_factor = 0.0

        # -----------------------------------------------------
        # Expectancy
        # -----------------------------------------------------

        expectancy = average_pnl

        # -----------------------------------------------------
        # Average duration
        # -----------------------------------------------------

        if durations:

            average_duration = (
                sum(durations)
                / len(durations)
            )

        else:

            average_duration = 0.0

        # -----------------------------------------------------
        # Drawdown
        # -----------------------------------------------------

        equity = starting_balance

        peak = starting_balance

        max_drawdown = 0.0

        for trade in trades or []:

            equity = self._float(
                trade.get(
                    "balance_after",
                    equity
                    + self._float(
                        trade.get(
                            "pnl",
                            0,
                        )
                    ),
                )
            )

            peak = max(
                peak,
                equity,
            )

            drawdown = (
                peak
                - equity
            )

            max_drawdown = max(
                max_drawdown,
                drawdown,
            )

        # -----------------------------------------------------
        # Best / Worst trades
        # -----------------------------------------------------

        best_trade = (
            max(
                trades,
                key=lambda trade:
                self._float(
                    trade.get(
                        "pnl",
                        0,
                    )
                ),
            )
            if trades
            else None
        )

        worst_trade = (
            min(
                trades,
                key=lambda trade:
                self._float(
                    trade.get(
                        "pnl",
                        0,
                    )
                ),
            )
            if trades
            else None
        )

        best_long_trade = (
            self._best_trade(
                trades,
                "BUY",
            )
        )

        worst_long_trade = (
            self._worst_trade(
                trades,
                "BUY",
            )
        )

        best_short_trade = (
            self._best_trade(
                trades,
                "SELL",
            )
        )

        worst_short_trade = (
            self._worst_trade(
                trades,
                "SELL",
            )
        )

        # -----------------------------------------------------
        # Strategy statistics
        # -----------------------------------------------------

        for strategy, stats in strategy_stats.items():

            trade_count = stats[
                "trades"
            ]

            if trade_count > 0:

                stats["win_rate"] = (
                    stats["wins"]
                    / trade_count
                ) * 100

                stats["average_pnl"] = (
                    stats["pnl"]
                    / trade_count
                )

                stats["average_r"] = (
                    stats["r"]
                    / trade_count
                )

                if stats["long_trades"] > 0:
                    stats["long_win_rate"] = round(
                        (stats["long_wins"] / stats["long_trades"]) * 100,
                        2,
                    )
                else:
                    stats["long_win_rate"] = 0.0

                if stats["short_trades"] > 0:
                    stats["short_win_rate"] = round(
                        (stats["short_wins"] / stats["short_trades"]) * 100,
                        2,
                    )
                else:
                    stats["short_win_rate"] = 0.0

                gross_profit = sum(
                    trade["pnl"]
                    for trade in trade_summaries
                    if trade.get("strategy") == strategy
                    and self._float(trade.get("pnl", 0)) > 0
                )
                gross_loss = abs(
                    sum(
                        trade["pnl"]
                        for trade in trade_summaries
                        if trade.get("strategy") == strategy
                        and self._float(trade.get("pnl", 0)) < 0
                    )
                )
                stats["profit_factor"] = (
                    round(gross_profit / gross_loss, 4)
                    if gross_loss > 0
                    else float("inf") if gross_profit > 0 else 0.0
                )

            else:

                stats["win_rate"] = 0.0
                stats["average_pnl"] = 0.0
                stats["average_r"] = 0.0
                stats["profit_factor"] = 0.0
                stats["long_win_rate"] = 0.0
                stats["short_win_rate"] = 0.0

        # -----------------------------------------------------
        # Final report
        # -----------------------------------------------------

        return {

            # =================================================
            # Identity
            # =================================================

            "symbol": symbol,

            "mode": mode,

            # =================================================
            # Balance
            # =================================================

            "starting_balance": round(
                starting_balance,
                8,
            ),

            "ending_balance": round(
                ending_balance,
                8,
            ),

            "net_pnl": round(
                net_pnl,
                8,
            ),

            "return_percent": round(
                return_percent,
                4,
            ),

            # =================================================
            # Trade counts
            # =================================================

            "total_decisions": len(
                decisions
            ),

            "total_trades": total_trades,

            "long_trades": long_trades,

            "short_trades": short_trades,

            "wins": wins,

            "losses": losses,

            "breakeven": breakeven,

            "long_wins": long_wins,

            "long_losses": long_losses,

            "short_wins": short_wins,

            "short_losses": short_losses,

            "skipped": skipped,

            # =================================================
            # Win rates
            # =================================================

            "win_rate": round(
                win_rate,
                2,
            ),

            "long_win_rate": round(
                long_win_rate,
                2,
            ),

            "short_win_rate": round(
                short_win_rate,
                2,
            ),

            # =================================================
            # PnL
            # =================================================

            "long_pnl": round(
                long_pnl,
                8,
            ),

            "short_pnl": round(
                short_pnl,
                8,
            ),

            "gross_pnl": round(
                total_gross_pnl,
                8,
            ),

            "total_fees": round(
                total_fees,
                8,
            ),

            "total_notional": round(
                sum(
                    (self._float(t.get("entry", 0)) + self._float(t.get("exit", 0)))
                    * self._float(t.get("quantity", 0))
                    for t in trades
                ),
                8,
            ),

            "turnover": round(
                (
                    sum(
                        (self._float(t.get("entry", 0)) + self._float(t.get("exit", 0)))
                        * self._float(t.get("quantity", 0))
                        for t in trades
                    )
                    / starting_balance
                    if starting_balance > 0
                    else 0.0
                ),
                4,
            ),

            "fee_per_trade": round(
                total_fees / total_trades if total_trades else 0.0,
                8,
            ),

            "fee_share_of_move": round(
                (
                    total_fees
                    / abs(total_gross_pnl)
                    * 100
                    if total_gross_pnl
                    else 0.0
                ),
                2,
            ),

            "slippage_est": None,

            "total_pnl": round(
                net_pnl,
                8,
            ),

            "average_pnl": round(
                average_pnl,
                8,
            ),

            # =================================================
            # R statistics
            # =================================================

            "total_r": round(
                total_r,
                4,
            ),

            "average_r": round(
                average_r,
                4,
            ),

            # =================================================
            # Performance
            # =================================================

            "profit_factor": (
                profit_factor
                if profit_factor
                == float("inf")
                else round(
                    profit_factor,
                    4,
                )
            ),

            "expectancy": round(
                expectancy,
                8,
            ),

            "max_drawdown": round(
                max_drawdown,
                8,
            ),

            # =================================================
            # Time
            # =================================================

            "average_duration_seconds": round(
                average_duration,
                2,
            ),

            "average_duration_minutes": round(
                average_duration / 60.0,
                2,
            ),

            # =================================================
            # Best / Worst overall
            # =================================================

            "best_trade": best_trade,

            "worst_trade": worst_trade,

            # =================================================
            # Best / Worst LONG
            # =================================================

            "best_long_trade": best_long_trade,

            "worst_long_trade": worst_long_trade,

            # =================================================
            # Best / Worst SHORT
            # =================================================

            "best_short_trade": best_short_trade,

            "worst_short_trade": worst_short_trade,

            # =================================================
            # Strategy statistics
            # =================================================

            "strategy_stats": strategy_stats,

            # =================================================
            # Complete individual trade ledger
            # =================================================

            "trade_summaries": trade_summaries,

            # =================================================
            # Open position
            # =================================================

            "open_position": result.get(
                "open_position"
            ),

            # =================================================
            # Fee information
            # =================================================

            "fee_rate": result.get(
                "fee_rate"
            ),

            # =================================================
            # Lot information
            # =================================================

            "lot_size": result.get(
                "lot_size"
            ),

        }