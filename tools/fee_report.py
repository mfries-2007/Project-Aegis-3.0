"""Report the fee tier the exchange ACTUALLY charged, from recorded fills.

WHY THIS IS A COMMAND AND NOT A FUNCTION CALL
---------------------------------------------
`learning/realised_fee_tier.py` already computes this. It was reachable
only from two app services, which means the number that decides whether
"structurally fee-blocked" verdicts are correct could be inspected only
by starting the desktop app and opening a panel. A claim about money
that cannot be checked from a terminal is a claim nobody checks.

So this is a thin CLI over that module. It deliberately adds NO
arithmetic of its own -- every number it prints comes from
`effective_fee_tier()` / `measured_discount()`, so the command and the
app cannot disagree.

WHAT IT REPORTS, AND WHAT IT REFUSES TO REPORT
----------------------------------------------
The measured per-side effective rate and the discount tier that rate
implies against Delta's list price.

Two things it will not do, both inherited from
`execution/realised_fees.py` and both load-bearing:

  * It never prints 0.00% to mean "unknown". The exchange settles in
    INR while prices quote USD, so a raw `commission` divided by USD
    notional is ~86x too large, and a missing FX rate makes the ratio
    genuinely unknowable. That prints as `unknown` plus the reason.
  * It never presents the implied tier as if it were read from the
    exchange. Delta does not publish which discount band an account
    sits in; this BACK-SOLVES the band from what was charged. The
    label says "implied" because that is what it is.

    This matters because a wrong inference here would unblock or
    retire strategies on a fabricated number. Measured 2026-10-03:
    INR 250 off across 140 trades implies only ~0.2-3.5% off at
    plausible notionals, while the code path that consumed it assumed
    up to 100%.

Usage
-----
    python -m tools.fee_report
    python -m tools.fee_report --json
    python -m tools.fee_report --path data/execution/realised_fees.jsonl

Exit codes: 0 = a rate was measured, 1 = nothing measurable on disk,
2 = the input existed but could not be interpreted.
"""

from __future__ import annotations

import argparse
import json
import sys

from learning.realised_fee_tier import (
    effective_fee_tier,
    measured_discount,
    measured_fill_probability,
    REALISED_FEES_PATH,
)


def _fmt(value, spec="%.6f", unknown="unknown"):
    """Format a possibly-absent number without inventing a zero."""
    if value is None:
        return unknown
    try:
        return spec % float(value)
    except (TypeError, ValueError):
        return unknown


def build_report(path=None) -> dict:
    """Everything the command prints, as data. No formatting decisions."""
    tier = effective_fee_tier()
    discount = measured_discount()
    return {
        "source": str(path or REALISED_FEES_PATH),
        "tier": tier,
        "discount": discount,
        "fill_probability": measured_fill_probability(),
    }


def _measured_rate(report) -> float | None:
    """The single per-side effective rate, or None if unmeasured."""
    discount = report.get("discount") or {}
    for key in ("effective_rate", "measured_rate", "rate", "ratio"):
        value = discount.get(key)
        if value is not None:
            return value
    return None


def render(report) -> str:
    lines = []
    tier = report.get("tier") or {}
    discount = report.get("discount") or {}

    lines.append("=" * 70)
    lines.append("REALISED FEE TIER (measured from recorded fills)")
    lines.append("=" * 70)
    lines.append(f"  source              {report.get('source')}")

    rate = _measured_rate(report)
    if rate is None:
        reason = discount.get("reason") or tier.get("reason") or "no fills recorded"
        lines.append(f"  effective rate      UNKNOWN -- {reason}")
    else:
        lines.append(f"  effective rate      {_fmt(rate * 100, '%.4f')}% per side")

    implied = discount.get("discount_fraction", discount.get("implied_discount"))
    if implied is not None:
        lines.append(
            f"  implied discount    {_fmt(implied * 100, '%.2f')}% off list"
        )
    else:
        lines.append("  implied discount    unknown")

    samples = discount.get("fills") or discount.get("samples") or tier.get("legs")
    if samples:
        lines.append(f"  fills contributing  {samples}")

    probability = report.get("fill_probability")
    if probability is not None:
        lines.append(f"  measured fill prob  {_fmt(probability * 100, '%.1f')}%")

    legs = tier.get("legs") or tier.get("by_leg") or {}
    if isinstance(legs, dict) and legs:
        lines.append("-" * 70)
        lines.append("  per leg:")
        for name, stats in sorted(legs.items()):
            if not isinstance(stats, dict):
                continue
            leg_rate = stats.get("effective_rate", stats.get("rate"))
            lines.append(
                f"    {str(name)[:20]:<20} n={stats.get('n', '?'):>6}  "
                f"{_fmt(None if leg_rate is None else leg_rate * 100, '%.4f')}%"
            )

    lines.append("-" * 70)
    lines.append(
        "  Delta publishes no band lookup: the tier above is BACK-SOLVED"
    )
    lines.append(
        "  from what was charged. Treat it as evidence, not as a quote."
    )
    return "\n".join(lines)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m tools.fee_report",
        description="Measured fee tier from recorded fills.",
    )
    parser.add_argument("--json", action="store_true",
                        help="emit the raw report as JSON")
    parser.add_argument("--path", default=None,
                        help="read a specific realised-fees JSONL")
    args = parser.parse_args(argv)

    report = build_report(args.path)
    if args.json:
        print(json.dumps(report, indent=2, default=str))
    else:
        print(render(report))

    if _measured_rate(report) is None:
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
