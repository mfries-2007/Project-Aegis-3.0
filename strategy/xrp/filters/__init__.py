"""XRP per-strategy filter modules.

Each strategy that graduates from the shared class gets its own module
here (donchian.py). Filters live per-symbol and per-strategy because a
confirmation filter is a bet made on one symbol's ledger; sharing it
across symbols would inherit a tune made on someone else's tape and
leave no audit trail for which symbol it came from.

Geometry stays on the shared class and is moulded per symbol by
config/strategy_config.py params. Filters are added here, each one a
named function with a docstring, so a gate can be removed or tuned by
name without reading the shared file.
"""
from __future__ import annotations