"""How many HTTP round trips does the risk gate add to one order?

Attaching a live position source (`attach_position_source`) fixed a
real cap that could never fire -- with `open_positions` permanently
empty, a $2,200 aggregate was accepted against a $250 limit. The cost
of that fix is a network call on the order path, and until now that
cost was carried as a note rather than a number.

This file pins the STRUCTURAL half of the question, which is a
property of the wiring and therefore measurable without credentials:
how many round trips one order makes. The other half -- how many
milliseconds Delta takes to answer them -- needs a live testnet run and
is not something a unit test may assert.

Measured baseline (2026-10-05), counting a stubbed client, and
re-measured 2026-10-16 after the reader was repaired:
  opening order ....... 1 call  (POSITION_READ_PATH)
  reduce-only close ... 1 call  (POSITION_READ_PATH)
  entry + exit cycle .. 2 calls

The 2026-10-05 run labelled the read `/v2/positions` because that is what
the reader asked for -- and Delta REFUSES that path (`400 bad_schema`), so
the number was measured on a stub answering a call production could never
make. The count is unchanged; the path is now the one the venue returns
positions from.

One round trip per order is the budget, and an entry/exit cycle
therefore costs two. It is set HERE rather than derived, because the
point is to make growth loud: a refactor that adds a wallet read per
order, or that refreshes once per leg of a bracket, triples the
order-path latency and would otherwise pass every test in the suite
silently.

Note that reduce-only pays the tax too. That is deliberate for now --
a close shrinks exposure and cannot open risk, but it still runs
`enforce_risk_limits`, and the aggregate caps read the same
`open_positions` list. If that is ever optimised away, DELETE this
budget with the change that did it rather than leaving a number nobody
believes.
"""

from __future__ import annotations

from execution.live_state import open_positions_reader
from execution.risk_gate import OrderRiskRequest, RiskGate

# The whole point of this file. See the module docstring.
#
# One, not two, and deliberately so. A budget of 2 is not a tripwire:
# doubling the fetch lands exactly ON 2 and passes, which was measured
# before this constant was set to 1. One is the measured truth, and a
# second call has to be argued for here rather than inherited.
MAX_ROUND_TRIPS_PER_ORDER = 1

# The one endpoint the budget may be spent on. It is the MARGINED read,
# not the bare `/v2/positions`: the bare path is refused by Delta with
# `400 bad_schema ("one out of product_id or underlying_asset_symbol is
# required")`, measured on testnet 2026-10-16, so a refresh against it
# raised instead of returning a position list. Naming the path here makes
# reverting it a test failure rather than a silent return to a read that
# never answered.
POSITION_READ_PATH = "/v2/positions/margined"


class CountingClient:
    """A signed-client stand-in that counts `get` and answers both reads.

    Returns an empty position list, which is a legitimate answer: a
    flat account. The cap under test here is "how much does one order
    cost", not "does a breach still fire" -- tools/risk_gate_audit.py
    owns the latter.
    """

    def __init__(self):
        self.calls: list[str] = []

    def get(self, path, **_kwargs):
        self.calls.append(path)
        if path == "/v2/positions":
            # Mirror the venue: the bare path answers 400 bad_schema, so
            # a revert to it fails here loudly instead of passing against
            # a stub that answered a call production could never make.
            raise RuntimeError("Delta Exchange HTTP 400: bad_schema")
        if path == POSITION_READ_PATH:
            return {"result": []}
        if path == "/v2/wallet/balances":
            return {"result": [{"balance": 10_000.0,
                                "available_balance": 10_000.0}]}
        return {}


def _gate(client):
    gate = RiskGate()
    gate.attach_position_source(open_positions_reader(client))
    gate.load_state_from_balance(lambda: 10_000.0)
    return gate


def _order(**overrides):
    base = dict(symbol="BTCUSD", side="BUY", entry=60_000.0,
                stop_loss=59_900.0, lots=1)
    base.update(overrides)
    return OrderRiskRequest(**base)


class TestOrderPathBudget:
    def test_one_opening_order_costs_at_most_the_budget(self):
        client = CountingClient()
        gate = _gate(client)
        gate.check_order(_order())
        assert len(client.calls) <= MAX_ROUND_TRIPS_PER_ORDER, (
            f"one order made {len(client.calls)} round trips "
            f"({client.calls}); the order-path budget is "
            f"{MAX_ROUND_TRIPS_PER_ORDER}"
        )

    def test_reduce_only_costs_at_most_the_budget(self):
        client = CountingClient()
        gate = _gate(client)
        gate.check_order(_order(reduce_only=True))
        assert len(client.calls) <= MAX_ROUND_TRIPS_PER_ORDER, (
            f"a reduce-only close made {len(client.calls)} round trips "
            f"({client.calls}); it cannot open risk, so paying the full "
            f"aggregate-refresh tax to find that out is worth auditing"
        )

    def test_the_refresh_is_per_order_not_per_process(self):
        """Two orders, two refreshes -- and not one, and not three.

        Both failure directions matter. Caching forever would let the
        aggregate caps run on a stale account, which is the exact bug
        the position source was added to fix; refreshing per leg would
        silently multiply order-path latency.
        """
        client = CountingClient()
        gate = _gate(client)
        for _ in range(2):
            gate.check_order(_order())
        position_calls = [c for c in client.calls
                          if c == POSITION_READ_PATH]
        assert len(position_calls) == 2, (
            f"two orders made {len(position_calls)} position reads "
            f"({client.calls}); expected exactly one per order"
        )

    def test_no_other_endpoint_is_read_on_the_order_path(self):
        """Only POSITION_READ_PATH may be fetched per order.

        A wallet read per order would double the tax and re-introduce
        the latency the position source already costs.
        """
        client = CountingClient()
        gate = _gate(client)
        gate.check_order(_order())
        unexpected = sorted(set(client.calls) - {POSITION_READ_PATH})
        assert not unexpected, (
            f"the order path also reads {unexpected}; each is an extra "
            f"round trip on the hot path"
        )