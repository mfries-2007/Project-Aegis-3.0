"""Maker-entry economics — the Stage 2 cost model, computed analytically.

docs/MAKER_ENTRY_EXPERIMENT.md Stage 2 says the backtest should encode
a measured per-strategy fill probability and subtract the missed-
opportunity cost. That doc also notes the honest expectation is "two-
three months" of demo uptime before ~30 filled rests exist per strategy
(we currently have 1 maker event on record).

This module answers the SAME question without waiting for the fills: it
takes the realized per-trade records a backtest already produced and
sweeps the fill-probability parameter against them. The output is not a
claim that any fill rate is achievable - it is the RATE YOU WOULD NEED.
That number decides which strategies deserve the demo trial at all, and
it is available today instead of in three months.

THE MODEL (per signal, matching the doc's formula exactly)
---------------------------------------------------------
A signal fires and AEGIS rests post-only at the level. There are two
defensible policies when the rest does NOT fill, and they have very
different economics - conflating them is how a fee lever gets sold as
free money.

  MAKER_ONLY  ("miss it and you are out")
      with probability p_fill     -> maker fill, the trade happens
                                     entry fee maker, exit fee taker
      with probability 1 - p_fill -> the rest times out, NO TRADE.
                                     PnL 0, no fee.

          E(p) = p * (gross - maker_entry_fee - exit_fee)

      Missing a trade forfeits its profit, so a low fill rate is
      doubly expensive: you pay no fee but you also earn nothing.
      This is the pessimistic bound.

  TAKE_IF_CROSSED  (the policy the doc actually specifies)
      with probability p_fill     -> maker fill
      with probability 1 - p_fill -> price crossed the level without
                                     us: cancel the rest and take at
                                     the market, paying taker.

          E(p) = p * (gross - maker_entry_fee - exit)
               + (1 - p) * (gross - taker_entry_fee - exit)

          = gross - exit - [p*maker_entry + (1-p)*taker_entry]

      Under this policy the entry fee is a convex combination, so
      E(p) is monotonically BETTER as p_fill rises and can never be
      worse than always-taker. The fee question is settled; the ONLY
      open question is adverse selection - whether maker fills land
      preferentially when price is passing through, which is precisely
      what MAKER_ENTRY_EXPERIMENT.md Stage 1 measures on demo.

Both are deterministic: no RNG, no order-book simulation. We do not
have book data, and pretending otherwise would be the exact look-ahead
dishonesty this project forbids. Every number is a function of trades
that actually happened, re-costed under a stated assumption.

KNOWN LIMITATION (read before trusting a parity rate)
-----------------------------------------------------
These numbers credit the fee discount and NOTHING else. A maker fill
also enters at the LIMIT price rather than the chased market price,
which improves the R multiple and would LOWER every parity rate shown
here. The trade-off is adverse selection: better prices arrive exactly
when the level is being swept. Because we have no book data, we cannot
net those two against each other - so treat every parity rate as the
threshold to beat BEFORE price improvement, not after.

THE TWO NUMBERS THAT MATTER
---------------------------
parity_fill_rate  - p at which the maker path exactly matches
                   always-taker expectancy. Below it, resting loses.
profit_fill_rate  - p at which the maker path turns the cell net
                   positive. Only exists if the maker-case expectancy
                   is positive; otherwise no fill rate saves the cell.

Reading them together is the whole point: a strategy with a beautiful
parity rate and an unreachable profit rate is a strategy whose levels
never fill, and the doc's DROP rule (<25% fill rate) applies.
"""

from __future__ import annotations

from config.instruments import fee_rate

# The sweep grid. 0.0 is "never rest" (always take), 1.0 is "always
# filled" (the optimistic ceiling no real venue reaches). Reporting the
# grid rather than a single number keeps the assumption visible.
FILL_RATE_GRID = (0.0, 0.10, 0.25, 0.50, 0.75, 1.0)

# Which missed-rest policy the sweep assumes.
MAKER_ONLY = "maker_only"
TAKE_IF_CROSSED = "take_if_crossed"
DEFAULT_POLICY = TAKE_IF_CROSSED


def expected_pnl(econ, p_fill, policy=DEFAULT_POLICY):
    """Expected net PnL per signal under a stated missed-rest policy."""
    p = float(p_fill)
    if policy == MAKER_ONLY:
        return p * econ["maker_case_expectancy"]
    if policy == TAKE_IF_CROSSED:
        n = econ["trades"]
        if not n:
            return 0.0
        maker_entry = econ["maker_entry_fee"] / n
        taker_entry = econ["taker_entry_fee"] / n
        exit_fee = econ["exit_fee"] / n
        gross = econ["gross_pnl"] / n
        blended_entry = p * maker_entry + (1.0 - p) * taker_entry
        return gross - blended_entry - exit_fee
    raise ValueError(f"unknown policy: {policy}")


def _fee(symbol, price, quantity, order_type):
    """GST-inclusive fee for one leg, from the single source of truth."""
    return float(price) * float(quantity) * fee_rate(symbol, order_type)


