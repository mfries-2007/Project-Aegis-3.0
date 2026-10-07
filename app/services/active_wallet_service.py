"""Active wallet — the slice of real balance the autopilot may trade with.

The autopilot is unsupervised by design: the operator's job is overseeing
finance, not clicking entries. That makes "it can size against the whole
account" an unacceptable default. This service holds an operator-set
allocation and returns the amount the trading path is allowed to treat as
its balance:

    real balance $1.00, allocation 0.25  ->  active wallet $0.25

Two modes, and the SMALLER one always wins:

    - fraction: a share of the real balance (0 < f <= 1). Follows the
      account down, so a losing account shrinks its own risk.
    - amount:   an absolute ceiling. Does not grow when the account
      grows; the operator raises it deliberately.

The default when nothing is configured is a conservative fraction
(DEFAULT_FRACTION = 0.25), NOT the whole balance. An unconfigured rail
must fail safe: the worst outcome of a missing config file is "trades
with a quarter of the account", never "trades the house".

Deliberately display-and-enforce only. Like the funding goal, this never
changes strategy logic or signal quality; it changes how much money the
engine is allowed to believe it has.
"""

from __future__ import annotations

import json
from pathlib import Path

# Where the allocation is persisted (same pattern as funding_goal.json).
DEFAULT_PATH = "data/active_wallet.json"

# The share of the real balance the autopilot may trade when the operator
# has not configured anything. A quarter is the operator's own example
# ("$1 in the account, allot $0.25 to the bot") and is safely under any
# sane risk tolerance.
DEFAULT_FRACTION = 0.25

# Never allow a fraction of exactly 0 (that would silently stop trading
# and look like a dead engine) or above 1 (that would hand the autopilot
# more than the account holds).
MIN_FRACTION = 0.01
MAX_FRACTION = 1.0


class ActiveWalletService:
    """Persisted capital allocation for the autopilot."""

    def __init__(self, path=None):
        self.path = Path(path or DEFAULT_PATH)
        self._config = self._load()

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def _load(self):
        if not self.path.exists():
            return None
        try:
            with self.path.open("r", encoding="utf-8") as handle:
                value = json.load(handle)
        except (OSError, ValueError):
            # A damaged file must not become "trade everything". Fall back
            # to the safe default instead of propagating.
            return None
        if not isinstance(value, dict):
            return None
        return value

    def _save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("w", encoding="utf-8") as handle:
            json.dump(self._config, handle, indent=2)

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    def set_allocation(self, fraction=None, amount=None, label=None):
        """Set the allocation. At least one of fraction/amount is required.

        Both may be given; the effective wallet is then the smaller of
        the two, so an absolute ceiling can only ever tighten things.
        """
        config = {}
        if fraction is not None:
            fraction = float(fraction)
            if not (MIN_FRACTION <= fraction <= MAX_FRACTION):
                raise ValueError(
                    f"fraction must be in [{MIN_FRACTION}, {MAX_FRACTION}]"
                )
            config["fraction"] = fraction
        if amount is not None:
            amount = float(amount)
            if amount <= 0:
                raise ValueError("amount must be greater than zero")
            config["amount"] = amount
        if not config:
            raise ValueError("set_allocation needs a fraction and/or an amount")
        if label is not None:
            config["label"] = str(label).strip() or "Active wallet"
        self._config = config
        self._save()
        return self._config

    def clear(self):
        """Remove the allocation so the safe default applies again."""
        self._config = None
        if self.path.exists():
            self.path.unlink()

    def config(self):
        return self._config

    # ------------------------------------------------------------------
    # The number the trading path uses
    # ------------------------------------------------------------------

    def effective_balance(self, total_balance):
        """The balance the autopilot may size against.

        Never negative, never above the real balance, never zero-because-
        of-config. A missing or unreadable config yields
        ``total * DEFAULT_FRACTION``.
        """
        try:
            total = float(total_balance)
        except (TypeError, ValueError):
            return 0.0
        if total <= 0:
            return 0.0

        config = self._config or {}
        raw_fraction = config.get("fraction")
        raw_amount = config.get("amount")

        candidates = []

        # The safe default fills a VACUUM only. An explicitly configured
        # amount must not ALSO be capped by a fraction the operator never
        # chose -- `set_allocation(amount=0.25)` on a $1 account means
        # $0.25, not min($0.25, $0.25-from-a-default).
        if raw_fraction is not None or raw_amount is None:
            try:
                fraction = float(
                    raw_fraction if raw_fraction is not None
                    else DEFAULT_FRACTION
                )
            except (TypeError, ValueError):
                fraction = DEFAULT_FRACTION
            fraction = min(max(fraction, 0.0), MAX_FRACTION)
            candidates.append(total * fraction)

        if raw_amount is not None:
            try:
                candidates.append(float(raw_amount))
            except (TypeError, ValueError):
                pass

        allocated = min(candidates) if candidates else total * DEFAULT_FRACTION
        # Never above the real balance, never negative. This is the last
        # line of defence and applies to every branch above.
        return max(0.0, min(allocated, total))

    def snapshot(self, total_balance=None):
        """Human-readable state for the terminal / GUI.

        ``total_balance`` is optional so the panel can render the policy
        even before a live balance is known.
        """
        config = self._config or {}
        # None -- NOT the default -- when only an absolute amount is
        # set. Reporting 0.25 here would tell the GUI the cap is "25%
        # of balance" while effective_balance() is in fact applying
        # the amount alone. The display must state the rule that is
        # actually in force, or the operator cannot audit the rail.
        fraction = config.get("fraction")
        out = {
            "configured": self._config is not None,
            "fraction": fraction,
            "amount": config.get("amount"),
            "label": config.get("label", "ACTIVE WALLET"),
        }
        if total_balance is not None:
            try:
                total = float(total_balance)
            except (TypeError, ValueError):
                total = 0.0
            out["total_balance"] = total
            out["active_balance"] = self.effective_balance(total)
        return out


active_wallet_service = ActiveWalletService()
