"""XRPUSD -- what does a $1 account actually need to survive and grow? (2026-11-04)

`xrp_compounding_sim.py` answers "what happens with THIS sizing". This
tool answers the question underneath it: **which sizing, if any, makes a
$1 account both survivable and growing** -- and what per-trade edge is
required for each one to be worth running at all.

Everything here runs on one cached trade population, so every row is the
same trades in the same order with only the position size changed. That
is the only honest way to compare sizing rules: otherwise a run that
sizes smaller also takes different trades and looks better for the wrong
reason.

Three facts drive the answer and each row reports the number that shows
it:

1. Geometry sets the bar. A 1.20% stop against a 0.40% target means the
   winrate needed to break even is 0.0120 / (0.0120 + 0.0040) = 77.5%
   BEFORE fees. Sizing cannot move that number -- it only decides how
   violently the account walks up to it.

2. Fees are charged on notional, so they are a fixed 0.04% of it. Against
   a 0.40% target that is a 10% tax on every win -- and against the
   ~0.10% of notional the book actually earns per trade, it is ~40% of
   the gross edge.

3. One lot is the smallest position (1 lot = 1 XRP ~= $1.25). At a $1.20
   stop that is $0.015 of risk, i.e. 1.5% of a $1 account no matter what,
   and it cannot shrink when the balance falls. Below ~$0.65 the minimum
   lot alone risks more than 2% per trade, which is the death spiral.

    python tools/xrp_growth_requirement.py data/reports/xrp_trades_1h_400.json
"""

import json
import os
import random
import sys
from statistics import median

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from filters.xrp_swing.admission import (  # noqa: E402
    LOT_SIZE,
    MAKER_ROUND_TRIP,
    MAX_LEVERAGE,
    max_affordable_lots,
)

START = 1.0
TP = float(os.environ.get("AEGIS_XRP_SWING_TP_PCT") or 0.0040)
SL = float(os.environ.get("AEGIS_XRP_SWING_SL_PCT") or 0.0120)
TARGETS = (5.0, 10.0, 25.0)
TRIALS = 3000
HORIZON = 200
# Fallback only: the real rate is derived from the cached window, because
# the 15m book takes far more trades per year than the 1h book and
# assuming 106 would understate its annual figures by ~3x.
TRADES_PER_YEAR = 106


def to_returns(trades):
    out = []
    for trade in trades:
        entry = trade.get("entry")
        exit_price = trade.get("exit_price") or trade.get("exit")
        side = str(trade.get("side") or "").upper()
        if not entry or not exit_price or side not in ("BUY", "SELL"):
            continue
        entry = float(entry)
        exit_price = float(exit_price)
        direction = 1.0 if side == "BUY" else -1.0
        out.append((direction * (exit_price - entry) / entry, entry))
    return out


def risk_lots(balance, entry, risk_pct):
    """Lots that put `risk_pct` of the balance at the stop.

    Floored to whole lots, which is the exchange's granularity. The
    floor is applied AFTER the balance test, so a $1 account asking for
    2% ($0.02 = 1.3 lots) gets 1 lot and is really risking 1.55% -- the
    quantization error is the reason small accounts cannot fine-tune.
    """
    per_lot = entry * SL * LOT_SIZE
    if per_lot <= 0:
        return 0
    return int((balance * risk_pct) / per_lot)


def simulate(returns, sizer, start=START):
    balance = start
    peak = start
    max_dd = 0.0
    streak = 0
    worst_streak = 0
    hits = {t: None for t in TARGETS}
    taken = 0
    stalled_at = None
    wiped = False
    notional_total = 0.0
    fees = 0.0
    gross = 0.0

    for i, (ret, entry) in enumerate(returns):
        lots = sizer(balance, entry)
        affordable = max_affordable_lots(balance, entry, MAX_LEVERAGE, 0.25)
        lots = min(lots, max(affordable, 0))
        if lots <= 0:
            # Not a blow-up: the account cannot fund even one lot. On a
            # small balance these are very different failures, so they
            # are counted separately rather than merged into "ruin".
            stalled_at = i
            break

        notional = lots * LOT_SIZE * entry
        fee = notional * MAKER_ROUND_TRIP
        pnl = notional * ret - fee
        balance += pnl
        gross += notional * ret
        fees += fee
        notional_total += notional
        taken += 1

        if balance <= 0:
            balance = 0.0
            wiped = True
            break

        peak = max(peak, balance)
        if peak > 0:
            max_dd = max(max_dd, (peak - balance) / peak)
        streak = streak + 1 if pnl <= 0 else 0
        worst_streak = max(worst_streak, streak)
        for t in TARGETS:
            if hits[t] is None and balance >= t:
                hits[t] = taken

    return {
        "balance": balance,
        "taken": taken,
        "max_dd": max_dd,
        "worst_streak": worst_streak,
        "stalled_at": stalled_at,
        "wiped": wiped,
        "fees": fees,
        "gross": gross,
        "notional": notional_total,
        "hits": hits,
    }


