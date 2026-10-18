"""Measure the Scalper Offer against the recorded candidate corpus.

Recomputes the fee wall for every row in data/research/candidates_*.jsonl
with the offer off and on, and reports what the promotion actually buys:
how many setups cross the wall, and whether the newly admitted ones are
real trades or just churn.

Deliberately reports the newly-admitted set's realised outcome, not just
its count. A gate that admits more trades is only worth having if those
trades are better than nothing; "the wall doubled the trade count" is
exactly the kind of number that reads like an improvement and is not.

SPEED NOTE
----------
``clears_fee_wall`` resolves the account fee tier on every call, and the
tier resolver touches the journals. At ~70k rows x two passes that is
minutes of I/O for arithmetic that does not change between rows, so the
two stop-fraction thresholds are resolved ONCE and the loop below is the
same ``stop_fraction >= floor`` comparison the wall performs, in pure
floats. ``--verify`` re-runs a sample through the real callables to prove
the shortcut did not drift.
"""

import argparse
import glob
import json
import os
import sys
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from config.instruments import FEE_DISCOUNT_ENV, SCALPER_OFFER_ENV, fee_rate
from decision.risk import fee_wall as fw

OFF = False
ON = True


def offer(active):
    """Set the account-level offer switch for one measurement pass."""
    if active:
        os.environ[SCALPER_OFFER_ENV] = "1"
    else:
        os.environ.pop(SCALPER_OFFER_ENV, None)


def floors(symbol):
    """{offer_active: min stop fraction} for one symbol.

    This is the wall's own derivation, resolved twice instead of once
    per candidate. ``fee_wall.clears_fee_wall`` asks exactly
    ``stop_fraction >= min_stop_fraction(symbol)`` -- the stop-distance
    share of price cancels the price and the quantity -- so comparing
    against these two numbers IS the wall, not an approximation of it.
    """
    offer(OFF)
    without = fw.min_stop_fraction(symbol)
    offer(ON)
    with_offer = fw.min_stop_fraction(symbol)
    offer(OFF)
    return {False: without, True: with_offer}


def realised_r(row):
    """Best-effort R actually achieved, from what the row recorded.

    ``outcome`` is authoritative where present; otherwise the trade is
    scored by the excursion the row recorded, which is conservative
    (a stop that was tagged as reached scores -1).
    """
    stop_fraction = row.get("stop_fraction") or 0.0
    if not stop_fraction:
        return None
    tp_fraction = row.get("tp_fraction") or 0.0
    target_r = tp_fraction / stop_fraction if stop_fraction else 0.0
    outcome = str(row.get("outcome") or "").lower()
    if outcome in ("target", "tp", "win"):
        return target_r
    if outcome in ("stop", "sl", "loss"):
        return -1.0
    mfe = row.get("mfe_r")
    mae = row.get("mae_r")
    if mfe is None:
        return None
    if mae is not None and mae >= 1.0 and mfe < target_r:
        return -1.0
    return float(mfe)


class Bucket(object):
    """Gross and net R for one population of admitted setups.

    Net is the only column that matters. The fee wall exists because a
    setup that is positive GROSS and negative NET is a trade that loses
    money while looking like a winner in every report -- which is
    precisely what the round-8 legs showed (gross +$3.38, net -$0.21).
    """

    __slots__ = ("n", "gross", "net", "wins")

    def __init__(self):
        self.n = 0
        self.gross = []
        self.net = []
        self.wins = 0

    def add(self, r, fee_r):
        self.n += 1
        if r is None:
            return
        self.gross.append(r)
        self.net.append(r - fee_r)
        self.wins += int(r > 0)

    def report(self, label, total):
        if not self.n:
            print("  %-16s 0 setups" % label)
            return
        n = len(self.gross)
        mean = sum(self.gross) / n if n else float("nan")
        net = sum(self.net) / n if n else float("nan")
        win = self.wins / n * 100.0 if n else float("nan")
        print(
            "  %-16s %7d setups %5.1f%%  | gross %+6.3fR"
            "  fee %5.3fR  NET %+7.3fR  win %5.1f%%"
            % (label, self.n, self.n / total * 100.0, mean,
               mean - net, net, win)
        )


