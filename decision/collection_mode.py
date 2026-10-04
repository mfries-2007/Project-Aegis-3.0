"""
Data-collection mode: take more trades so the model has more to learn from.

    AEGIS_COLLECTION_MODE=1

WHAT THIS IS FOR
----------------
The project's stated motto is to collect trade data so the AI can learn
to take decisions. That goal is not the same as maximising net P&L, and
the two actively disagree: every profitability gate in this engine is a
trade counter. The fee wall alone refuses candidates whose stop is
narrower than 0.472% of price, and the geometry clamp widens every stop
to at least 0.48% so the fee can be paid. Both gates exist to stop the
engine taking trades that cannot clear their own costs -- which is
exactly wrong when the trade is worth taking for its label rather than
its pnl.

So collection mode removes the ECONOMIC gates and keeps the rest:

    REMOVED   the fee wall (stop floor -> 0)
              the TP-distance floor (0.0045)
              the geometry clamp (min_stop_fraction -> 0.0)

    LOWERED   per-strategy confidence floors (-> 40, or
              AEGIS_COLLECTION_MIN_CONFIDENCE). Measured, this was the
              ONLY binding gate: confidences ran 34-51 against floors
              of 70-75, so relaxing the economics alone admitted zero.

    KEPT      roster enablement, regime alignment, the regime
              multiplier, the ML / evidence / decay dampeners, and a
              real (lower) confidence floor rather than none

That split is the whole design. The economic gates are the ones that
are wrong for this purpose: they encode "will this trade pay its fees",
which is not the question being asked. The confidence and regime gates
encode "does this setup look like anything", which is exactly the
question the labels are supposed to teach the model to answer. Removing
those too would not collect better data, it would collect noise the
model then has to spend capacity learning to ignore.

WHAT IS RELAXED IS NOT REMOVED
------------------------------
A collection-mode trade is still written to the ordinary trade store.
It is stamped, and the stamp is load-bearing rather than decorative --
see ISOLATION below. Relaxing a gate changes which trades get taken; it
must never change what the engine believes it learned.

ISOLATION (the part that matters)
---------------------------------
decision/regime_evidence.py (data/learning/evidence.json) and
decision/decay_gate.py (data/learning/decay_report.json) both dampen
live candidates using the outcomes of closed trades. Collection trades
are chosen specifically BECAUSE they ignore the economics, so feeding
them to those two consumers teaches the engine that exactly the trades
it should refuse are the trades worth taking. The feedback loop would
not merely dilute the signal, it would invert it.

The stamp is therefore honoured in learning/evidence.py and
learning/decay_monitor.py -- the single point each where closed trades
become a decision input. Filtering at the CONSUMER rather than at the
loader is deliberate: a loader-side filter can be bypassed by any new
caller, while a consumer-side filter cannot be forgotten without editing
the thing it protects.

Candidate labels are a different matter and go to a different place.
decision/research_hook.py already captures candidates at the geometry
seam before any gate runs, tagged with which rule refused them; that
corpus is the high-coverage half of the training set and belongs in
data/research/, not in the trade journal at all.

BACKTESTS ARE EXCLUDED
----------------------
A backtest already has its own fill and cost model
(backtesting/cost_model.py) and its own accounting. Relaxing economics
inside one would silently change every historical figure, and a history
that moves when you change a collection flag is not a history.
"""

from __future__ import annotations

import os

from core.paths import DATA_DIR

COLLECTION_MODE_ENV = "AEGIS_COLLECTION_MODE"

# Stamped onto every record the mode produces. The value is a string
# rather than a bool so a row is self-describing when read out of a
# jsonl file by eye, six months from now, by someone who does not know
# this module exists.
COLLECTION_TAG_FIELD = "collection_mode"
COLLECTION_TAG_VALUE = "data_collection"

# Traded collection goes here as well as (tagged) into the normal store,
# so the corpus is readable without a filter and survives a change to
# the tag convention.
COLLECTION_JOURNAL = DATA_DIR / "collection" / "collection_trades.jsonl"

_TRUTHY = {"1", "true", "yes", "on", "enable", "enabled"}

# Explicit "this is a normal trade" markers. Anything else that is
# non-empty is treated as collection -- see is_collection_record.
_FALSEY = {"0", "false", "no", "off", "none", "null", "normal", ""}


def active() -> bool:
    """
    True when collection mode is switched on for this process.

    Read from the environment on every call rather than cached at
    import, so it can be toggled without restarting the engine --
    the same choice config/instruments.py made for AEGIS_FEE_DISCOUNT.
    Malformed values are treated as OFF: a typo must not silently
    switch off the profitability gates of a live engine.
    """
    return os.environ.get(COLLECTION_MODE_ENV, "").strip().lower() in _TRUTHY


