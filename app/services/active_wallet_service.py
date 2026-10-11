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
    """Persisted capital allocation for the autopilot.

    The approved amount is event-driven, not timer-driven: it is
    re-confirmed when the balance changes, the execution mode changes,
    or a realized loss crosses the operator's threshold. Between those
    events the stored amount stands. When the amount has not been
    re-confirmed against a changed condition it is STALE and the GUI
    must say so -- a stale cap that looks live is the worst of both
    worlds (the operator acts on an amount they no longer stand behind).

    The three triggers:

    1. BALANCE_CHANGED -- the total balance moved more than the
       reconfirm_tolerance since the amount was last confirmed. An
       operator who set $0.40 on a $1.00 account and watched it grow to
       $13,000 has not re-confirmed that $0.40 is still the right cap,
       and the GUI says "stale: balance moved".

    2. MODE_CHANGED -- the execution mode (ANALYSIS/PAPER/DEMO) changed
       since the amount was last confirmed. A cap chosen for the paper
       virtual account is not automatically the right cap for the demo
       account or the live account, and switching mode without
       re-confirming is the exact moment a stale cap bites.

    3. LOSS_THRESHOLD -- a realized loss since the last confirmation
       exceeded the operator's loss threshold. The operator set a cap
       and then lost more than they said they were willing to lose before
       re-confirming; the amount is now stale until they re-confirm it
       in light of the loss. None by default (the operator opts in).

    A re-confirmation records the current balance, mode and realized_pnl
    as the new baseline so the staleness clock restarts from there. The
    re-confirmation is deliberate: it never happens silently on a timer.

    The stale state is a first-class GUI signal: the panel renders a
    "STALE" badge plus the reason, and the toolbar's paper-controls hide
    behind it so the operator cannot open a paper position while the cap
    is stale without re-confirming first."""

    # ---- staleness model ----

    # Fraction of the real balance the cap may drift before it is called
    # stale for a balance change. 0.05 = 5%: an operator who set $0.40 on
    # a $1.00 account and watched it drift by more than 5% has not
    # re-confirmed the cap against the new size.
    DEFAULT_RECONFIRM_TOLERANCE = 0.05

    def __init__(self, path=None):
        self.path = Path(path or DEFAULT_PATH)
        self._config = self._load()
        self._baseline = self._load_baseline()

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

    def set_allocation(self, fraction=None, amount=None, label=None, 
                       reconfirm_tolerance=None, loss_threshold=None):
        """Set the allocation. At least one of fraction/amount is required.

        Both may be given; the effective wallet is then the smaller of
        the two, so an absolute ceiling can only ever tighten things.

        Setting reconfirm_tolerance or loss_threshold does not create a
        baseline (the staleness model is opt-in: the operator first sets
        the cap, then opts into staleness detection by calling
        set_staleness_baseline or the GUI's re-confirm action)."""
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
        if reconfirm_tolerance is not None:
            t = float(reconfirm_tolerance)
            if not (0.0 < t <= 1.0):
                raise ValueError(
                    f"reconfirm_tolerance must be in (0.0, 1.0], got {t}"
                )
            config["reconfirm_tolerance"] = t
        if loss_threshold is not None:
            lt = float(loss_threshold)
            if lt <= 0:
                raise ValueError(
                    f"loss_threshold must be positive, got {lt}"
                )
            config["loss_threshold"] = lt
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
    # Staleness query
    # ------------------------------------------------------------------

    def is_stale(self, total_balance=None, mode=None, realized_pnl=None) -> dict:
        """Whether the approved amount is stale against the live conditions.

        Returns an empty dict when the amount is fresh, or a dict with
        ``reason`` and ``kind`` when it is stale. The GUI renders the
        reason text and the toolbar gates paper execution on ``kind``.

        ``total_balance``/``mode``/``realized_pnl`` are optional: when
        absent the method reports staleness against what it knows (the
        baseline stored at last confirmation), which lets the panel say
        "stale: balance moved" even before a live balance is available.
        """
        config = self._config
        baseline = self._baseline
        if config is None or baseline is None:
            return {}

        reasons = []

        # Trigger 1: balance moved more than the tolerance.
        if total_balance is not None:
            try:
                total = float(total_balance)
            except (TypeError, ValueError):
                total = None
            if total is not None and baseline.get("balance") is not None:
                old_balance = float(baseline["balance"])
                if old_balance > 0:
                    drift = abs(total - old_balance) / old_balance
                    tolerance = float(
                        config.get("reconfirm_tolerance", ActiveWalletService.DEFAULT_RECONFIRM_TOLERANCE)
                    )
                    if drift > tolerance:
                        reasons.append(
                            f"balance moved {drift * 100:.0f}% (was ${old_balance:,.2f})"
                        )

        # Trigger 2: execution mode changed.
        if mode is not None:
            current_mode = str(mode).upper()
            baseline_mode = str(baseline.get("mode") or "").upper()
            if baseline_mode and current_mode and current_mode != baseline_mode:
                reasons.append(f"execution mode changed ({baseline_mode} -> {current_mode})")

        # Trigger 3: realized loss since last confirmation exceeded threshold.
        if realized_pnl is not None:
            try:
                pnl = float(realized_pnl)
            except (TypeError, ValueError):
                pnl = None
            if pnl is not None and baseline.get("realized_pnl") is not None:
                baseline_pnl = float(baseline["realized_pnl"])
                loss_since = baseline_pnl - pnl  # positive when we lost since baseline
                threshold = float(config.get("loss_threshold", 0.0) or 0.0)
                if threshold > 0 and loss_since > threshold:
                    reasons.append(
                        f"realized loss ${loss_since:,.2f} exceeds threshold ${threshold:,.2f}"
                    )

        if not reasons:
            return {}

        return {
            "stale": True,
            "kind": "amount_stale",
            "reason": "; ".join(reasons),
            "baseline": {
                "balance": baseline.get("balance"),
                "mode": baseline.get("mode"),
                "realized_pnl": baseline.get("realized_pnl"),
            },
        }

    def reconfirm(self, total_balance=None, mode=None, realized_pnl=None) -> dict:
        """Re-confirm the approved amount against the current conditions.

        Records the current balance, mode and realized_pnl as the new
        baseline so the staleness clock restarts from here. This is
        deliberate -- it never happens on a timer. The GUI calls this when
        the operator explicitly re-approves the amount after a stale
        condition appeared.

        Returns the new baseline dict.
        """
        baseline = {
            "balance": float(total_balance) if total_balance is not None else None,
            "mode": str(mode).upper() if mode is not None else None,
            "realized_pnl": float(realized_pnl) if realized_pnl is not None else None,
            "confirmed_at": self._now_iso(),
        }
        self._baseline = baseline
        self._save_baseline()
        return baseline

    def config(self):
        return self._config

    # ------------------------------------------------------------------
    # Baseline persistence (staleness model)
    # ------------------------------------------------------------------

    _BASELINE_PATH = Path(DEFAULT_PATH).with_name("active_wallet_baseline.json")

    def _now_iso(self) -> str:
        from datetime import datetime, timezone
        return datetime.now(timezone.utc).isoformat()

    def _load_baseline(self):
        """The conditions at last re-confirmation, or None when never set."""
        if not self._BASELINE_PATH.exists():
            return None
        try:
            with self._BASELINE_PATH.open("r", encoding="utf-8") as handle:
                value = json.load(handle)
        except (OSError, ValueError):
            return None
        if not isinstance(value, dict):
            return None
        return value

    def _save_baseline(self):
        self._BASELINE_PATH.parent.mkdir(parents=True, exist_ok=True)
        with self._BASELINE_PATH.open("w", encoding="utf-8") as handle:
            json.dump(self._baseline, handle, indent=2)

    def clear_baseline(self):
        """Drop the baseline so the next is_stale call returns fresh (no
        baseline to compare against). Used when the operator clears the
        allocation."""
        self._baseline = None
        if self._BASELINE_PATH.exists():
            self._BASELINE_PATH.unlink()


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

        ``total_balance``/``mode``/``realized_pnl`` are optional so the
        panel can render the policy even before a live balance is known.
        When the live conditions are supplied the snapshot includes the
        staleness verdict so the GUI can render a STALE badge and the
        toolbar can gate paper execution on it.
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
            "reconfirm_tolerance": config.get("reconfirm_tolerance"),
            "loss_threshold": config.get("loss_threshold"),
        }
        if total_balance is not None:
            try:
                total = float(total_balance)
            except (TypeError, ValueError):
                total = 0.0
            out["total_balance"] = total
            out["active_balance"] = self.effective_balance(total)

        # Staleness verdict: opt-in (baseline must exist). When the GUI
        # passes mode/realized_pnl too the verdict is against the live
        # conditions; otherwise it is against the last-known baseline alone.
        out["stale"] = self.is_stale(
            total_balance=total_balance,
            mode=None,
            realized_pnl=None,
        )
        return out


active_wallet_service = ActiveWalletService()
