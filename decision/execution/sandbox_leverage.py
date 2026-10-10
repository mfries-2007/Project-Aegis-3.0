"""Sandbox/rehearsal leverage — resolve a leverage the entry veto accepts.

WHY THIS MODULE EXISTS
----------------------
At a sub-$25 account balance, ``decision.execution.dynamic_leverage``
returns the venue's ceiling (100x on XRPUSD) — that is its documented
behaviour, and it is correct for the *question it answers*: "what is the
most leverage this balance could carry?".

But the entry-side liquidation guard
(``decision.risk.liquidation.check_entry``, enforced as a HARD veto in
``decision.trade_candidate``) asks a different question: "does the stop
sit inside the liquidation price with the SAFETY_BUFFER?" At 100x the
liquidation distance is 1/100 - MMR ≈ 0.25%, while the XRP fee-wall stop
is pinned at 0.472% — so the guard refuses every 100x entry. The guard
is right to refuse; the risk model at 100x is broken, because the
exchange would close the position before the stop could ever fire.

The result is a standoff the numbers cannot resolve on their own: the
leverage solver says 100x, the guard says "never", and the candidate
dies downstream with ``liquidation_veto`` set. For the SANDBOX /
rehearsal path we do not want to loosen the guard (that is the one veto
that must stay hard). We want the leverage the solver picks to already
sit inside the ceiling the guard will accept.

That is what this module does: given the leverage a solver proposed and
the actual stop fraction of the candidate, return the LOWER of the two
— the proposed leverage clamped to the liquidation-safe ceiling. It is
one function, in one place, so the candidate engine, the decision
engine, and the demo order path cannot each resolve a different number
for the same trade (the "two copies of the buffer" failure this mirrors).

WHAT IT IS NOT
--------------
- It is NOT a risk-gate relaxation. The ceiling is the guard's own
  number (``safe_leverage_for_stop`` with the same ``SAFETY_BUFFER``),
  so a leverage returned here always passes ``check_entry``.
- It does NOT lower a confidence floor or otherwise manufacture trades.
  It only de-conflicts leverage vs. the guard on the sandbox path.
- Live behaviour is untouched: this is used by the demo/testnet path and
  by any caller that opts in. Nothing here can reach a live order, and
  ``execution.config.LIVE_ALLOWED`` remains the independent live gate.
"""

from __future__ import annotations

import math

# Policy cap for the sandbox rehearsal path (decision/sandbox_leverage.py
# documents the rationale): the guard's ceiling is a hard survival
# boundary (~68.59x for the XRP fee-wall stop), but a tiny paper balance
# under an unsupervised autopilot does not want to sit on that boundary.
# 25x keeps a wide margin inside liquidation while still making the trade
# real. It is combined with the guard's own ceiling inside
# resolve_sandbox_leverage, so the two numbers are resolved in ONE place.
SANDBOX_LEVERAGE_CAP = 25.0


def sandbox_active():
    """True on any non-live path; the clamp must never touch a live order.

    A live order requires BOTH ``AEGIS_EXEC_ENV=live`` and
    ``execution.config.LIVE_ALLOWED`` (currently False -- the testnet-first
    rollout gate). So today every path is a sandbox path and the clamp is
    active by construction. When LIVE_ALLOWED later flips to True, a live
    request is excluded here automatically, so the clamp stays scoped to
    the demo/testnet rehearsal and can never reach a live order.
    """
    try:
        from execution.config import LIVE_ALLOWED, requested_env

        if not LIVE_ALLOWED:
            return True
        return requested_env() != "live"
    except Exception:  # noqa: BLE001 - fail safe: assume sandbox
        return True


def resolve_sandbox_leverage(desired_leverage, entry, stop_loss, mmr=None):
    """Clamp ``desired_leverage`` to the liquidation-safe ceiling.

    Parameters
    ----------
    desired_leverage:
        The leverage a solver proposed (e.g. DynamicLeverage's
        account-balance result, 100x on a small wallet).
    entry, stop_loss:
        The candidate's geometry. The stop fraction is derived from
        these, so the ceiling is exactly the one ``check_entry`` uses.
    mmr:
        Optional maintenance-margin-rate override, forwarded to the
        liquidation solver so the ceiling and the guard never disagree
        about the MMR.

    Returns a dict so the reason for any change is greppable, not just
    the number::

        {
            "leverage":            <the leverage to actually use>,
            "requested_leverage":  <what was asked for>,
            "safe_ceiling":        <the guard's ceiling, or None>,
            "clamped":             <True when the ceiling lowered it>,
        }

    When ``entry``/``stop_loss`` are missing or unparseable, or when the
    ceiling cannot be computed, the desired leverage is returned
    unchanged with ``clamped=False`` — this function never invents a
    number, it only ever lowers a leverage the guard would refuse.
    """
    try:
        desired = float(desired_leverage)
    except (TypeError, ValueError):
        desired = None

    if desired is None:
        return {
            "leverage": desired_leverage,
            "requested_leverage": desired_leverage,
            "safe_ceiling": None,
            "clamped": False,
        }

    try:
        entry_f = float(entry)
        stop_f = float(stop_loss)
    except (TypeError, ValueError):
        return {
            "leverage": desired,
            "requested_leverage": desired,
            "safe_ceiling": None,
            "clamped": False,
        }

    if entry_f <= 0:
        return {
            "leverage": desired,
            "requested_leverage": desired,
            "safe_ceiling": None,
            "clamped": False,
        }

    from decision.risk.liquidation import safe_leverage_for_stop

    stop_fraction = abs(entry_f - stop_f) / entry_f
    ceiling = safe_leverage_for_stop(stop_fraction, mmr)

    # No solvable ceiling means even 1x is unsafe at this stop; do not
    # fabricate a leverage — leave the guard to refuse it.
    if ceiling is None:
        return {
            "leverage": desired,
            "requested_leverage": desired,
            "safe_ceiling": None,
            "clamped": False,
        }

    # The sandbox number is the LOWER of the guard's hard ceiling and the
    # policy cap -- resolved in ONE place, so the decision engine, the
    # candidate engine and the demo order path cannot each pick a
    # different number for the same trade.
    cap_limited = min(float(ceiling), SANDBOX_LEVERAGE_CAP)

    if desired <= cap_limited and desired < ceiling:
        # The solver's leverage already sits strictly inside the guard's
        # boundary and under the cap; leave it untouched.
        return {
            "leverage": desired,
            "requested_leverage": desired,
            "safe_ceiling": float(ceiling),
            "clamped": False,
        }

    # Step just INSIDE the boundary. check_entry's veto is strict
    # (liq_gap > required), so returning the exact ceiling fails by a
    # rounding hair and the candidate is vetoed anyway -- the very bug
    # this module exists to end. nextafter() keeps the resolved leverage
    # as high as representable while staying strictly below the ceiling,
    # using the same floats check_entry will use, so the two agree.
    resolved = min(desired, cap_limited)
    if resolved >= ceiling:
        resolved = math.nextafter(float(ceiling), 0.0)
    return {
        "leverage": float(resolved),
        "requested_leverage": desired,
        "safe_ceiling": float(ceiling),
        "clamped": True,
    }
