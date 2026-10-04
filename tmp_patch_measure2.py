"""Add net-of-fee R to the offer impact measurement."""
import ast
import io
import os

PATH = "tools/scalper_offer_impact.py"

PAIRS = [
    (
        '''import argparse
import glob
import json
import os
import sys
from collections import defaultdict''',
        '''import argparse
import glob
import json
import os
import sys
from collections import defaultdict''',
    ),
    (
        '''class Bucket(object):
    __slots__ = ("n", "rs", "wins")

    def __init__(self):
        self.n = 0
        self.rs = []
        self.wins = 0

    def add(self, r):
        self.n += 1
        if r is not None:
            self.rs.append(r)
            self.wins += int(r > 0)

    def report(self, label, total):
        if not self.n:
            print("  %-16s 0 setups" % label)
            return
        n = len(self.rs)
        mean = sum(self.rs) / n if n else float("nan")
        win = self.wins / n * 100.0 if n else float("nan")
        print(
            "  %-16s %7d setups  %5.1f%% of all  |  mean R %+7.3f"
            "  win %5.1f%%  (scored %d)"
            % (label, self.n, self.n / total * 100.0, mean, win, n)
        )''',
        '''class Bucket(object):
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
        )''',
    ),
    (
        '''    for symbol, stop_fraction, row in rows:
        floor = by_symbol[symbol]
        passes_off = stop_fraction >= floor[OFF]
        passes_on = stop_fraction >= floor[ON]
        r = realised_r(row)
        mode = row.get("mode") or "?"
        if passes_off:
            buckets[OFF].add(r)
        if passes_on:
            buckets[ON].add(r)
        per_mode[mode][OFF] += int(passes_off)
        per_mode[mode][ON] += int(passes_on)
        if passes_on and not passes_off:
            buckets["new"].add(r)
            per_mode[mode]["new"] += 1''',
        '''    # Fee charged, expressed in R. The wall is quantity-independent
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
            per_mode[mode]["new"] += 1''',
    ),
    (
        '''from config.instruments import SCALPER_OFFER_ENV
from decision.risk import fee_wall as fw''',
        '''from config.instruments import FEE_DISCOUNT_ENV, SCALPER_OFFER_ENV, fee_rate
from decision.risk import fee_wall as fw''',
    ),
    (
        '''    parser.add_argument(
        "--verify", type=int, default=200,''',
        '''    parser.add_argument(
        "--fee-discount", default=os.environ.get(FEE_DISCOUNT_ENV, "0"),
        help="fractional discount off list, 0.0-1.0 (default: the "
             "configured AEGIS_FEE_DISCOUNT, else list price)",
    )
    parser.add_argument(
        "--verify", type=int, default=200,''',
    ),
    (
        '''    print("Scalper Offer impact on %d recorded setups\\n" % total)''',
        '''    print("Scalper Offer impact on %d recorded setups" % total)
    print("entry rate %.4f%%/side (AEGIS_FEE_DISCOUNT=%s)\\n"
          % (entry_rate * 100.0, args.fee_discount))''',
    ),
]

handle = io.open(PATH, encoding="utf-8")
src = handle.read()
handle.close()

for i, (old, new) in enumerate(PAIRS):
    count = src.count(old)
    if count != 1:
        raise SystemExit(
            "anchor %d matched %d times:\n%r" % (i, count, old[:170])
        )
    src = src.replace(old, new, 1)

ast.parse(src, filename=PATH)
tmp = PATH + ".tmp"
handle = io.open(tmp, "w", encoding="utf-8", newline="")
handle.write(src)
handle.close()
os.replace(tmp, PATH)
print("OK", PATH)