def load(pattern):
    for path in sorted(glob.glob(pattern)):
        with open(path, "r", encoding="utf-8") as handle:
            for line in handle:
                line = line.strip()
                if not line:
                    continue
                try:
                    yield json.loads(line)
                except ValueError:
                    continue


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fee-discount", default=os.environ.get(FEE_DISCOUNT_ENV, "0"),
        help="fractional discount off list, 0.0-1.0 (default: the "
             "configured AEGIS_FEE_DISCOUNT, else list price)",
    )
    parser.add_argument(
        "--verify", type=int, default=200,
        help="re-check N sampled rows through the real callables "
             "(0 disables; default 200)",
    )
    args = parser.parse_args(argv)

    by_symbol = {}
    rows = []
    for row in load("data/research/candidates_*.jsonl"):
        entry, stop = row.get("entry"), row.get("stop")
        if not entry or not stop:
            continue
        entry = float(entry)
        distance = abs(entry - float(stop))
        if entry <= 0 or distance <= 0:
            continue
        stop_fraction = distance / entry
        symbol = row.get("symbol")
        rows.append((symbol, stop_fraction, row))

    if not rows:
        print("no candidates found")
        return 1

    for symbol in {r[0] for r in rows}:
        by_symbol[symbol] = floors(symbol)

    total = len(rows)
    buckets = {OFF: Bucket(), ON: Bucket(), "new": Bucket()}
    per_mode = defaultdict(lambda: {OFF: 0, ON: 0, "new": 0})
    sampled = []

    # Fee charged, expressed in R. The wall is quantity-independent
    # precisely because this is a pure function of the stop fraction:
    #   fee share of risk = rate * entry / stop = rate / stop_fraction
    # so one rate and one stop fraction give the cost in R with no
    # position size anywhere in it.
    entry_rate = float(fee_rate(None, "taker"))

    for symbol, stop_fraction, row in rows:
        floor = by_symbol[symbol]
        passes_off = stop_fraction >= floor[OFF]
        passes_on = stop_fraction >= floor[ON]
        r = realised_r(row)
        mode = row.get("mode") or "?"
        fee_off_r = entry_rate * 2.0 / stop_fraction
        fee_on_r = entry_rate / stop_fraction
        if passes_off:
            buckets[OFF].add(r, fee_off_r)
        if passes_on:
            buckets[ON].add(r, fee_on_r)
        per_mode[mode][OFF] += int(passes_off)
        per_mode[mode][ON] += int(passes_on)
        if passes_on and not passes_off:
            buckets["new"].add(r, fee_on_r)
            per_mode[mode]["new"] += 1
        if len(sampled) < args.verify:
            sampled.append((symbol, row["entry"], abs(
                float(row["entry"]) - float(row["stop"]))))

    print("Scalper Offer impact on %d recorded setups" % total)
    print("entry rate %.4f%%/side (AEGIS_FEE_DISCOUNT=%s)\n"
          % (entry_rate * 100.0, args.fee_discount))

    print("FEE WALL OUTCOME")
    buckets[OFF].report("offer OFF", total)
    buckets[ON].report("offer ON", total)
    buckets["new"].report("newly admitted", total)
    if buckets[OFF].n:
        print(
            "\n  survivors x%.2f" % (buckets[ON].n / buckets[OFF].n)
        )

    print("\nBY MODE")
    print("  %-8s %9s %9s %7s" % ("mode", "offer OFF", "offer ON", "newly"))
    for mode in sorted(per_mode):
        s = per_mode[mode]
        print("  %-8s %9d %9d %7d" % (mode, s[OFF], s[ON], s["new"]))

    print("\nSTOP FLOOR (list tier, no fee discount)")
    print("  %-10s %-24s %10s %10s"
          % ("symbol", "quantity", "offer OFF", "offer ON"))
    for symbol in sorted(by_symbol):
        floor = by_symbol[symbol]
        print("  %-10s %-24s %9.4f%% %9.4f%%"
              % (symbol, "fee wall min_stop", floor[OFF] * 100,
                 floor[ON] * 100))

    if sampled:
        print("\nVERIFY (re-running %d sampled rows through the real "
              "clears_fee_wall)" % len(sampled))
        mismatches = 0
        for symbol, entry, distance in sampled:
            offer(OFF)
            direct_off = fw.clears_fee_wall(entry, distance, symbol=symbol)
            offer(ON)
            direct_on = fw.clears_fee_wall(entry, distance, symbol=symbol)
            if direct_off != (distance / entry >= by_symbol[symbol][OFF]):
                mismatches += 1
            if direct_on != (distance / entry >= by_symbol[symbol][ON]):
                mismatches += 1
        offer(OFF)
        print("  mismatches: %d" % mismatches)
        if mismatches:
            print("  SHORT CUT IS WRONG -- do not trust the table above")
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
