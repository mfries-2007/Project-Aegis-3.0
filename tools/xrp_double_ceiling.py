"""Exact ceiling on P(double before ruin) for a $1 account in 7 days.

This tool answers one question with a number instead of an opinion: of all
possible bet sizes, what is the *maximum* probability a $1 XRP account can
reach $2 before it is wiped, using only a book that has actually been
measured?

Three methods, deliberately layered so they can be cross-checked:

1. ``bold_play``  -- the closed form. With a positive edge and a hard
   target, probability of success is maximised by betting as large as
   survives, because success needs the fewest consecutive favourable
   trades. P = p^k where k is the smallest k with (1 + L*g)^k >= 2.
2. ``exact_dp``   -- dynamic programming over the real balance, in units
   of "one lot of risk", so it includes partial-recovery paths, the hard
   granularity of whole lots, and the point where the account can no
   longer fund a single lot.
3. ``week_limit`` -- multiplies by the probability that enough trades
   actually occur inside 7 days at the book's measured rate. A strategy
   that needs 3 wins but only trades twice a week is not a 53% plan.

Why whole lots matter at $1: one XRP lot is ~$1.62 notional. The risk on
one lot at a 1.2% stop plus cost is $0.0203 -- 2% of a $1 account. So a
$1 account can hold at most ~49 lots, and 49 lots is 79x leverage, which
is exactly where one loss consumes the account. The granularity and the
ruin point are the same constraint.
"""

import math
import statistics
import sys

# --- measured books (from the 415-day and 400-day archives) -------------

COST = 0.000525          # maker/maker round trip, 0.0525% of notional
PRICE = 1.62             # XRP notional per lot
LOT_RISK = PRICE * (0.0120 + COST)   # $0.020291 = one lot's worth of risk

BOOKS = {
    "1h swing (400d)": dict(p=0.8113, tp=0.0040, sl=0.0120, per_week=1.9),
    "5m micro (415d)": dict(p=0.7830, tp=0.00207, sl=0.00621, per_week=5.1),
    # Geometry is read from the archived trades, not assumed: every trade
    # in the 15m cache exits at exactly +0.400% or -1.200%, the same shape
    # as the 1h book (231 take-profits, 96 stops, no time exits).
    "15m swing (415d)": dict(p=0.7064, tp=0.0040, sl=0.0120, per_week=5.5),
    "1m micro (404d)": dict(p=0.7520, tp=0.00231, sl=0.00693, per_week=3.0),
}

TARGET = 2.0


def odds(p, tp, sl):
    """Win/loss multipliers per unit of notional, cost charged both ways."""

    return tp - COST, sl + COST


def lot_ceiling(p, tp, sl, capital=1.0):
    """Leverage reachable with whole lots, for THIS book's stop.

    A wide stop burns more of the account per lot, so a book with a 1.8%
    stop cannot reach the same leverage as one with 0.6% -- at $1 the
    granularity, not the platform, sets the cap.
    """

    _win, loss_frac = odds(p, tp, sl)
    lots = max(1, int(capital / (PRICE * loss_frac)))
    return lots * PRICE / capital


def bold_play(p, tp, sl, trades_available):
    """Maximum P(2x) by consecutive wins at the largest reachable size.

    The size is capped twice: by the stop (a loss wide enough to consume
    the account ends it) and by lot granularity (a $1 account cannot
    express 145x, only 49 whole lots).
    """

    win_frac, loss_frac = odds(p, tp, sl)

    l_stop = 0.98 / loss_frac
    l_lots = lot_ceiling(p, tp, sl)
    l_max = min(l_stop, l_lots)

    k = math.ceil(math.log(TARGET) / math.log1p(l_max * win_frac))
    need = k * math.log1p(l_max * win_frac)
    p_exact = p**k

    if trades_available < k:
        return None  # cannot even complete the sequence in the time allowed

    return {
        "leverage": l_max,
        "capped_by": "lots" if l_lots < l_stop else "stop",
        "wins_needed": k,
        "gain_total": math.expm1(need),
        "p": p_exact,
        "ruin": 1.0 - p_exact,
        "ev": p_exact * math.exp(need) - 1.0,
    }


