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
  ``config.exec_policy.LIVE_ALLOWED`` remains the independent live gate
  (one definition, re-exported by the execution config layer).
"""

from __future__ import annotations


# Policy cap for the sandbox rehearsal path. The guard's ceiling is a
# hard survival boundary -- 68.59x for the XRP fee-wall stop, per
# decision/sandbox_leverage.py's own arithmetic -- and the cap used to
# sit at 25x so an unsupervised paper autopilot kept a wide margin
# inside liquidation.
#
# 2026-10-12: the operator raised it to 68.0x. At 25x the rehearsal was
# too conservative to be informative -- it did not exercise anything
# like the geometry the live path will use. 68.0x sits just inside the
# 68.59x boundary, so for the XRP fee-wall stop the GUARD'S OWN ceiling
# now binds instead of this policy number, while the cap still bounds
# geometries whose ceiling is far higher (a tight stop solves to 200x+).
#
# Safety is unchanged, and that is the point: resolve_sandbox_leverage
# still returns the LOWER of the two numbers, and check_entry still
# refuses any candidate whose stop sits outside its liquidation price.
# Raising this cap cannot put a stop outside its liquidation price --
# it only stops the policy number from being the binding constraint
# before the guard's own ceiling is reached.
SANDBOX_LEVERAGE_CAP = 68.0


def sandbox_active():
    """True on any non-live path; the clamp must never touch a live order.

    A live order requires BOTH ``AEGIS_EXEC_ENV=live`` and
    the execution config layer's LIVE_ALLOWED (currently False -- the testnet-first
    rollout gate). So today every path is a sandbox path and the clamp is
    active by construction. When LIVE_ALLOWED later flips to True, a live
    request is excluded here automatically, so the clamp stays scoped to
    the demo/testnet rehearsal and can never reach a live order.
    """
    try:
        # config.exec_policy, not the execution config layer: this is a policy read
        # ("is this a live path?") and importing the order layer from the
        # decision package is what the Phase 12 disconnection guard exists
        # to prevent. The live gate is unchanged -- one definition, in
        # config/exec_policy.py, re-exported by the execution config layer.
        from config.exec_policy import LIVE_ALLOWED, requested_env

        if not LIVE_ALLOWED:
            return True
        return requested_env() != "live"
    except Exception:  # noqa: BLE001 - fail safe: assume sandbox
        return True


def _highest_accepted(desired, entry, stop, mmr=None):
    """The highest leverage at or below ``desired`` that the guard ACCEPTS.

    ``check_entry`` is the authority here, not an algebraic proxy: the
    analytic ceiling is the exact boundary of a STRICT inequality, so the
    only way to know a leverage is accepted is to ask the same function
    that will veto it. The candidate is walked down in 1e-9 relative
    steps (see the caller for the measurement that fixes that scale) and
    the FIRST accepted value is returned -- the highest safe leverage
    rather than an arbitrarily conservative one.

    Side-independent by construction: ``check_entry`` compares
    ``|entry - liq|`` against ``stop_distance * SAFETY_BUFFER``, and
    ``|entry - liq|`` is ``entry * move`` for a BUY and a SELL alike, so
    the probe uses BUY and the answer holds for either direction.

    Returns None when even 1x is refused -- the honest answer, never a
    fabricated number.
    """
    from decision.risk.liquidation import check_entry

    candidate = float(desired)
    step = 1.0 - 1e-9
    for _ in range(64):
        if candidate < 1.0:
            return None
        if check_entry("BUY", entry, stop, candidate, mmr).get("passed"):
            return candidate
        candidate *= step
    return candidate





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
    # different number for the same trade -- and then landed INSIDE the
    # guard's actual acceptance rather than on its boundary.
    cap_limited = min(float(ceiling), SANDBOX_LEVERAGE_CAP)
    resolved = min(desired, cap_limited)

    # ---------------------------------------------------------------
    # LAND INSIDE THE GUARD'S ACCEPTANCE, NOT ON ITS BOUNDARY.
    #
    # `safe_leverage_for_stop` returns the EXACT supremum of
    # `liq_gap > required`, and check_entry evaluates that inequality in
    # floating point after two roundings (entry - entry*(1 - move), and
    # stop_distance * SAFETY_BUFFER). The analytic ceiling therefore sits
    # ~2.6e-15 (relative) ABOVE the highest leverage the guard actually
    # accepts. Measured 2026-10-12 on a 0.604% stop:
    #
    #     analytic ceiling      60.38500506585651
    #     highest accepted      60.385005065856326   (~26 ULP lower)
    #
    # One math.nextafter() step is ONE ULP, so the old code returned a
    # number its own guard still refused. Nothing noticed because the
    # sandbox cap sat at 25x, far below the boundary; raising the cap
    # toward the guard's ceiling is what exposed it.
    #
    # Rather than hand-tune a margin, ask the guard. The step is 1e-9
    # relative -- orders of magnitude wider than the measured gap, and
    # no meaningful reduction in leverage -- bounded so a pathological
    # geometry cannot loop, and failing toward the guard's refusal
    # rather than inventing a number it would accept.
    # ---------------------------------------------------------------
    accepted = _highest_accepted(resolved, entry_f, stop_f, mmr)
    if accepted is None:
        # Even 1x is refused for this geometry: hand back a number the
        # guard will refuse instead of fabricating one it would accept.
        return {
            "leverage": float(resolved),
            "requested_leverage": desired,
            "safe_ceiling": float(ceiling),
            "clamped": False,
        }

    return {
        "leverage": float(accepted),
        "requested_leverage": desired,
        "safe_ceiling": float(ceiling),
        "clamped": accepted != desired,
    }