def monte_carlo(returns, sizer, trials=TRIALS, horizon=HORIZON, seed=11):
    rng = random.Random(seed)
    finals = []
    dds = []
    stalled = 0
    wiped = 0
    reach = {t: 0 for t in TARGETS}
    to_target = {t: [] for t in TARGETS}

    for _ in range(trials):
        sample = [rng.choice(returns) for _ in range(horizon)]
        stats = simulate(sample, sizer)
        finals.append(stats["balance"])
        dds.append(stats["max_dd"])
        if stats["wiped"]:
            wiped += 1
        elif stats["stalled_at"] is not None:
            stalled += 1
        for t in TARGETS:
            if stats["hits"][t] is not None:
                reach[t] += 1
                to_target[t].append(stats["hits"][t])

    finals.sort()
    dds.sort()
    n = len(finals)
    return {
        "stalled": stalled / n,
        "wiped": wiped / n,
        "median": finals[n // 2],
        "p10": finals[int(n * 0.10)],
        "p90": finals[int(n * 0.90)],
        "median_dd": dds[n // 2],
        "reach": {t: reach[t] / n for t in TARGETS},
        "to_target": {
            t: (median(to_target[t]) if to_target[t] else None) for t in TARGETS
        },
    }


def ladder(balance, entry):
    return 10 if balance < 5.0 else 40


def one_lot(balance, entry):
    return 1


def make_risk(pct, floor_one=False):
    """Risk-target sizer, optionally never dropping below one lot.

    With `floor_one` the account keeps trading one lot when the risk
    target rounds down to zero. That is what an operator would actually
    do, and it is the difference between an account that stalls and one
    that keeps going -- so both are measured.
    """

    def sizer(balance, entry):
        lots = risk_lots(balance, entry, pct)
        return max(lots, 1) if floor_one else lots

    sizer.pct = pct
    return sizer


def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return 1
    with open(sys.argv[1], "r", encoding="utf-8") as handle:
        payload = json.load(handle)
    returns = to_returns(payload["trades"])
    if not returns:
        print("no usable trades in cache")
        return 1

    global TRADES_PER_YEAR
    span = payload.get("span")
    if span and len(span) == 2 and span[1] > span[0]:
        years = (span[1] - span[0]) / (365 * 24 * 3600)
        if years > 0.05:
            TRADES_PER_YEAR = max(1, round(len(returns) / years))

    wins = sum(1 for r, _ in returns if r > 0)
    avg_price = sum(e for _, e in returns) / len(returns)
    gross_per_trade = sum(r for r, _ in returns) / len(returns)
    net_per_trade = gross_per_trade - MAKER_ROUND_TRIP
    breakeven_wr = SL / (SL + TP)

    print("==== GROWTH REQUIREMENT: XRPUSD swing, $1.00 start ====")
    print(f"trade population     : {sys.argv[1]}")
    print(f"trades in population : {len(returns)}")
    print(f"trade rate           : {TRADES_PER_YEAR} per year")
    print(f"winrate (price move) : {100.0 * wins / len(returns):.2f}%")
    print(f"avg entry price      : ${avg_price:.4f}")
    print(f"one lot notional     : ${LOT_SIZE * avg_price:.4f}")
    print()
    print("--- THE BAR (independent of sizing) ---")
    print(f"target / stop        : {100 * TP:.2f}% / {100 * SL:.2f}%")
    print(f"breakeven winrate    : {100 * breakeven_wr:.2f}%  (fees excluded)")
    print(f"winrate margin       : {100 * (wins / len(returns) - breakeven_wr):+.2f} pp")
    print(f"gross edge / trade   : {100 * gross_per_trade:.4f}% of notional")
    print(f"round-trip fee       : {100 * MAKER_ROUND_TRIP:.4f}% of notional")
    print(f"net edge / trade     : {100 * net_per_trade:.4f}% of notional")
    print(
        f"fee as share of edge : "
        f"{100 * MAKER_ROUND_TRIP / gross_per_trade:.1f}%"
        if gross_per_trade > 0
        else "fee as share of edge : edge is negative"
    )
    one_lot_risk = LOT_SIZE * avg_price * SL
    print()
    print("--- ONE-LOT FLOOR (the real reason $1 is hard) ---")
    print(f"risk per lot at stop : ${one_lot_risk:.4f}")
    print(f"  on a $1 account    : {100 * one_lot_risk / 1.0:.2f}% per trade")
    print(f"  on a $5 account    : {100 * one_lot_risk / 5.0:.2f}%")
    print(f"  on a $25 account   : {100 * one_lot_risk / 25.0:.2f}%")
    print(
        "balance at which 1 lot risks 2% : "
        f"${one_lot_risk / 0.02:.2f}"
    )

    print()
    print("--- MINIMUM CAPITAL FOR A RISK TARGET (1-lot granularity) ---")
    print(
        "balance needed so a risk target still buys >=1 lot after a drawdown:\n"
    )
    print(f"{'risk target':<14}{'1x buffer':>12}{'2x':>10}{'5x':>10}{'10x':>10}")
    for pct in (0.01, 0.02, 0.05, 0.10):
        cells = "".join(
            f"{(k * one_lot_risk / pct):>10.2f}" for k in (1, 2, 5, 10)
        )
        print(f"{100 * pct:>10.0f}%  {cells:>12}")

    print()
    print("--- SIZING SWEEP (same trades, resampled order, 200-trade horizon) ---")
    header = (
        f"{'sizing':<17}{'risk@$1':>9}{'wiped':>8}{'stalled':>9}"
        f"{'median':>9}{'p10':>8}{'p90':>9}{'medDD':>7}{'reach$5':>9}"
    )
    print(header)
    print("-" * len(header))

    modes = [
        ("ladder 10/40", ladder, 10 * one_lot_risk),
        ("fixed 1 lot", one_lot, one_lot_risk),
        ("risk 1%", make_risk(0.01), 0.01),
        ("risk 2%", make_risk(0.02), 0.02),
        ("risk 2% +floor", make_risk(0.02, True), 0.02),
        ("risk 5%", make_risk(0.05), 0.05),
        ("risk 5% +floor", make_risk(0.05, True), 0.05),
        ("risk 10%", make_risk(0.10), 0.10),
    ]

    for name, sizer, at_one in modes:
        result = monte_carlo(returns, sizer)
        print(
            f"{name:<17}{100 * at_one:>8.2f}%{100 * result['wiped']:>7.1f}%"
            f"{100 * result['stalled']:>8.1f}%"
            f"{result['median']:>9.3f}{result['p10']:>8.3f}"
            f"{result['p90']:>9.3f}{100 * result['median_dd']:>6.0f}%"
            f"{100 * result['reach'][5.0]:>8.1f}%"
        )

    print()
    print("wiped   = a trade took the balance to zero")
    print("stalled = balance could no longer fund one lot (not a blow-up)")

    # ------------------------------------------------------------------
    # The requirement, stated forwards: for a target annual return and a
    # risk budget, what winrate does the book have to hit? At 2% risk a
    # win pays 0.3333r and a loss costs r, while the fee costs 3.33% of
    # the risked amount, so per trade the account moves
    #   r * (1.3333 * WR - 1.0333)
    # which rearranges to the winrate on the left.
    # ------------------------------------------------------------------
    reward_ratio = TP / SL
    fee_per_risk = MAKER_ROUND_TRIP / SL
    print()
    print("--- REQUIRED WINRATE FOR A GROWTH TARGET ---")
    targets = (0.10, 0.20, 0.50, 1.00)
    hazards = ((0.02, "2% (1 lot on $1)"), (0.05, "5%"), (0.10, "10%"))
    print(
        f"{'risk/trade':<18}"
        + "".join(f"{f'{int(100 * t)}%/yr':>11}" for t in targets)
        + f"{'breakeven':>11}"
    )
    for risk, label in hazards:
        row = ""
        for target in targets:
            per_trade = target / TRADES_PER_YEAR / risk
            needed = (per_trade + 1.0 + fee_per_risk) / (1.0 + reward_ratio)
            row += (
                f"{100 * needed:>10.1f}%" if needed <= 1 else f"{'impossible':>11}"
            )
        breakeven = (1.0 + fee_per_risk) / (1.0 + reward_ratio)
        print(f"{label:<18}{row}{100 * breakeven:>10.1f}%")
    print(
        f"  measured winrate: {100 * wins / len(returns):.1f}%  "
        f"({TRADES_PER_YEAR} trades/yr assumed)"
    )
    print()
    print("--- IMPLIED ANNUAL GROWTH (net edge x notional / balance) ---")
    for name, sizer, at_one in modes:
        notional = sizer(1.0, avg_price) * LOT_SIZE * avg_price
        if notional <= 0:
            print(f"{name:<18} cannot open a trade at $1")
            continue
        per_trade = notional * net_per_trade
        annual = per_trade * TRADES_PER_YEAR
        print(
            f"{name:<18} notional ${notional:>7.2f}  "
            f"${per_trade:+.5f}/trade  "
            f"{100 * annual:.1f}% per {TRADES_PER_YEAR} trades"
        )
    print()
    print(
        "NOTE: the annual figure is the expectation only. At the risk "
        "levels that produce it, the variance dominates -- read it "
        "together with the ruin and p10 columns."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