def exact_dp(p, tp, sl, trades, step=0.0005):
    """P(2x before ruin) with the optimal lot count on every bar, exactly.

    Worked in dollars, not units, so a book with an unusual stop cannot
    silently borrow another book's risk-per-lot. One lot risks
    ``PRICE * (sl + cost)``; the account is dead when it can no longer
    fund that. Returns the value plus every DP table, so the policy can
    be replayed and checked against Monte Carlo.
    """

    win_frac, loss_frac = odds(p, tp, sl)
    lot_risk = PRICE * loss_frac          # dollars lost per lot
    lot_win = PRICE * win_frac            # dollars won per lot

    n_states = int(math.ceil(TARGET / step)) + 2

    def idx(value):
        return min(n_states - 1, max(0, int(round(value / step))))

    value = [0.0] * n_states
    for i in range(n_states):
        if i * step >= TARGET:
            value[i] = 1.0
    tables = [value]

    for _ in range(trades):
        nxt = [0.0] * n_states
        for i in range(n_states):
            balance = i * step
            if balance >= TARGET:
                nxt[i] = 1.0
                continue
            max_lots = int(balance / lot_risk)
            if max_lots < 1:
                nxt[i] = 0.0
                continue
            best = 0.0
            for lots in range(1, max_lots + 1):
                up = idx(balance + lots * lot_win)
                down = idx(balance - lots * lot_risk)
                candidate = p * value[up] + (1.0 - p) * value[down]
                if candidate > best:
                    best = candidate
            nxt[i] = best
        value = nxt
        tables.append(value)

    return value[idx(1.0)], tables, idx, lot_risk, lot_win, step


def monte_carlo(p, tables, idx, lot_risk, lot_win, trades, trials=20000, seed=7):
    """Replay the DP's own policy. If this does not match the DP, the
    recursion is wrong and the reported ceiling is fiction."""

    import random

    rng = random.Random(seed)
    hits = ruins = 0
    for _ in range(trials):
        balance = 1.0
        for remaining in range(trades, 0, -1):
            if balance >= TARGET or balance < lot_risk:
                break
            table = tables[remaining - 1]
            max_lots = int(balance / lot_risk)
            best_value, best_lots = -1.0, 1
            for lots in range(1, max_lots + 1):
                candidate = p * table[idx(balance + lots * lot_win)] + (1 - p) * table[
                    idx(balance - lots * lot_risk)
                ]
                if candidate > best_value:
                    best_value, best_lots = candidate, lots
            if rng.random() < p:
                balance += best_lots * lot_win
            else:
                balance -= best_lots * lot_risk
        hits += 1 if balance >= TARGET else 0
        ruins += 1 if balance < lot_risk else 0
    return hits / trials, ruins / trials


def poisson_at_least(lam, k):
    """P(at least k events) for a Poisson process -- trade arrival."""

    if k <= 0:
        return 1.0
    tail = 0.0
    term = math.exp(-lam)
    for i in range(k):
        tail += term
        term *= lam / (i + 1)
    return max(0.0, 1.0 - tail)


