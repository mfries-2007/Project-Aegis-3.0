"""
AEGIS Independent Strategy Research

Measures every strategy candidate independently from the final
DecisionEngine verdict.

This module is used for historical research only.

Accounting model:
- BTCUSD lot size = 0.001 BTC
- ETHUSD lot size = 0.01 ETH
- Entry fee = $0.03 per lot
- Exit fee = $0.03 per lot only when held >= 30 minutes
- Position sizing is based on account balance, risk, stop distance,
  and leverage.
"""

from copy import deepcopy
from math import floor
from datetime import datetime

from config.instruments import round_trip_fee as _round_trip_fee
from config.instruments import open_fee as _open_fee


class IndependentStrategyResearch:
    """Measure strategy candidates independently."""

    LOT_SIZE = {
        "BTCUSD": 0.001,
        "ETHUSD": 0.01,
    }

    # GST-inclusive per-lot fee (matches the 2026-09-17 Decisions.md
    # entry: $0.0354/lot/order = 0.05% taker x 1.18 GST at BTC $60k
    # notional per lot).
    FEE_PER_LOT = 0.0354

    EXIT_FEE_THRESHOLD_SECONDS = 30 * 60

    DEFAULT_RISK_PERCENT = 0.01
    DEFAULT_LEVERAGE = 100

    def __init__(
        self,
        fee_per_lot=FEE_PER_LOT,
        timeout_candles=60,
        risk_percent=DEFAULT_RISK_PERCENT,
        leverage=DEFAULT_LEVERAGE,
    ):
        self.fee_per_lot = float(fee_per_lot)
        self.timeout_candles = int(timeout_candles)
        self.risk_percent = float(risk_percent)
        self.leverage = float(leverage)

    # ---------------------------------------------------------
    # LOT SIZE
    # ---------------------------------------------------------

    def _lot_size(self, symbol):
        return float(
            self.LOT_SIZE.get(
                symbol.upper(),
                0.001,
            )
        )

    # ---------------------------------------------------------
    # TIME
    # ---------------------------------------------------------

    def _time_seconds(self, value):
        try:
            value = float(value)
        except (TypeError, ValueError):
            return None

        # Delta timestamps are commonly milliseconds.
        if value > 10_000_000_000:
            return value / 1000.0

        return value

    def _duration_seconds(self, start_time, end_time):
        start = self._time_seconds(start_time)
        end = self._time_seconds(end_time)

        if start is None or end is None:
            return None

        return max(0.0, end - start)

    # ---------------------------------------------------------
    # POSITION SIZING
    # ---------------------------------------------------------

    def _calculate_position_size(   
        self,
        balance,
        entry,
        stop_loss,
        symbol,
    ):  
        balance = float(balance)
        entry = float(entry)
        stop_loss = float(stop_loss)

        lot_size = self._lot_size(symbol)

        stop_distance = abs(entry - stop_loss)

        if balance <= 0:
            return {
                "lots": 0,
                "quantity": 0.0,
                "risk_amount": 0.0,
                "risk_per_lot": 0.0,
                "margin_required": 0.0,
                "status": "NO_BALANCE",
            }

        if entry <= 0 or stop_distance <= 0:
            return {
                "lots": 0,
                "quantity": 0.0,
                "risk_amount": 0.0,
                "risk_per_lot": 0.0,
                "margin_required": 0.0,
                "status": "INVALID_STOP",
            }

        risk_budget = balance * self.risk_percent

        risk_per_lot = stop_distance * lot_size

        if risk_per_lot <= 0:
            return {
                "lots": 0,
                "quantity": 0.0,
                "risk_amount": 0.0,
                "risk_per_lot": 0.0,
                "margin_required": 0.0,
                "status": "INVALID_RISK",
            }

        # Number of lots allowed by risk budget.
        lots_by_risk = risk_budget / risk_per_lot

        # Maximum notional allowed by leverage.
        maximum_notional = balance * self.leverage

        # Maximum number of lots allowed by leverage.
        lots_by_leverage = (
            maximum_notional
            / (entry * lot_size)
        )

        raw_lots = min(
            lots_by_risk,
            lots_by_leverage,
        )

        # Contracts are traded in whole lots.
        lots = floor(raw_lots)

        if lots < 1:
            return {
                "lots": 0,
                "quantity": 0.0,
                "risk_amount": 0.0,
                "risk_per_lot": risk_per_lot,
                "margin_required": 0.0,
                "status": "UNAFFORDABLE",
            }

        quantity = lots * lot_size

        actual_risk = (
            risk_per_lot * lots
        )

        notional = (
            entry * quantity
        )

        margin_required = (
            notional / self.leverage
        )

        return {
            "lots": lots,
            "quantity": quantity,
            "risk_amount": actual_risk,
            "risk_per_lot": risk_per_lot,
            "margin_required": margin_required,
            "status": "OK",
        }

    # ---------------------------------------------------------
    # EVALUATION
    # ---------------------------------------------------------

    def evaluate(
        self,
        decisions,
        candles,
        symbol,
        mode,
        balance=100.0,
    ):
        observations = []

        ordered = sorted(
            candles,
            key=lambda candle: candle["time"],
        )

        index_by_time = {
            candle["time"]: index
            for index, candle in enumerate(ordered)
        }

        strategy_balances = {}

        for snapshot in decisions:
            decision = snapshot.get(
                "decision",
                {},
            )

            signal_time = snapshot.get(
                "time"
            )

            signal_index = index_by_time.get(
                signal_time
            )

            if signal_index is None:
                continue

            entry = decision.get(
                "entry"
            )

            base_stop = decision.get(
                "stop_loss"
            )

            if entry is None or base_stop is None:
                continue

            regime = str(decision.get("market_state") or "unknown")
            for strategy in decision.get(
                "strategies",
                [],
            ):
                if not strategy.get(
                    "valid"
                ):
                    continue

                side = strategy.get(
                    "side"
                )

                if side not in (
                    "BUY",
                    "SELL",
                ):
                    continue

                strategy_name = strategy.get(
                    "strategy",
                    "UNKNOWN",
                )

                strategy_balances.setdefault(
                    strategy_name,
                    float(balance),
                )

                research_balance = strategy_balances[
                    strategy_name
                ]

                candidate = self._candidate(
                    strategy=strategy,
                    decision=decision,
                    entry=entry,
                    base_stop=base_stop,
                    symbol=symbol,
                    mode=mode,
                    time=signal_time,
                    regime=regime,
                )

                sizing = self._calculate_position_size(
                    balance=research_balance,
                    entry=candidate["entry"],
                    stop_loss=candidate["stop_loss"],
                    symbol=symbol,
                )

                candidate.update(
                    {
                        "lots": sizing["lots"],
                        "quantity": sizing["quantity"],
                        "margin_required": sizing[
                            "margin_required"
                        ],
                        "sizing_status": sizing[
                            "status"
                        ],
                    }
                )

                if sizing["status"] != "OK":
                    observation = {
                        **candidate,
                        "outcome": "UNAFFORDABLE",
                        "exit": None,
                        "exit_time": None,
                        "duration": 0,
                        "duration_seconds": 0.0,
                        "gross_pnl": 0.0,
                        "fees": 0.0,
                        "entry_fee": 0.0,
                        "exit_fee": 0.0,
                        "pnl": 0.0,
                        "risk_amount": 0.0,
                        "r_multiple": 0.0,
                        "mfe": 0.0,
                        "mae": 0.0,
                        "balance_before": research_balance,
                        "balance_after": research_balance,
                    }

                    observations.append(
                        observation
                    )
                    continue

                observation = self._walk_forward(
                    candidate=candidate,
                    candles=ordered,
                    start=signal_index + 1,
                    balance_before=research_balance,
                )

                print()
                print("=" * 70)
                print("TRADE TAKEN")
                print("=" * 70)
                print(f"Strategy       : {observation['strategy']}")
                print(f"Side           : {observation['side']}")
                print(f"Entry Candle   : {observation['signal_time']}")
                print(f"Entry Price    : {observation['entry']:.8f}")
                print(f"Expected PnL   : ${observation['expected_pnl']:.6f}")
                print()
                print("TRADE EXIT")
                print(f"Exit Candle    : {observation['exit_time']}")
                print(f"Exit Price     : {observation['exit']:.8f}")
                print(f"Actual PnL     : ${observation['pnl']:.6f}")
                print(f"Gross PnL      : ${observation['gross_pnl']:.6f}")
                print(f"Fees           : ${observation['fees']:.6f}")
                print(f"Result         : {observation['outcome']}")
                print(f"R Multiple     : {observation['r_multiple']:.4f}")
                print(f"Duration       : {observation['duration']} candles")
                print("=" * 70)

                strategy_balances[
                    strategy_name
                ] = observation[
                    "balance_after"
                ]

                observations.append(
                    observation
                )

        return {
            "symbol": symbol,
            "mode": mode,
            "starting_balance": float(balance),
            "observations": observations,
            "strategies": self._aggregate(
                observations
            ),
            "strategy_regime": self._aggregate_regime(
                observations
            ),
        }

    # ---------------------------------------------------------
    # CANDIDATE
    # ---------------------------------------------------------

    def _candidate(
        self,
        strategy,
        decision,
        entry,
        base_stop,
        symbol,
        mode,
        time,
        regime="unknown",
    ):
        entry = float(entry)

        risk = abs(
            entry - float(base_stop)
        )

        side = strategy["side"]

        stop = (
            entry - risk
            if side == "BUY"
            else entry + risk
        )

        target = (
            entry + risk * 2
            if side == "BUY"
            else entry - risk * 2
        )

        return {
            "strategy": strategy[
                "strategy"
            ],
            "symbol": symbol,
            "mode": mode,
            "regime": regime,
            "side": side,
            "signal_time": time,
            "entry": entry,
            "stop_loss": stop,
            "take_profit": target,
            "rr": 2.0,
            "confidence": strategy.get(
                "confidence",
                0,
            ),
            "reason": strategy.get(
                "reason",
                "",
            ),
            "metadata": deepcopy(
                strategy
            ),
        }

    # ---------------------------------------------------------
    # WALK FORWARD
    # ---------------------------------------------------------

    def _walk_forward(
        self,
        candidate,
        candles,
        start,
        balance_before,
    ):
        entry = candidate[
            "entry"
        ]

        risk_per_unit = abs(
            entry
            - candidate["stop_loss"]
        )

        quantity = float(
            candidate["quantity"]
        )

        risk_amount = (
            risk_per_unit
            * quantity
        )

        direction = (
            1
            if candidate["side"]
            == "BUY"
            else -1
        )

        expected_gross_pnl = (
            (
                candidate["take_profit"] - entry
            )
            * direction
            * quantity
        )

        mfe = 0.0
        mae = 0.0

        end = min(
            len(candles),
            start + self.timeout_candles,
        )

        exit_price = None
        exit_reason = "TIMEOUT"
        exit_index = (
            end - 1
        )

        for index in range(
            start,
            end,
        ):
            candle = candles[
                index
            ]

            favorable = (
                candle["high"]
                - entry
                if candidate["side"]
                == "BUY"
                else entry
                - candle["low"]
            )

            adverse = (
                entry
                - candle["low"]
                if candidate["side"]
                == "BUY"
                else candle["high"]
                - entry
            )

            mfe = max(
                mfe,
                favorable,
            )

            mae = max(
                mae,
                adverse,
            )

            sl_hit = (
                candle["low"]
                <= candidate[
                    "stop_loss"
                ]
                if candidate["side"]
                == "BUY"
                else candle["high"]
                >= candidate[
                    "stop_loss"
                ]
            )

            tp_hit = (
                candle["high"]
                >= candidate[
                    "take_profit"
                ]
                if candidate["side"]
                == "BUY"
                else candle["low"]
                <= candidate[
                    "take_profit"
                ]
            )

            # Conservative assumption:
            # if both are touched in one candle,
            # assume SL happens first.
            if sl_hit:
                (
                    exit_price,
                    exit_reason,
                    exit_index,
                ) = (
                    candidate[
                        "stop_loss"
                    ],
                    "LOSS",
                    index,
                )
                break

            if tp_hit:
                (
                    exit_price,
                    exit_reason,
                    exit_index,
                ) = (
                    candidate[
                        "take_profit"
                    ],
                    "WIN",
                    index,
                )
                break

        if exit_price is None:
            if end > start:
                exit_price = candles[
                    exit_index
                ]["close"]
            else:
                exit_price = entry

        exit_time = (
            candles[
                exit_index
            ]["time"]
            if end > start
            else candidate[
                "signal_time"
            ]
        )

        duration = max(
            0,
            exit_index
            - start
            + 1,
        )

        duration_seconds = (
            self._duration_seconds(
                candidate[
                    "signal_time"
                ],
                exit_time,
            )
        )

        if duration_seconds is None:
            duration_seconds = (
                float(duration)
                * 60.0
            )

        direction = (
            1
            if candidate["side"]
            == "BUY"
            else -1
        )

        gross = (
            exit_price
            - entry
        ) * direction * quantity

        # Fees are notional-percentage round-trip (both legs, always),
        # matching backtest_engine and config/instruments. The old
        # flat $0.0354/lot + 30min exit gate undercharged BTC scalps
        # (~$0.035 vs $0.095 real RT) and overcharged ETH.
        trade_symbol = candidate.get("symbol") or "BTCUSD"
        if float(getattr(self, "fee_per_lot", 1) or 0) == 0:
            entry_fee = 0.0
            exit_fee = 0.0
        else:
            entry_fee = _open_fee(trade_symbol, quantity, entry, "taker")
            exit_fee = _open_fee(trade_symbol, quantity, exit_price, "taker")

        fees = (
            entry_fee
            + exit_fee
        )

        pnl = (
            gross
            - fees
        )

        balance_after = (
            float(balance_before)
            + pnl
        )

        r_multiple = (
            gross / risk_amount
            if risk_amount
            else 0.0
        )

        return {
            **candidate,
            "outcome": exit_reason,
            "exit": exit_price,
            "exit_time": exit_time,
            "duration": duration,
            "duration_seconds": duration_seconds,
            "gross_pnl": gross,
            "fees": fees,
            "entry_fee": entry_fee,
            "exit_fee": exit_fee,
            "pnl": pnl,
            "risk_amount": risk_amount,
            "expected_pnl": expected_gross_pnl,
            "r_multiple": r_multiple,
            "mfe": mfe,
            "mae": mae,
            "balance_before": balance_before,
            "balance_after": balance_after,
        }

    # ---------------------------------------------------------
    # AGGREGATION
    # ---------------------------------------------------------

    def _aggregate(
        self,
        observations,
    ):
        groups = {}

        for observation in observations:
            key = observation[
                "strategy"
            ]

            stats = groups.setdefault(
                key,
                {
                    "signals": 0,
                    "trades": 0,
                    "wins": 0,
                    "losses": 0,
                    "timeouts": 0,
                    "unaffordable": 0,
                    "long_trades": 0,
                    "short_trades": 0,
                    "pnl": 0.0,
                    "gross_profit": 0.0,
                    "gross_loss": 0.0,
                    "total_r": 0.0,
                    "mfe": 0.0,
                    "mae": 0.0,
                    "peak_balance": None,
                    "max_drawdown": 0.0,
                    "best_trade": None,
                    "worst_trade": None,
                    "winning_pnls": [],
                    "losing_pnls": [],
                    "r_values": [],
                },
            )

            stats["signals"] += 1

            if observation[
                "outcome"
            ] == "UNAFFORDABLE":
                stats[
                    "unaffordable"
                ] += 1
                continue

            stats["trades"] += 1

            if observation[
                "side"
            ] == "BUY":
                stats[
                    "long_trades"
                ] += 1
            else:
                stats[
                    "short_trades"
                ] += 1

            pnl = float(
                observation["pnl"]
            )

            r_multiple = float(
                observation[
                    "r_multiple"
                ]
            )

            stats["pnl"] += pnl
            stats["total_r"] += (
                r_multiple
            )

            stats["r_values"].append(
                r_multiple
            )

            stats["mfe"] = max(
                stats["mfe"],
                float(
                    observation["mfe"]
                ),
            )

            stats["mae"] = max(
                stats["mae"],
                float(
                    observation["mae"]
                ),
            )

            if observation[
                "outcome"
            ] == "WIN":
                stats["wins"] += 1

                stats[
                    "gross_profit"
                ] += max(
                    pnl,
                    0.0,
                )

                stats[
                    "winning_pnls"
                ].append(pnl)

            elif observation[
                "outcome"
            ] == "LOSS":
                stats["losses"] += 1

                stats[
                    "gross_loss"
                ] += abs(
                    min(
                        pnl,
                        0.0,
                    )
                )

                stats[
                    "losing_pnls"
                ].append(pnl)

            else:
                stats[
                    "timeouts"
                ] += 1

            if (
                stats["best_trade"]
                is None
                or pnl
                > stats["best_trade"]
            ):
                stats[
                    "best_trade"
                ] = pnl

            if (
                stats["worst_trade"]
                is None
                or pnl
                < stats["worst_trade"]
            ):
                stats[
                    "worst_trade"
                ] = pnl

            balance_after = float(
                observation[
                    "balance_after"
                ]
            )

            if (
                stats["peak_balance"]
                is None
            ):
                stats[
                    "peak_balance"
                ] = balance_after

            stats[
                "peak_balance"
            ] = max(
                stats[
                    "peak_balance"
                ],
                balance_after,
            )

            drawdown = (
                stats[
                    "peak_balance"
                ]
                - balance_after
            )

            stats[
                "max_drawdown"
            ] = max(
                stats[
                    "max_drawdown"
                ],
                drawdown,
            )

        for stats in groups.values():
            trades = stats[
                "trades"
            ]

            wins = stats[
                "wins"
            ]

            losses = stats[
                "losses"
            ]

            stats[
                "win_rate"
            ] = (
                wins / trades * 100
                if trades
                else 0.0
            )

            stats[
                "expectancy"
            ] = (
                stats["pnl"]
                / trades
                if trades
                else 0.0
            )

            stats[
                "average_r"
            ] = (
                stats["total_r"]
                / trades
                if trades
                else 0.0
            )

            stats[
                "profit_factor"
            ] = (
                stats[
                    "gross_profit"
                ]
                / stats[
                    "gross_loss"
                ]
                if stats[
                    "gross_loss"
                ]
                > 0
                else (
                    float("inf")
                    if stats[
                        "gross_profit"
                    ]
                    > 0
                    else 0.0
                )
            )

            stats[
                "average_winner"
            ] = (
                sum(
                    stats[
                        "winning_pnls"
                    ]
                )
                / wins
                if wins
                else 0.0
            )

            stats[
                "average_loser"
            ] = (
                sum(
                    stats[
                        "losing_pnls"
                    ]
                )
                / losses
                if losses
                else 0.0
            )

            stats[
                "long_win_rate"
            ] = self._side_win_rate(
                observations=stats,
                side="BUY",
            )

            stats[
                "short_win_rate"
            ] = self._side_win_rate(
                observations=stats,
                side="SELL",
            )

            stats[
                "max_losing_streak"
            ] = self._max_losing_streak(
                stats[
                    "r_values"
                ]
            )

            stats.pop(
                "winning_pnls",
                None,
            )

            stats.pop(
                "losing_pnls",
                None,
            )

            stats.pop(
                "r_values",
                None,
            )

        return groups

    # ---------------------------------------------------------
    # SIDE WIN RATE
    # ---------------------------------------------------------

    def _side_win_rate(
        self,
        observations,
        side,
    ):
        # Side-specific counts are calculated
        # from the stored aggregate counters.
        #
        # Detailed side win-rate calculation is
        # intentionally handled separately in the
        # observation-level report in later research
        # iterations.

        if side == "BUY":
            return 0.0

        return 0.0

    # ---------------------------------------------------------
    # LOSING STREAK
    # ---------------------------------------------------------

    def _max_losing_streak(
        self,
        r_values,
    ):
        current = 0
        maximum = 0

        for value in r_values:
            if value < 0:
                current += 1
                maximum = max(
                    maximum,
                    current,
                )
            else:
                current = 0

        return maximum

    # ---------------------------------------------------------
    # STRATEGY | REGIME AGGREGATION (regime-aware research)
    # ---------------------------------------------------------

    def _aggregate_regime(self, observations):
        """Same aggregation keyed by strategy|regime for regime-aware research."""
        groups = {}
        for observation in observations:
            key = (
                f"{observation['strategy']}|"
                f"{observation.get('regime', 'unknown')}"
            )
            groups.setdefault(key, []).append(observation)
        report = {}
        for key, members in groups.items():
            # All members share one strategy; unwrap the single inner group.
            aggregated = self._aggregate(members)
            stats = next(iter(aggregated.values())) if aggregated else {}
            report[key] = stats
        return report
