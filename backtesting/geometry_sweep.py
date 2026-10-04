"""Geometry sweep — which stop/target shape clears the fee wall?

The reversion family (RSI Reversion, VWAP Band Scalp) hardcodes
TP_R = 1.0, which at a 0.25-0.35% stop needs a ~67-74% win rate just
to break even on taker fees. Before changing any threshold, measure
what the price paths ACTUALLY did.

This replays every realized trade forward from its entry against the
real 1m archive and re-derives the outcome at each (stop fraction,
target R) point in a grid. So "would a 2R target have converted more
of these into winners?" is answered from real prices, not asserted.

NO LOOK-AHEAD. The replay only reads candles at or after the trade's
own entry bar, walking forward until the alternative level is touched
or the horizon expires. Nothing after the outcome can influence it.

THE SELECTION CAVEAT, stated plainly
------------------------------------
This replays the trades the CURRENT geometry produced. It answers
"given these entries, which target shape monetises them best?" — it
does NOT answer "which shape would have produced different entries?".
A wider stop also changes which setups fire, so the optimum found
here is an upper bound on what a full re-run would show. That is why
this module changes no thresholds: it ranks shapes, and a round
confirms.

WHY A PERCENTAGE STOP, NOT A MULTIPLE OF ATR
--------------------------------------------
The parameterisation is deliberate. The fee toll is
`round_trip_fee / stop_fraction_of_price` — sizing and quantity cancel
out, so the break-even question is entirely a function of stop size as
a FRACTION OF PRICE and of the reward:risk ratio. Sweeping ATR
multiples would answer a different question and would move as
volatility moves, making results incomparable across legs.
"""

from __future__ import annotations

from bisect import bisect_left

from config.instruments import fee_rate

# (stop as a fraction of entry price, target in R)
# Stops bracket the fee-wall floor (0.25%) up to where the toll stops
# dominating; targets span the family's current 1R through the wider
# shapes that pay a fixed cost per trade.
DEFAULT_GRID = tuple(
    (stop, tp_r)
    for stop in (0.0025, 0.0035, 0.005, 0.0075, 0.010)
    for tp_r in (1.0, 1.5, 2.0, 3.0)
)

# How far forward to replay before calling a trade unresolved. 720
# bars = 12h at 1m, comfortably longer than the 180-380 minute average
# duration the current exports show, so a wider target has room to
# resolve rather than being cut off and scored as a loss.
DEFAULT_HORIZON_BARS = 720


class _Series:
    """Timestamp-indexed candle view with a fast forward walk."""

    def __init__(self, candles):
        self.times = [int(c["time"]) for c in candles]
        self.candles = candles

    def start_index(self, when):
        """First candle at or after `when`."""
        return bisect_left(self.times, int(when))


def replay_outcome(
    series,
    start,
    side,
    entry,
    stop_fraction,
    tp_r,
    fee_schedule,
    horizon=DEFAULT_HORIZON_BARS,
):
    """Walk forward from `start` and resolve one alternative geometry.

    Returns a dict with the outcome and the realised R multiple, or
    None when the archive runs out before anything resolves.

    Intrabar ambiguity (a single candle touching both levels) resolves
    STOP first, matching the engine's own conservative rule in
    BacktestEngine._check_exit so the sweep never flatters itself.
    """
    stop_distance = float(entry) * float(stop_fraction)
    if stop_distance <= 0:
        return None

    if str(side).upper() == "BUY":
        stop = float(entry) - stop_distance
        target = float(entry) + stop_distance * float(tp_r)
    else:
        stop = float(entry) + stop_distance
        target = float(entry) - stop_distance * float(tp_r)

    rt = fee_schedule(float(entry))
    fee_per_R = rt / stop_distance

    last_price = float(entry)
    limit = min(horizon, len(series.candles) - start)
    for offset in range(limit):
        candle = series.candles[start + offset]
        high = float(candle["high"])
        low = float(candle["low"])
        if str(side).upper() == "BUY":
            stop_hit = low <= stop
            target_hit = high >= target
        else:
            stop_hit = high >= stop
            target_hit = low <= target
        if stop_hit:
            return {
                "outcome": "SL",
                "r": -1.0,
                "bars": offset,
                "net_r": -1.0 - fee_per_R,
            }
        if target_hit:
            return {
                "outcome": "TP",
                "r": float(tp_r),
                "bars": offset,
                "net_r": float(tp_r) - fee_per_R,
            }
        last_price = float(candle["close"])

    # Unresolved inside the horizon: mark to market, do NOT call it a
    # loss. Counting an unresolved trade as -1R would bias the grid
    # toward wide targets, which is the opposite of the question.
    if str(side).upper() == "BUY":
        unrealised = (last_price - float(entry)) / stop_distance
    else:
        unrealised = (float(entry) - last_price) / stop_distance
    return {
        "outcome": "OPEN",
        "r": unrealised,
        "bars": limit,
        "net_r": unrealised - fee_per_R,
    }


