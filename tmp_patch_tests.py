"""Fix the offer tests: notional band, gate direction, fixture order."""
import ast
import io
import os

PATH = "tests/test_scalper_offer.py"

PAIRS = [
    # is_fixture_leg accepts a band of roughly $1-$500 and rejects both
    # tails, so $50,000 was rejected as scaffolding and the offer filter
    # was never reached.
    (
        '''def _leg(rate, modelled, notional=50_000.0):
    """Notional well above the $500 fixture ceiling.

    Below it ``is_fixture_leg`` would reject these rows as scaffolding
    and the offer filter would never be reached -- the test would pass
    for the wrong reason.
    """''',
        '''def _leg(rate, modelled, notional=400.0):
    """Notional inside the band ``is_fixture_leg`` accepts (~$1-$500).

    Outside it these rows are rejected as scaffolding and the offer
    filter is never reached -- the test would pass for the wrong
    reason, which is worse than failing.
    """''',
    ),
    # The offer OPENS the gate; asserting it closed had the direction
    # backwards.
    (
        '''    # 0.30% stop at $100k: 0.059% x 2 x 100000/300 = 39.3% of risk,
    # far over the 25% budget. With the close free it is 19.7%, which
    # fits. No keyword arguments were passed by the caller.
    price, stop = 100_000.0, 300.0
    assert fw.clears_fee_wall(price, stop) is False
    assert fw.fee_share_of_risk(price, stop) == pytest.approx(0.3933, rel=1e-3)''',
        '''    # A 0.30% stop at $100k. Without the offer the round trip is two
    # taker charges: 0.059% x 2 x 100000/300 = 39.3% of risk, well over
    # the 25% budget, so this geometry is REFUSED. With the close free
    # it is 19.7% and the same call now admits it.
    #
    # That is the entire commercial case for the promotion: a stop
    # narrower than 0.47% of price stops being tradable, and 0.47% is
    # wider than most of the setups these strategies find. Note that
    # the caller passed NO keyword arguments at all.
    price, stop = 100_000.0, 300.0
    assert fw.clears_fee_wall(price, stop) is True
    assert fw.fee_share_of_risk(price, stop) == pytest.approx(
        0.1967, rel=1e-3
    )''',
    ),
    # Taking BOTH fixtures meant offer_off ran last and deleted the
    # variable the assertion was about.
    (
        "def test_offer_halves_the_stop_floor(offer_on, offer_off):",
        "def test_offer_halves_the_stop_floor(offer_on):",
    ),
    (
        "def test_offer_halves_the_geometry_clamps(offer_on, offer_off):",
        "def test_offer_halves_the_geometry_clamps(offer_on):",
    ),
    (
        "def test_offer_lowers_the_fill_rate_a_rest_must_achieve(offer_on, offer_off):",
        "def test_offer_lowers_the_fill_rate_a_rest_must_achieve(offer_on):",
    ),
    (
        '''def test_offer_halves_the_round_trip(offer_on, offer_off):''',
        '''def test_offer_halves_the_round_trip(offer_on):''',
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