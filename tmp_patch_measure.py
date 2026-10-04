"""Fix the measurement: actually toggle the offer between passes."""
import ast
import io
import os

PATH = "tools/scalper_offer_impact.py"

PAIRS = [
    (
        '''        off = clears_fee_wall(entry, stop_distance, symbol=symbol)
        on = clears_fee_wall(entry, stop_distance, symbol=symbol)''',
        '''        # The offer is account state read from the environment, so the
        # two passes have to genuinely toggle it. Calling the wall twice
        # without toggling would return the same answer twice and the
        # whole measurement would be a tautology.
        offer(OFF)
        off = clears_fee_wall(entry, stop_distance, symbol=symbol)
        offer(ON)
        on = clears_fee_wall(entry, stop_distance, symbol=symbol)''',
    ),
    (
        '''        share_off = fee_share_of_risk(entry, stop_distance, symbol)
        share_on = fee_share_of_risk(entry, stop_distance, symbol)
        buckets["all"]["off_share"] = share_off
        buckets["all"]["on_share"] = share_on

''',
        "",
    ),
    (
        '''from decision.risk.fee_wall import clears_fee_wall, fee_share_of_risk

FLOOR_PCT = 0.0045  # the engine's TP-distance floor, in price terms''',
        '''from config.instruments import SCALPER_OFFER_ENV
from decision.risk.fee_wall import clears_fee_wall

FLOOR_PCT = 0.0045  # the engine's TP-distance floor, in price terms

OFF = False
ON = True


def offer(active):
    """Set the account-level offer switch for one measurement pass."""
    if active:
        os.environ[SCALPER_OFFER_ENV] = "1"
    else:
        os.environ.pop(SCALPER_OFFER_ENV, None)''',
    ),
    (
        '''    print("\\nSTOP FLOOR")
    print("  fee wall    %.4f%% -> %.4f%%" % (
        min_stop_fraction("BTCUSD") * 100,
        min_stop_fraction("BTCUSD") * 100,
    ))
    print("  scalp clamp %.4f%%" % (stop_fraction_floor(symbol="BTCUSD") * 100))
    return 0''',
        '''    print("\\nSTOP FLOOR (BTCUSD, list tier, no fee discount)")
    print("  %-22s %8s %8s" % ("", "offer OFF", "offer ON"))
    for label, fn in (
        ("fee wall min_stop_fraction", lambda: min_stop_fraction("BTCUSD") * 100),
        ("scalp clamp", lambda: stop_fraction_floor(symbol="BTCUSD") * 100),
        ("swing clamp", lambda: stop_fraction_floor("BTCUSD") * 100),
    ):
        offer(OFF)
        before = fn()
        offer(ON)
        after = fn()
        print("  %-22s %7.4f%% %7.4f%%" % (label, before, after))
    offer(OFF)
    return 0''',
    ),
]

handle = io.open(PATH, encoding="utf-8")
src = handle.read()
handle.close()

for i, (old, new) in enumerate(PAIRS):
    count = src.count(old)
    if count != 1:
        raise SystemExit(
            "anchor %d matched %d times:\n%r" % (i, count, old[:160])
        )
    src = src.replace(old, new, 1)

ast.parse(src, filename=PATH)
tmp = PATH + ".tmp"
handle = io.open(tmp, "w", encoding="utf-8", newline="")
handle.write(src)
handle.close()
os.replace(tmp, PATH)
print("OK", PATH)