def fee_schedule_factory(symbol, policy="taker"):
    """Round-trip fee as a function of entry price, for one policy.

    policy: "taker" (taker/taker), "maker_entry" (maker in, taker
    out), "maker" (maker/maker). Uses config/instruments so there is
    one source of fee truth.
    """
    taker = fee_rate(symbol, "taker")
    maker = fee_rate(symbol, "maker")

    if policy == "taker":
        rates = (taker, taker)
    elif policy == "maker_entry":
        rates = (maker, taker)
    elif policy == "maker":
        rates = (maker, maker)
    else:
        raise ValueError(f"unknown fee policy: {policy}")

    total = rates[0] + rates[1]

    def schedule(entry_price):
        return float(entry_price) * total

    return schedule


def breakeven_win_rate(stop_fraction, fee_round_trip, tp_r):
    """Win rate at which a geometry exactly covers its own costs.

    avgR = WR*tp_r - (1-WR)*1  minus a fee toll of
    fee_round_trip/stop_fraction expressed in R.
    """
    toll = float(fee_round_trip) / float(stop_fraction)
    return (1.0 + toll) / (1.0 + float(tp_r)), toll


def sweep(trades, series_by_symbol, grid=DEFAULT_GRID,
          policy="taker", horizon=DEFAULT_HORIZON_BARS,
          min_resolved_fraction=0.80):
    """Replay every trade at each geometry point and rank the results.

    `trades` are raw trade_summaries rows; `series_by_symbol` maps a
    symbol to a _Series built over its 1m archive.
    """
    usable = []
    for trade in trades:
        symbol = trade.get("symbol")
        series = series_by_symbol.get(symbol)
        entry = trade.get("entry")
        if series is None or entry is None:
            continue
        start = series.start_index(trade.get("opened_at"))
        if start >= len(series.candles):
            continue
        usable.append((trade, series, start, float(entry)))
    if not usable:
        # Same shape as a populated sweep, so callers never have to
        # branch on an empty result (a "best" key that only exists on
        # the happy path is a KeyError waiting to happen).
        return {
            "trades": 0,
            "policy": policy,
            "horizon": horizon,
            "min_resolved_fraction": min_resolved_fraction,
            "points": [],
            "comparable_points": [],
            "best": None,
        }

    sample_symbol = usable[0][0].get("symbol")
    schedule = fee_schedule_factory(sample_symbol, policy)

    points = []
    for stop_fraction, tp_r in grid:
        wins = losses = open_outcomes = 0
        gross_r = net_r = 0.0
        for trade, series, start, entry in usable:
            outcome = replay_outcome(
                series,
                start,
                trade.get("side"),
                entry,
                stop_fraction,
                tp_r,
                schedule,
                horizon=horizon,
            )
            if outcome is None:
                continue
            gross_r += outcome["r"]
            net_r += outcome["net_r"]
            if outcome["outcome"] == "TP":
                wins += 1
            elif outcome["outcome"] == "SL":
                losses += 1
            else:
                open_outcomes += 1
        resolved = wins + losses
        total = resolved + open_outcomes
        wr = (wins / resolved) if resolved else 0.0
        fee_rt = schedule(1.0)  # per unit price -> the round-trip rate
        be_wr, toll = breakeven_win_rate(stop_fraction, fee_rt, tp_r)
        resolved_fraction = (resolved / total) if total else 0.0
        points.append({
            "stop_fraction": stop_fraction,
            "tp_r": tp_r,
            "trades": total,
            "resolved": resolved,
            "wins": wins,
            "losses": losses,
            "unresolved": open_outcomes,
            "resolved_fraction": resolved_fraction,
            "win_rate": wr,
            "avg_r": gross_r / max(1, total),
            "net_avg_r": net_r / max(1, total),
            # Resolved-only expectancy: the number that is actually
            # earned by trades that finished. net_avg_r blends in
            # mark-to-market on trades still running, which flatters
            # any geometry whose target is far enough away that most
            # trades never arrive.
            "resolved_net_avg_r": net_r / max(1, resolved),
            "comparable": resolved_fraction >= min_resolved_fraction,
            "fee_toll_r": toll,
            "breakeven_win_rate": be_wr,
            "edge_vs_breakeven": wr - be_wr,
        })

    # Rank ONLY comparable points. A geometry where 60% of trades never
    # resolve inside the horizon will otherwise top the table purely
    # because its unresolved book is marked at a favourable price -
    # which is how a sweep talks itself into a fake optimum. Measured
    # 2026-10-02: 2.00% stop / 3R scored +0.47R on SOL scalp with 64
    # of 106 trades still open, an artifact, not an edge.
    comparable = [p for p in points if p["comparable"]]
    comparable.sort(key=lambda p: -p["resolved_net_avg_r"])
    points.sort(key=lambda p: -p["net_avg_r"])
    return {
        "trades": len(usable),
        "policy": policy,
        "horizon": horizon,
        "min_resolved_fraction": min_resolved_fraction,
        "points": points,
        "comparable_points": comparable,
        "best": comparable[0] if comparable else None,
    }