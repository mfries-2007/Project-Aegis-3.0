"""Decision-time ML confidence layer (the P(profitable) integration).

The nightly trainer ships a calibrated P(profitable) model
(learning.model_trainer). This module is the ONLY consumer the live
decision path has, and it is built around one rule: **the model may
lower confidence, never raise it, and may never create a candidate.**

Why dampen-only: a probability estimate trained on a few hundred rows
is evidence AGAINST a candidate (the features look like historical
losers) far sooner than it is trustworthy evidence FOR one. Letting the
model boost confidence would hand a small-sample model veto power in
the wrong direction. Dampening-only means the model can only make the
system more conservative, never more aggressive.

Inputs (fresh entry-time record shape, identical vocabulary to the
training ingest — see learning/context_join.extract_market_state):
regime, side, strategy, session, rsi, atr, ema20, ema50, confidence,
spread, bid_depth, ask_depth, entry, stop_loss, take_profit...

Pipeline, all fail-open:
1. model artefact absent / unsufficed (metadata ship=False) -> 1.0
2. drift report says the model's features are stale -> drift
   multiplier caps the dampening (WATCH 0.9, DRIFTED 0.75)
3. model unavailable or errors -> 1.0 (never raises into the engine)
"""

from __future__ import annotations

from core.paths import DATA_DIR

MODEL_METADATA_PATH = DATA_DIR / "learning" / "model" / "metadata.json"

# Dampening cap: the model alone can shave at most 25% off a
# candidate's confidence. Stacked with the drift cap (0.75) the worst
# case is 0.5 — a halving, not a veto.
MAX_MODEL_DAMPEN = 0.75

MIN_SHIPPED_ROWS = 30

_artifact_cache = {"loaded": False, "artefact": None}


def _reset_cache():
    """Test hook: forget the cached artefact."""
    _artifact_cache["loaded"] = False
    _artifact_cache["artefact"] = None


def _shipped_model():
    """The shipped model artefact, cached; None when not trusted.

    Trust requires the artefact AND metadata ship=True AND at least
    MIN_SHIPPED_ROWS eligible rows — below that the model is a toy and
    must not touch the decision path.
    """
    if _artifact_cache["loaded"]:
        return _artifact_cache["artefact"]
    artefact = None
    try:
        from learning.model_trainer import load_model

        artefact = load_model()
    except Exception:  # noqa: BLE001 - no artefact is a normal state
        artefact = None
    if artefact:
        try:
            import json

            metadata = json.loads(
                MODEL_METADATA_PATH.read_text(encoding="utf-8")
            )
            rows = int(metadata.get("eligible_rows") or 0)
            if not metadata.get("ship") or rows < MIN_SHIPPED_ROWS:
                artefact = None
        except Exception:  # noqa: BLE001 - unreadable metadata = no trust
            artefact = None
    _artifact_cache["loaded"] = True
    _artifact_cache["artefact"] = artefact
    return artefact


def _drift_multiplier():
    """Drift cap for the model's freshness (1.0 when not evaluated)."""
    try:
        from learning.drift_monitor import confidence_multiplier

        return float(confidence_multiplier())
    except Exception:  # noqa: BLE001 - fail-open
        return 1.0


def _analysis_record(analysis):
    """Flatten the engine's analysis dict into a training-vocabulary row.

    Missing fields stay absent — build_frame coerces them exactly like
    it does for ingested records with gaps.
    """
    if not isinstance(analysis, dict):
        return None
    indicators = (
        analysis.get("indicators")
        if isinstance(analysis.get("indicators"), dict)
        else {}
    )
    record = {
        "regime": analysis.get("regime"),
        "trend": analysis.get("trend"),
        "session": analysis.get("session") or analysis.get("session_bucket"),
        "side": analysis.get("side"),
        "strategy": analysis.get("strategy"),
        "confidence": analysis.get("confidence"),
        "rsi": indicators.get("rsi14"),
        "adx": indicators.get("adx14"),
        "atr": indicators.get("atr14"),
        "ema20": indicators.get("ema20"),
        "ema50": indicators.get("ema50"),
        "macd": indicators.get("macd"),
        "vwap": indicators.get("vwap"),
        "entry": analysis.get("price"),
    }
    return {k: v for k, v in record.items() if v is not None}


def _dampen_factor(p):
    """Map P(profitable) to a factor in [MAX_MODEL_DAMPEN, 1.0].

    0.50+ -> no dampening (the model is not bearish on the candidate);
    below that the factor falls linearly to the cap at p=0.
    """
    if p >= 0.50:
        return 1.0
    floor = MAX_MODEL_DAMPEN
    return floor + (1.0 - floor) * (p / 0.50)


def evaluate_confidence(analysis):
    """Return the combined ML confidence multiplier for one candidate.

    multiplier = model_factor * drift_factor. Each layer has its own
    floor (MAX_MODEL_DAMPEN for the model, drift's own 0.75), so the
    worst case compounds: 0.75 * 0.75 = 0.5625 — a halving, not a veto.
    1.0 means "the ML layer has nothing to add". Never raises.
    """
    try:
        artefact = _shipped_model()
        if not artefact:
            return 1.0
        record = _analysis_record(analysis)
        if not record:
            return 1.0
        from learning.model_trainer import predict_proba

        probabilities = predict_proba([record], artefact=artefact)
        if not probabilities:
            return 1.0
        model_factor = _dampen_factor(float(probabilities[0]))
        drift_factor = _drift_multiplier()
        return min(1.0, model_factor * drift_factor)
    except Exception:  # noqa: BLE001 - decision layer safe default
        return 1.0
