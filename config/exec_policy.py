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


def requested_env():
    """The AEGIS_EXEC_ENV value, lowercased; None when unset/empty."""
    value = os.environ.get("AEGIS_EXEC_ENV", "").strip().lower()
    return value or None


__all__ = ["LIVE_ALLOWED", "requested_env"]
