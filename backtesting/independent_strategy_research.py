"""Independent walk-forward measurements for every strategy candidate."""

from copy import deepcopy


class IndependentStrategyResearch:
    """Measure strategy candidates without changing the live decision path."""

    def __init__(self, fee_rate=0.00059, timeout_candles=60):
        self.fee_rate = float(fee_rate)
        self.timeout_candles = int(timeout_candles)

    def evaluate(self, decisions, candles, symbol, mode):
        observations = []
        ordered = sorted(candles, key=lambda candle: candle["time"])
        index_by_time = {
            candle["time"]: index for index, candle in enumerate(ordered)
        }

        for snapshot in decisions:
            decision = snapshot.get("decision", {})
            signal_time = snapshot.get("time")
            signal_index = index_by_time.get(signal_time)
            if signal_index is None:
                continue
            entry = decision.get("entry")
            base_stop = decision.get("stop_loss")
            if entry is None or base_stop is None:
                continue

            for strategy in decision.get("strategies", []):
                if not strategy.get("valid"):
                    continue
                side = strategy.get("side")
                if side not in ("BUY", "SELL"):
                    continue
                candidate = self._candidate(
                    strategy, decision, entry, base_stop, symbol, mode, signal_time
                )
                observation = self._walk_forward(
                    candidate, ordered, signal_index + 1
                )
                observations.append(observation)
        return {
            "symbol": symbol,
            "mode": mode,
            "observations": observations,
            "strategies": self._aggregate(observations),
        }

    def _candidate(self, strategy, decision, entry, base_stop, symbol, mode, time):
        entry = float(entry)
        risk = abs(entry - float(base_stop))
        side = strategy["side"]
        stop = entry - risk if side == "BUY" else entry + risk
        target = entry + risk * 2 if side == "BUY" else entry - risk * 2
        return {
            "strategy": strategy["strategy"],
            "symbol": symbol,
            "mode": mode,
            "side": side,
            "signal_time": time,
            "entry": entry,
            "stop_loss": stop,
            "take_profit": target,
            "rr": 2.0,
            "confidence": strategy.get("confidence", 0),
            "reason": strategy.get("reason", ""),
            "metadata": deepcopy(strategy),
        }

    def _walk_forward(self, candidate, candles, start):
        entry = candidate["entry"]
        risk = abs(entry - candidate["stop_loss"])
        mfe = 0.0
        mae = 0.0
        end = min(len(candles), start + self.timeout_candles)
        exit_price = None
        exit_reason = "TIMEOUT"
        exit_index = end - 1

        for index in range(start, end):
            candle = candles[index]
            favorable = (
                candle["high"] - entry
                if candidate["side"] == "BUY"
                else entry - candle["low"]
            )
            adverse = (
                entry - candle["low"]
                if candidate["side"] == "BUY"
                else candle["high"] - entry
            )
            mfe = max(mfe, favorable)
            mae = max(mae, adverse)
            sl_hit = (
                candle["low"] <= candidate["stop_loss"]
                if candidate["side"] == "BUY"
                else candle["high"] >= candidate["stop_loss"]
            )
            tp_hit = (
                candle["high"] >= candidate["take_profit"]
                if candidate["side"] == "BUY"
                else candle["low"] <= candidate["take_profit"]
            )
            if sl_hit:
                exit_price, exit_reason, exit_index = candidate["stop_loss"], "LOSS", index
                break
            if tp_hit:
                exit_price, exit_reason, exit_index = candidate["take_profit"], "WIN", index
                break

        if exit_price is None:
            exit_price = candles[exit_index]["close"] if end > start else entry
        direction = 1 if candidate["side"] == "BUY" else -1
        gross = (exit_price - entry) * direction
        fees = (entry + exit_price) * self.fee_rate
        pnl = gross - fees
        return {
            **candidate,
            "outcome": exit_reason,
            "exit": exit_price,
            "exit_time": candles[exit_index]["time"] if end > start else candidate["signal_time"],
            "duration": max(0, exit_index - start + 1),
            "gross_pnl": gross,
            "fees": fees,
            "pnl": pnl,
            "risk_amount": risk,
            "r_multiple": gross / risk if risk else 0.0,
            "mfe": mfe,
            "mae": mae,
        }

    def _aggregate(self, observations):
        groups = {}
        for observation in observations:
            key = observation["strategy"]
            stats = groups.setdefault(key, {"trades": 0, "wins": 0, "losses": 0, "timeouts": 0, "pnl": 0.0, "total_r": 0.0})
            stats["trades"] += 1
            stats["wins"] += observation["outcome"] == "WIN"
            stats["losses"] += observation["outcome"] == "LOSS"
            stats["timeouts"] += observation["outcome"] == "TIMEOUT"
            stats["pnl"] += observation["pnl"]
            stats["total_r"] += observation["r_multiple"]
        for stats in groups.values():
            trades = stats["trades"]
            stats["win_rate"] = stats["wins"] / trades * 100 if trades else 0.0
            stats["expectancy"] = stats["pnl"] / trades if trades else 0.0
            stats["average_r"] = stats["total_r"] / trades if trades else 0.0
        return groups