def trade_economics(trade):
    """Re-cost one realized trade under maker and taker entry.

    Returns a dict with the gross PnL, both entry fees, the exit fee
    (unchanged - the lever is entry-side), and each case's net PnL.
    """
    symbol = trade.get("symbol")
    entry = float(trade.get("entry") or 0.0)
    exit_price = float(trade.get("exit") or 0.0)
    quantity = float(trade.get("quantity") or 0.0)
    gross = float(trade.get("gross_pnl") or 0.0)

    exit_fee = _fee(symbol, exit_price, quantity, "taker")
    maker_entry = _fee(symbol, entry, quantity, "maker")
    taker_entry = _fee(symbol, entry, quantity, "taker")

    return {
        "symbol": symbol,
        "strategy": trade.get("strategy"),
        "regime": trade.get("regime"),
        "gross_pnl": gross,
        "maker_entry_fee": maker_entry,
        "taker_entry_fee": taker_entry,
        "exit_fee": exit_fee,
        # The trade as it would have been, filled as maker.
        "maker_case_pnl": gross - maker_entry - exit_fee,
        # The trade as recorded today: taken as taker.
        "taker_case_pnl": gross - taker_entry - exit_fee,
        "r_multiple": float(trade.get("r_multiple") or 0.0),
        "exit_reason": trade.get("exit_reason"),
    }


def economics(trades):
    """Vectorised sums over a list of raw trade records."""
    rows = [trade_economics(t) for t in trades if t]
    n = len(rows)
    if not n:
        return {
            "trades": 0,
            "gross_pnl": 0.0,
            "taker_net": 0.0,
            "maker_case_net": 0.0,
            "taker_expectancy": 0.0,
            "maker_case_expectancy": 0.0,
            "maker_entry_fee": 0.0,
            "taker_entry_fee": 0.0,
            "exit_fee": 0.0,
        }
    gross = sum(r["gross_pnl"] for r in rows)
    taker_net = sum(r["taker_case_pnl"] for r in rows)
    maker_net = sum(r["maker_case_pnl"] for r in rows)
    return {
        "trades": n,
        "gross_pnl": gross,
        "taker_net": taker_net,
        "maker_case_net": maker_net,
        "taker_expectancy": taker_net / n,
        "maker_case_expectancy": maker_net / n,
        "maker_entry_fee": sum(r["maker_entry_fee"] for r in rows),
        "taker_entry_fee": sum(r["taker_entry_fee"] for r in rows),
        "exit_fee": sum(r["exit_fee"] for r in rows),
    }


def expectancy_at(econ, p_fill, policy=DEFAULT_POLICY):
    """Expected net PnL per signal at a given fill rate."""
    return expected_pnl(econ, p_fill, policy)


def parity_fill_rate(econ):
    """p at which the maker path exactly matches always-taker.

    p = taker_net / maker_case_net. Only meaningful when the maker case
    is genuinely better (maker_case_net > 0) and taker_net > 0;
    otherwise there is no interior solution and we return None so the
    caller says so rather than printing a meaningless ratio.
    """
    maker_net = econ["maker_case_net"]
    taker_net = econ["taker_net"]
    if maker_net <= 0 or taker_net <= 0:
        return None
    return taker_net / maker_net


def profit_fill_rate(econ):
    """p at which the maker path turns this cell net positive.

    Needs maker_case_expectancy > 0 - if a maker fill is not profitable
    on its own, NO fill rate rescues the cell, and the honest answer is
    None plus an explicit reason.
    """
    if econ["maker_case_expectancy"] <= 0:
        return None
    # E(p) = p * maker_case_expectancy crosses zero only at p = 0.
    # So there is no interior profit point: the cell is profitable for
    # every p > 0 iff the maker case is positive. Report the threshold
    # explicitly instead of a misleading ratio.
    return 0.0


def sweep(trades, grid=FILL_RATE_GRID, policy=DEFAULT_POLICY):
    """Full sweep + the two decision numbers for one group of trades."""
    econ = economics(trades)
    return {
        "economics": econ,
        "policy": policy,
        "parity_fill_rate": parity_fill_rate(econ),
        "profit_fill_rate": profit_fill_rate(econ),
        "grid": [
            {
                "p_fill": p,
                "expectancy": expectancy_at(econ, p, policy),
                "net": expectancy_at(econ, p, policy) * econ["trades"],
                "fee_saved_per_trade": (
                    (econ["maker_case_net"] - econ["taker_net"])
                    / econ["trades"]
                    if econ["trades"]
                    else 0.0
                ),
            }
            for p in grid
        ],
    }


def by_strategy(trades, grid=FILL_RATE_GRID, minimum_trades=1,
                policy=DEFAULT_POLICY):
    """Per-strategy sweep.

    docs/MAKER_ENTRY_EXPERIMENT.md is explicit: "Promote per strategy,
    never globally - the roster is not one system." Cells below
    `minimum_trades` are returned but marked, because a 2-trade cell
    cannot support a verdict no matter what the arithmetic says.
    """
    groups = {}
    for trade in trades:
        if not trade:
            continue
        key = (trade.get("strategy") or "unknown", trade.get("symbol"))
        groups.setdefault(key, []).append(trade)

    out = []
    for (strategy, symbol), rows in sorted(groups.items()):
        result = sweep(rows, grid=grid, policy=policy)
        result["strategy"] = strategy
        result["symbol"] = symbol
        result["sufficient"] = len(rows) >= minimum_trades
        out.append(result)
    return out