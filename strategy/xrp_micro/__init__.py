"""XRP MICRO -- one symbol, one mode (2026-11-04).

XRPUSD only, MICRO mode only. The package exists separately from
``strategy/xrp_swing`` because the two books answer different questions:
the swing book asks "is this a good trade", the micro book asks "can this
book afford the fee often enough to matter". Sharing a package would let
the geometry drift between them and make the comparison meaningless.
"""

from strategy.xrp_micro.micro_reversion import XRPMicroReversion

__all__ = ["XRPMicroReversion"]