def main():
    print("==== CEILING ON $1 -> $2 IN 7 DAYS: XRPUSD, 1.62/lot ====")
    print(f"cost {100 * COST:.4f}% round trip; one lot's risk = ${LOT_RISK:.5f}")
    print(f"a $1 account funds at most {int(1.0 / LOT_RISK)} lots")
    print(
        "survivable leverage ceiling: one loss is total below "
        f"{0.98 / (0.0120 + COST):.1f}x\n"
    )

    rows = []
    for name, book in BOOKS.items():
        p, tp, sl, per_week = book["p"], book["tp"], book["sl"], book["per_week"]
        max_trades = 6  # a week cannot hold more than a handful of these

        bold = bold_play(p, tp, sl, max_trades)
        if bold is None:
            print(f"{name}: cannot double inside a week at any survivable size")
            continue

        dp_full, tables, idx, lot_risk, lot_win, step = exact_dp(
            p, tp, sl, trades=max_trades
        )
        mc_hit, _mc_ruin = monte_carlo(p, tables, idx, lot_risk, lot_win, max_trades)
        arrival = poisson_at_least(per_week, bold["wins_needed"])
        p_week = bold["p"] * arrival

        rows.append(
            dict(
                name=name,
                p=p,
                per_week=per_week,
                wins=bold["wins_needed"],
                leverage=bold["leverage"],
                bold=bold["p"],
                dp=dp_full,
                mc=mc_hit,
                arrival=arrival,
                p_week=p_week,
                ev=bold["ev"],
            )
        )

    header = (
        f"{'book':<18}{'wr':>7}{'tr/wk':>7}{'wins':>6}{'lev':>7}"
        f"{'P(bold)':>9}{'P(dp)':>8}{'MC check':>9}{'arrival':>9}{'P(week)':>9}{'EV $':>8}"
    )
    print(header)
    print("-" * len(header))
    for row in sorted(rows, key=lambda r: r["dp"] * r["arrival"], reverse=True):
        print(
            f"{row['name']:<18}{100 * row['p']:>6.1f}%{row['per_week']:>7.1f}"
            f"{row['wins']:>6}{row['leverage']:>6.0f}x"
            f"{100 * row['bold']:>8.1f}%{100 * row['dp']:>7.1f}%"
            f"{100 * row['mc']:>8.1f}%"
            f"{100 * row['arrival']:>8.1f}%{100 * row['dp'] * row['arrival']:>8.1f}%"
            f"{row['ev']:>+8.3f}"
        )

    print()
    best = max(rows, key=lambda r: r["dp"] * r["arrival"])
    print(f"CEILING: {100 * best['p_week']:.1f}% that $1 reaches $2 inside 7 days")
    print(
        f"         using {best['name']} at {best['leverage']:.0f}x, "
        f"needing {best['wins']} consecutive wins"
    )
    print(
        f"         the other {100 * (1 - best['p_week']):.1f}%: "
        "the account is wiped, not dented"
    )
    print()

    # --- what the ceiling costs you, and what it cannot buy -----------
    print("--- WHY NO PLAN EXCEEDS THIS ---")
    win_frac, loss_frac = 0.0120 * 0 + (BOOKS[best["name"]]["tp"] - COST), (
        BOOKS[best["name"]]["sl"] + COST
    )
    for k in (2, 3, 4, 6):
        leverage = (math.exp(math.log(TARGET) / k) - 1.0) / win_frac
        fatal = leverage * loss_frac >= 1.0
        print(
            f"  double in {k} wins -> {leverage:6.1f}x, "
            f"one loss costs {100 * min(1.0, leverage * loss_frac):5.1f}% "
            f"{'(RUIN)' if fatal else ''}"
        )
    print(
        "  Fewer wins than the ceiling needs more leverage than survives, "
        "so the ceiling is set by\n  the ruin constraint, not by skill."
    )

    # --- the sizing that does NOT gamble the account ------------------
    print()
    print("--- SURVIVABLE PLAN (no wipeout, measured expectation) ---")
    for name in ("1h swing (400d)",):
        book = BOOKS[name]
        p, tp, sl, per_week = book["p"], book["tp"], book["sl"], book["per_week"]
        win_frac, loss_frac = odds(p, tp, sl)
        for leverage in (1.62, 5, 10, 12):
            gain = leverage * win_frac
            loss = leverage * loss_frac
            expected = p * math.log1p(gain) + (1 - p) * math.log1p(-loss)
            weeks = math.log(2) / (expected * per_week)
            years = weeks / 52.0
            print(
                f"  {leverage:>5.2f}x: win +{100 * gain:.2f}% loss -{100 * loss:.2f}%"
                f"  growth {100 * expected:+.4f}%/trade"
                f"  -> doubles in {years:>5.1f} years"
            )

    # --- sanity: what if the fees vanished? ---------------------------
    print()
    print("--- IF THE ROUND TRIP WERE FREE (maker rebate) ---")
    for name, book in BOOKS.items():
        win_frac = book["tp"]
        loss_frac = book["sl"]
        l_max = 0.98 / loss_frac
        k = math.ceil(math.log(TARGET) / math.log1p(l_max * win_frac))
        print(
            f"  {name:<18} needs {k} wins at {l_max:5.1f}x"
            f" -> P {100 * book['p'] ** k:>5.1f}%"
            f" (arrival {100 * poisson_at_least(book['per_week'], k):.0f}%)"
        )


if __name__ == "__main__":
    sys.exit(main())
