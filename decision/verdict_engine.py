"""
Professional AI Verdict Engine

Final quality gate for AEGIS.

SCALP and SWING use different confirmation requirements.
"""

import os


def _conf_env(name):
    """Read an optional confidence floor override, or None.

    A malformed value must NOT silently admit everything: unparseable
    input keeps the coded default.
    """
    raw = os.environ.get(name, "").strip()
    if not raw:
        return None
    try:
        return float(raw)
    except ValueError:
        return None


class VerdictEngine:

    def calculate(
        self,
        confidence,
        probability,
        trade_quality,
        leverage,
        risk_score,
        market_state,
        trigger_confirmed=False,
        volume_confirmed=False,
        mtf_confirmed=False,
        mode="SCALP",
        reversion=False,
    ):

        mode = str(mode).upper()

        # Confirmation stamp: every verdict carries what was actually
        # confirmed, so downstream consumers (trade_candidate ->
        # automation payload) can distinguish "no entry yet" from
        # "entry hit but the tier held it". The 2026-09-27 accrual
        # analysis proved the second class is LIVE-INVISIBLE today:
        # 99 floor-passing ticks all died at this gate with the entry
        # already confirmed by price.
        confirmations = {
            "trigger": bool(trigger_confirmed),
            "volume": bool(volume_confirmed),
            "mtf": bool(mtf_confirmed),
        }

        # -------------------------------------------------
        # Probability Edge
        # -------------------------------------------------

        bull_probability = probability.get(
            "bull",
            0,
        )

        bear_probability = probability.get(
            "bear",
            0,
        )

        edge = max(
            bull_probability,
            bear_probability,
        )

        # -------------------------------------------------
        # HARD RISK BLOCK
        # -------------------------------------------------

        if risk_score >= 70:

            return {
                "verdict": "AVOID",
                "message": "Risk too high",
                "confirmations": confirmations,
            }

        # -------------------------------------------------
        # MARKET STATE BLOCK
        # -------------------------------------------------

        if market_state == "VOLATILE":

            return {
                "verdict": "WAIT",
                "message": "Market too volatile",
                "confirmations": confirmations,
            }

        # -------------------------------------------------
        # TRADE QUALITY
        # -------------------------------------------------

        quality = str(
            trade_quality or "F"
        ).upper()

        institutional_quality = (
            quality == "A+"
        )

        strong_quality = quality in (
            "A+",
            "A",
        )

        acceptable_quality = quality in (
            "A+",
            "A",
            "B",
        )

        # -------------------------------------------------
        # MODE-SPECIFIC CONFIRMATION
        # -------------------------------------------------

        if mode == "SCALP":

            execution_confirmed = (
                trigger_confirmed
                and (
                    volume_confirmed
                    or mtf_confirmed
                )
            )

            institutional_confidence = 88
            institutional_edge = 78

            conviction_confidence = 78
            conviction_edge = 70

            good_confidence = 70
            good_edge = 62

            watch_confidence = 55
            watch_edge = 55

        else:

            # Kept in lockstep with decision_engine's confirmation
            # authority -- this rule exists in two places and the
            # copies must agree, or a tier that says "confirmed" while
            # the authority rejects (or the reverse) leaks as a silent
            # WAIT. SWING stays on the strict triple-AND: D8 (2026-10-23)
            # tested two-of-three and the mtf-only population it
            # admitted ran -0.017R (n=17) while volume-confirmed trades
            # held +0.235R (n=52). D7 (2026-10-25) then dropped the
            # trigger on THIS cell (DOGE SWING) and was REFUTED by its
            # own registered rule (c): supply came (n 72 -> 240, freq
            # 2.81/day) but the admitted population ran gross-NEGATIVE
            # (-0.13R marginal, WR 29.2%, PF 0.903, DD 32.5%) -- the
            # volume+mtf positive prior does NOT transport here.
            # Trigger stays required permanently on SWING.
            execution_confirmed = (
                trigger_confirmed
                and volume_confirmed
                and mtf_confirmed
            )

            # Mean-reversion exception (2026-11-02): MTF alignment is
            # the trend's own claim, and a reversion entry fades that
            # trend -- requiring it rejects the family outright (0 of
            # 90 valid XRP reversion candidates had mtf confirmed).
            # Trigger + volume is the reversion confirmation; the
            # family's quality is the reversion score. Trend
            # strategies are unchanged.
            if reversion:
                execution_confirmed = (
                    trigger_confirmed and volume_confirmed
                )

            institutional_confidence = 90
            institutional_edge = 80

            conviction_confidence = 82
            conviction_edge = 72

            good_confidence = 75
            good_edge = 65

            watch_confidence = 60
            watch_edge = 60

            # -------------------------------------------------
            # RESEARCH KNOB (2026-11-01, XRP SWING frequency
            # campaign): the three SWING confidence floors are
            # the throttle between "candidate valid" (468 in 12d)
            # and "execute grade" (9). They are absolute numbers
            # in the code, so no registered round could ever
            # measure what one point of admission costs or buys.
            # AEGIS_SWING_*_CONF lowers (or raises) them for a
            # round; unset keeps 75/82/90 byte-identical, so no
            # frozen cell changes behaviour by accident.
            # -------------------------------------------------
            _gc = _conf_env("AEGIS_SWING_GOOD_CONF")
            if _gc is not None:
                good_confidence = _gc
            _cc = _conf_env("AEGIS_SWING_CONV_CONF")
            if _cc is not None:
                conviction_confidence = _cc
            _ic = _conf_env("AEGIS_SWING_INST_CONF")
            if _ic is not None:
                institutional_confidence = _ic

        # -------------------------------------------------
        # INSTITUTIONAL GRADE
        # -------------------------------------------------

        if (
            confidence >= institutional_confidence
            and edge >= institutional_edge
            and institutional_quality
            and risk_score < 40
        ):

            if execution_confirmed:

                return {
                    "verdict": "EXECUTE",
                    "message": (
                        "Institutional Grade "
                        + mode
                        + " Setup"
                    ),
                    "confirmations": confirmations,
                "confirmations": confirmations,
                }

            return {
                "verdict": "WATCH",
                "message":
                    "Institutional setup awaiting "
                    "execution confirmation",
                "confirmations": confirmations,
            }

        # -------------------------------------------------
        # HIGH CONVICTION
        # -------------------------------------------------

        if (
            confidence >= conviction_confidence
            and edge >= conviction_edge
            and strong_quality
            and risk_score < 40
        ):

            if execution_confirmed:

                return {
                    "verdict": "HIGH CONVICTION",
                    "message":
                        "High conviction "
                        + mode
                        + " setup confirmed",
                    "confirmations": confirmations,
                "confirmations": confirmations,
                }

            return {
                "verdict": "WATCH",
                "message":
                    "Strong setup awaiting "
                    "execution confirmation",
                "confirmations": confirmations,
            }

        # -------------------------------------------------
        # GOOD SETUP
        # -------------------------------------------------

        if (
            confidence >= good_confidence
            and edge >= good_edge
            and acceptable_quality
            and risk_score < 35
        ):

            if execution_confirmed:

                return {
                    "verdict": "GOOD",
                    "message":
                        "High quality "
                        + mode
                        + " setup confirmed",
                "confirmations": confirmations,
                }

            return {
                "verdict": "WATCH",
                "message":
                    "High quality setup awaiting confirmation",
                "confirmations": confirmations,
            }

        # -------------------------------------------------
        # WATCH
        # -------------------------------------------------

        if (
            confidence >= watch_confidence
            and edge >= watch_edge
        ):

            return {
                "verdict": "WATCH",
                "message":
                    mode
                    + " setup requires confirmation",
                "confirmations": confirmations,
            }

        # -------------------------------------------------
        # NO TRADE
        # -------------------------------------------------

        return {
            "verdict": "NO TRADE",
            "message": "Insufficient setup quality",
                "confirmations": confirmations,
        }