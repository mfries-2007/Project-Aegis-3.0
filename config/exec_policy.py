"""Execution POLICY facts that are safe for every layer to read.

WHY THIS MODULE EXISTS
----------------------
``execution.config`` owns two very different kinds of thing:

1. **Policy** — "is live trading allowed at all?", "which environment was
   requested?" These are read-only questions. Answering them touches no
   network, no credentials, and sends no orders.
2. **Machinery** — :class:`ExecutionEnvironment`, credential resolution,
   and the base URLs that an order is actually POSTed to.

The Phase 12 disconnection guard
(``tests/test_execution_safety.py::test_execution_layer_is_disconnected_from_trade_paths``)
forbids the *trade* packages — ``strategy``, ``decision``, ``paper_trading``,
``app``, ``learning``, ``backtesting`` — from importing ``execution.*`` at
all. That is the right default: it is what guarantees a decision can never
reach an order by accident.

But some genuinely non-executing code has a legitimate need for kind (1):
the decision engine must refuse to sandbox-clamp a live path, and the
health/analytics reports must *display* whether live is hard-blocked. Those
are policy reads, not order paths. Before this module the only way to ask
was to import ``execution.config`` — i.e. to violate the guard — so both
call sites had been written as indented, exception-swallowing function-body
imports that still tripped it.

Splitting the policy out breaks that bind:

- ``config`` is a leaf both layers may import, so the guard keeps its teeth
  for everything that actually sends an order.
- ``execution.config`` re-exports these names, so every existing
  ``from execution.config import LIVE_ALLOWED`` caller keeps working and
  the live gate still has exactly one definition.

WHAT MUST NOT MOVE HERE
-----------------------
Anything that resolves credentials, builds a base URL, or touches the
network. Those stay in ``execution.config`` on purpose; moving them here
would hand the decision layer a path to a live order, which is the exact
failure the guard exists to prevent.
"""

import os

# Phases.md gate: testnet first. This constant documents intent and is
# read by tests; the safety gate below enforces it operationally.
LIVE_ALLOWED = False

# THE REAL-MONEY UNIVERSE (operator decision, 2026-10-14).
#
# Initial live farming is XRPUSD + DOGEUSD. The other four symbols in
# config.constants.DEFAULT_SYMBOLS stay in the scanner's rotation so they
# keep accruing evidence -- deciding to trade two of them for real is not
# a reason to stop measuring the rest -- but they are not authorised for
# real orders. Enforced in execution/risk_gate.py, keyed off LIVE_ALLOWED,
# so it arms itself when live opens instead of depending on a caller
# remembering to pass it.
#
# A whitelist, not a blacklist: anything not on it, including an empty or
# unparseable symbol, is refused.
LIVE_SYMBOL_ALLOWLIST = ("XRPUSD", "DOGEUSD")


def live_symbol_allowed(symbol) -> bool:
    """Whether a REAL order may be placed on `symbol` at all.

    Exact venue product ids only, upper-cased: "XRP" is not "XRPUSD" and
    is refused. That direction is deliberate -- an unnormalised symbol has
    to fail closed rather than be guessed into an authorised one.
    """
    return str(symbol or "").strip().upper() in LIVE_SYMBOL_ALLOWLIST


def requested_env():
    """The AEGIS_EXEC_ENV value, lowercased; None when unset/empty."""
    value = os.environ.get("AEGIS_EXEC_ENV", "").strip().lower()
    return value or None


__all__ = [
    "LIVE_ALLOWED",
    "LIVE_SYMBOL_ALLOWLIST",
    "live_symbol_allowed",
    "requested_env",
]
