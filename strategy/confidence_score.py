"""Auditable confidence scoring — every point attributable to a component.

Why this exists
---------------
Confidence was an opaque integer assembled inside `evaluate()` and thrown
away. `45 + 18 + 15 + 7` became the single number 85, and once it left
the strategy nobody could say WHY it was 85, which component carried the
signal, or whether the component that separated the winners from the
losers was even present.

That opacity is why recalibration has been guesswork. The floors in
`config/strategy_config.py` were tuned against the TOTALS ("the scorer
reaches 85, set the floor at 75") while the thing being judged is the
DECISION to trade. Recalibrating totals blind is the easiest way to
manufacture more trades without adding any information — the score would
move, nothing else would.

This module makes the composition part of the result contract:

    score = ConfidenceScore("Donchian Breakout", base=45, base_label="breakout")
    if aligned:
        score.add(18, "regime_aligned")
    if adx >= 30:
        score.add(7, "adx_strong")
    return self._valid(side, score.total, score.reason(),
                       **score.as_extra())

`as_extra()` returns `confidence_parts` (label -> points) and
`confidence_terminal` (the untruncated arithmetic sum before clamping),
which travel through `make_result`'s **extra passthrough into the
engine's normalized result. `decision/confidence_trace.py` then reads
them per fired signal.

Deliberate non-goals
--------------------
- It does NOT change any total. Same components, same arithmetic, same
  clamped integer. A refactor that moved a number would be
  indistinguishable from a recalibration, and only one of those is safe
  to ship without evidence.
- It does NOT add components. A strategy that has no honest reason to
  score itself higher keeps its current ceiling; the point is to make
  the existing ceiling legible, then measure it.
"""

from __future__ import annotations


class ConfidenceScore:
    """Accumulate a confidence total while recording each contribution.

    Kept deliberately dumb: an ordered list of (label, points) pairs. No
    weights, no normalisation, no hidden state. Whatever the strategy
    adds is exactly what the audit trail shows.
    """

    __slots__ = ("_parts", "_order", "_reason_bits")

    def __init__(self, base=0, base_label="base"):
        self._parts = {}
        self._order = []
        self._reason_bits = []
        if base:
            self.add(base, base_label)
        else:
            self._order.append(base_label)
            self._parts[base_label] = 0

    def add(self, points, label, reason=None):
        """Credit POSITIVE `points` to `label`.

        Zero and negative values are ignored: a component that did not
        fire must not be able to SUBTRACT, because the arithmetic is
        `sum(parts)` and a silent negative from a dead branch would make
        the audit trail disagree with the total.

        For a genuine deduction use `penalty()`.
        """
        if points is None or points <= 0:
            return self
        return self._apply(int(points), label, reason)

    def penalty(self, points, label, reason=None):
        """Record a DEDUCTION against `label`.

        Six strategies in this roster score by subtraction as well as
        addition (`breakout`, `choch`, `fvg`, `order_block`, `pullback`,
        `range` — e.g. `confidence -= 5` when the zone is weak). Those
        deductions are information: they are why a structurally valid
        setup is ranked below another identical setup, and hiding them
        would make the audit trail claim a strategy scored higher than it
        did. So they are recorded as negative components and DO count
        toward the total.

        Passing a positive value here is a programming error and raises,
        rather than silently inverting the sign — `add` already covers
        that direction, and two ways to add points is how a score drifts.
        """
        if points is None:
            return self
        value = int(points)
        if value > 0:
            raise ValueError(
                f"penalty({value}, {label!r}) is positive; use add() "
                f"for credits so the component's sign means one thing"
            )
        if value == 0:
            return self
        return self._apply(value, label, reason)

    def _apply(self, value, label, reason):
        if label not in self._parts:
            self._order.append(label)
            self._parts[label] = 0
        self._parts[label] += value
        if reason:
            self._reason_bits.append(reason)
        return self

    @property
    def parts(self):
        """Ordered {label: points} — insertion order is scoring order."""
        return {label: self._parts[label] for label in self._order}

    @property
    def total(self):
        """Unclamped sum of every component."""
        return sum(self._parts.values())

    def reason(self, separator=", "):
        """The human-readable component list, in scoring order."""
        return separator.join(self._reason_bits)

    def as_extra(self):
        """The dict to splat into `make_result`/`_valid`.

        `confidence_bonus` is everything above the base, so it can be
        negative for a strategy whose penalties outweigh its bonuses —
        which is exactly the case worth seeing at a glance.
        """
        base = self._parts.get(self._order[0] if self._order else "base", 0)
        return {
            "confidence_parts": self.parts,
            "confidence_terminal": self.total,
            "confidence_base": base,
            "confidence_bonus": self.total - base,
        }


def parts_of(result):
    """Read a component breakdown out of a strategy result, if present.

    Returns {} for strategies not yet retrofitted, so callers can treat
    "no breakdown" as a normal state rather than an error.
    """
    parts = result.get("confidence_parts")
    return dict(parts) if isinstance(parts, dict) else {}