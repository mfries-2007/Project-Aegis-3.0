"""Ceiling-safe leverage for the sandbox autopilot.

WHY THIS MODULE EXISTS
----------------------
The entry-side liquidation guard (decision/trade_candidate.py) already
REFUSES a candidate whose stop sits outside its liquidation price. That
guard is a veto, and a veto only ever says "no": at the $0.40 active
wallet, DynamicLeverage returns the venue's 100x ceiling, the XRP fee
wall forces a stop of ~0.472% of price, and

    safe_leverage_for_stop(0.00472)  ->  68.59x

so 100x is refused at *every* valid, graded, confirmed XRP entry. The
autopilot then has nothing to open, because no layer ever picks a
leverage the stop can actually survive. This module closes that gap: it
takes the geometry a decision already computed and returns the HIGHEST
leverage whose liquidation price stays outside the stop, at or below a
sandbox cap, so the autopilot has a tradeable number instead of a
refusal.

THE ARITHMETIC
--------------
An isolated-margin perpetual liquidates (decision/risk/liquidation.py)
a distance ``entry * (1/L - MMR)`` from entry. The stop must sit inside
that, with the shared ``SAFETY_BUFFER`` (1.5x) margin, so the highest
survivable leverage is

    L_ceiling = 1 / (MMR + stop_fraction * SAFETY_BUFFER)

At MMR = 0.75% and a 0.472% stop that is 68.59x. The sandbox does not
want 68.59x on a tiny paper balance -- it wants a conservative,
reproducible number -- so the resolved leverage is

    min(account_leverage, L_ceiling, SANDBOX_LEVERAGE_CAP)

floored at 1x, and ``None`` when even 1x would liquidate inside the stop
(the honest "this geometry is untradeable" answer, not a number).

WHY A SEPARATE CAP
------------------
The guard's ceiling is a hard exchange-survival boundary; the sandbox
cap is a policy choice (paper account, unsupervised, tiny balance). They
are different quantities and are combined here, deliberately, in one
place, rather than re-deriving the buffer math at each call site.

------------------------------------------------------------------------
Back-compat shim: the resolver now lives in
``decision.execution.sandbox_leverage``.

Two modules that each derive the liquidation-safe ceiling are exactly the
"two copies of the buffer" failure the resolver's own docstring warns
about. This file is kept only so an existing ``decision.sandbox_leverage``
import keeps working; every symbol is re-exported from the single source
of truth, so there is one implementation of the buffer math and the cap.
"""

from __future__ import annotations

from decision.execution.sandbox_leverage import (
    SANDBOX_LEVERAGE_CAP,
    resolve_sandbox_leverage,
    sandbox_active,
)

__all__ = [
    "SANDBOX_LEVERAGE_CAP",
    "resolve_sandbox_leverage",
    "sandbox_active",
]
