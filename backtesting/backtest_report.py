"""
AEGIS Backtest Report
"""


class BacktestReport:

    def generate(
        self,
        result,
    ):

        trades = result.get(
            "completed_trades",
            [],
        )

        decisions = result.get(
            "decisions",
            [],
        )

        symbol = result.get(
            "symbol",
        )

        mode = result.get(
            "mode",
        )

        total_trades = len(trades)

        wins = 0
        losses = 0

        total_pnl = 0.0
        total_r = 0.0

        best_trade = None
        worst_trade = None

        durations = []

        strategy_stats = {}

        # -----------------------------------------------------
        # Trade Statistics
        # -----------------------------------------------------

        for trade in trades:

            pnl = float(
                trade.get(
                    "pnl",
                    0,
                )
            )

            r_multiple = float(
                trade.get(
                    "r_multiple",
                    0,
                )
            )

            total_pnl += pnl

            total_r += r_multiple

            if pnl > 0:

                wins += 1

            elif pnl < 0:

                losses += 1

            duration = trade.get(
                "duration_seconds",
                0,
            )

            durations.append(
                duration
            )

            if (
                best_trade is None
                or pnl > best_trade["pnl"]
            ):

                best_trade = trade

            if (
                worst_trade is None
                or pnl < worst_trade["pnl"]
            ):

                worst_trade = trade

            strategy = trade.get(
                "strategy",
                "UNKNOWN",
            )

            if strategy not in strategy_stats:

                strategy_stats[strategy] = {
                    "trades": 0,
                    "wins": 0,
                    "losses": 0,
                    "pnl": 0.0,
                    "r": 0.0,
                }

            stats = strategy_stats[
                strategy
            ]

            stats["trades"] += 1

            if pnl > 0:

                stats["wins"] += 1

            elif pnl < 0:

                stats["losses"] += 1

            stats["pnl"] += pnl

            stats["r"] += r_multiple

        # -----------------------------------------------------
        # Skipped Decisions
        # -----------------------------------------------------

        executed_decisions = sum(
            1
            for decision in decisions
            if decision.get("decision", {}).get(
                "side"
            ) in (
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
        # Win Rate
        # -----------------------------------------------------

        if total_trades > 0:

            win_rate = (
                wins
                / total_trades
            ) * 100

        else:

            win_rate = 0.0

        # -----------------------------------------------------
        # Average PnL
        # -----------------------------------------------------

        if total_trades > 0:

            average_pnl = (
                total_pnl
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
            if trade.get("pnl", 0) > 0
        )

        gross_loss = abs(
            sum(
                trade["pnl"]
                for trade in trades
                if trade.get("pnl", 0) < 0
            )
        )

        if gross_loss > 0:

            profit_factor = (
                gross_profit
                / gross_loss
            )

        elif gross_profit > 0:

            profit_factor = float("inf")

        else:

            profit_factor = 0.0

        # -----------------------------------------------------
        # Expectancy
        # -----------------------------------------------------

        expectancy = average_pnl

        # -----------------------------------------------------
        # Average Holding Time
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

        equity = 0.0
        peak = 0.0
        max_drawdown = 0.0

        for trade in trades:

            equity += float(
                trade.get(
                    "pnl",
                    0,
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
        # Strategy Win Rates
        # -----------------------------------------------------

        for stats in strategy_stats.values():

            if stats["trades"] > 0:

                stats["win_rate"] = (
                    stats["wins"]
                    / stats["trades"]
                ) * 100

                stats["average_r"] = (
                    stats["r"]
                    / stats["trades"]
                )

            else:

                stats["win_rate"] = 0.0
                stats["average_r"] = 0.0

        # -----------------------------------------------------
        # Final Report
        # -----------------------------------------------------

        return {

            "symbol": symbol,

            "mode": mode,

            "total_decisions": len(
                decisions
            ),

            "total_trades": total_trades,

            "wins": wins,

            "losses": losses,

            "skipped": skipped,

            "win_rate": round(
                win_rate,
                2,
            ),

            "total_pnl": round(
                total_pnl,
                8,
            ),

            "average_pnl": round(
                average_pnl,
                8,
            ),

            "total_r": round(
                total_r,
                4,
            ),

            "average_r": round(
                average_r,
                4,
            ),

            "profit_factor": (
                profit_factor
                if profit_factor == float("inf")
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

            "average_duration_seconds": round(
                average_duration,
                2,
            ),

            "best_trade": best_trade,

            "worst_trade": worst_trade,

            "strategy_stats": strategy_stats,

            "open_position": result.get(
                "open_position"
            ),

        }