def is_collection_record(record) -> bool:
    """
    True when a stored trade came from collection mode.

    Accepts a boolean as well as the canonical string, because a row
    hand-edited or written by an older build may carry either.

    An UNRECOGNISED non-empty string counts as collection. That is
    deliberate and it is the safe direction: these records decide
    whether real money takes a trade, so the cost of wrongly excluding
    an ordinary trade (a few lost samples) is far below the cost of
    wrongly including an experimental one (a dampener trained on trades
    chosen for ignoring the economics). Only the explicit falsey
    markers are read as "normal trade".
    """
    if not isinstance(record, dict):
        return False
    value = record.get(COLLECTION_TAG_FIELD)
    if value is None:
        return False
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        text = value.strip().lower()
        if not text:
            return False
        return text not in _FALSEY
    return bool(value)


def strip_collection(records):
    """Only the records a learning consumer is allowed to learn from."""
    return [record for record in (records or []) if not is_collection_record(record)]


def stamp(record):
    """
    A copy of ``record`` tagged as collection-mode output.

    Returns a new dict rather than mutating: the caller usually still
    holds the untagged version for its own accounting, and a stamp that
    cannot be applied selectively is a stamp that will be applied where
    it should not be.
    """
    tagged = dict(record or {})
    tagged[COLLECTION_TAG_FIELD] = COLLECTION_TAG_VALUE
    return tagged


def economics_relaxed(backtest: bool = False) -> bool:
    """
    Whether the fee wall, TP floor and geometry clamp should stand down.

    Backtests are excluded regardless of the environment. They own their
    own cost model, and a flag that silently rewrote past results would
    make every stored backtest export a claim about a configuration that
    no longer exists.
    """
    if backtest:
        return False
    return active()


COLLECTION_FLOOR_ENV = "AEGIS_COLLECTION_MIN_CONFIDENCE"
DEFAULT_COLLECTION_FLOOR = 40


def collection_confidence_floor(symbol, strategy_name, backtest=False):
    """The per-strategy confidence floor, lowered under collection mode.

    WHY THIS EXISTS
    ---------------
    Collection mode's stated purpose is to widen the trade set so the
    model has more labelled decisions to learn from. Measured on real
    candles it widened the economic gates 3.8x -- and then admitted
    ZERO, because the binding constraint was never the economics.
    Observed confidences ran 34-51 against per-strategy floors of
    70-75, so every candidate died at the confidence gate before the
    fee wall was ever consulted.

    Relaxing the fee wall alone therefore cannot produce data. This is
    the gate that has to move.

    WHY A LOWER FLOOR AND NOT NONE
    ------------------------------
    A floor of 0 would admit every candidate the strategies emit,
    including ones with no structural stop at all -- and those carry no
    learnable label, because "did it reach target before stop" is
    undefined without both levels. The default 40 keeps a real quality
    bar: it admits the 34-51 band this project actually produces while
    still excluding the junk that would poison the training set.

    TUNABLE, because the right value depends on how much volume the
    model needs against how much noise it can tolerate, and that is an
    empirical question, not a constant. A malformed value falls back to
    the default rather than raising: a typo must not silently disable
    the gate it was meant to configure.

    Backtests are excluded, as everywhere else in this module.
    """
    from config.strategy_config import get_min_confidence

    configured = get_min_confidence(symbol, strategy_name)
    if backtest or not active():
        return configured
    raw = os.environ.get(COLLECTION_FLOOR_ENV, "").strip()
    if raw:
        try:
            override = float(raw)
        except ValueError:
            override = DEFAULT_COLLECTION_FLOOR
        return max(0.0, min(float(configured), override))
    return max(0.0, min(float(configured), DEFAULT_COLLECTION_FLOOR))


def record_trade(trade: dict, also_journal: bool = True) -> dict:
    """
    Stamp a trade as collection-mode output and, by default, append it
    to the collection journal.

    Returns the stamped dict so the caller can hand the SAME object to
    the ordinary trade store. Both destinations are wanted: the trade
    store keeps the position lifecycle and execution realism intact, and
    the journal is a corpus readable without knowing this module's tag
    convention -- which matters because the only person who will need it
    in six months is whoever is training the model, and they will not
    be reading this docstring.

    Never raises into the trading path. A diagnostic feature that can
    take down the thing it measures is worse than a lost sample, so a
    write failure returns the stamp and drops the journal copy.
    """
    stamped = stamp(trade)
    if not also_journal or not active():
        return stamped
    try:
        COLLECTION_JOURNAL.parent.mkdir(parents=True, exist_ok=True)
        from core.jsonl_append import append_jsonl

        append_jsonl(stamped, COLLECTION_JOURNAL)
    except Exception:  # noqa: BLE001 - a lost sample is not a crash
        pass
    return stamped


def describe() -> dict:
    """One snapshot of the mode, for the dashboard and for logs."""
    return {
        "active": active(),
        "env": COLLECTION_MODE_ENV,
        "tag_field": COLLECTION_TAG_FIELD,
        "tag_value": COLLECTION_TAG_VALUE,
        "journal": str(COLLECTION_JOURNAL),
        "relaxes": [
            "fee_wall", "tp_distance_floor", "geometry_stop_clamp",
        ] if active() else [],
        "keeps": [
            "roster_enablement", "strategy_confidence_floor",
            "regime_alignment", "regime_multiplier",
            "ml_dampener", "evidence_dampener", "decay_dampener",
        ],
    }