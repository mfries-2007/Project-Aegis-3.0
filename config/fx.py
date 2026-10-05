"""
INR/USD settlement FX -- the one number two layers both need.

WHY THIS IS ITS OWN MODULE (2026-10-04)
---------------------------------------
Delta Exchange India quotes prices in USD and SETTLES commission in
INR, so every realised-fee measurement is a division that needs an FX
rate (see ``execution/realised_fees.py``). That module also owns the
exchange fill/commission parsing, which makes it part of the EXECUTION
layer.

The terminal analytics panel needs the same FX state to explain why a
fee tier is or is not measurable -- "we measured the fees but could not
convert them" is a different operator problem from "no fills yet", and
the panel has to be able to tell them apart. Reaching that fact through
``execution.realised_fees`` would make a display-only service import the
execution layer, which ``tests/test_execution_safety.py::test_execution_layer_is_disconnected_from_trade_paths``
forbids on purpose: the execution layer must stay separable from
everything that is not a trade path, or the kill switch stops being a
clean boundary.

So the FX primitive lives HERE, in ``config`` -- the one layer that
every other layer is already allowed to depend on -- and
``execution/realised_fees.py`` re-exports it under its original names.
Nothing that already imports ``FX_ENV`` or ``inr_per_usd`` from
``execution.realised_fees`` breaks; the analytics panel simply stops
reaching through the execution boundary to get a number that has
nothing to do with placing orders.

THE CONTRACT, UNCHANGED
-----------------------
Moved, not redesigned:

* the env var name is still ``AEGIS_INR_PER_USD``;
* there is still NO default rate -- a guessed FX rate would silently
  manufacture a fee rate that looks measured;
* an unset, unparseable, zero or negative value still yields ``None``,
  never ``0.0``;
* it is still read on every call rather than cached at import, so a
  rate can be supplied without restarting the recorder or the panel.

Keeping this module free of any project import is the point: it must
stay cheap enough for a UI refresh to call on every frame, and safe
enough for the execution layer to depend on without creating a cycle.
"""

from __future__ import annotations

import os

# INR per 1 USD. Deliberately has no default: a defaulted FX rate would
# turn "we do not know" into a confident number, which is exactly the
# failure execution/realised_fees.py exists to prevent.
FX_ENV = "AEGIS_INR_PER_USD"


def inr_per_usd():
    """INR per USD from the environment, or None when unset/unusable.

    Read on every call (not cached at import) so a rate can be supplied
    without a restart. Returns None -- never 0.0 -- for unset, junk,
    zero and negative alike: 0.0 is a real FX rate and would make
    "unknown" indistinguishable from "the rupee is worth nothing".
    """
    try:
        rate = float(os.environ.get(FX_ENV, "") or "")
    except (TypeError, ValueError):
        return None
    return rate if rate > 0 else None