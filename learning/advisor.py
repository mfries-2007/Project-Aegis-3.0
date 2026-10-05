"""
The local advisor: what the model says about ONE trade, and why.

WHAT THIS IS
------------
The ML pipeline is built and wired: ``learning/model_trainer`` trains a
calibrated P(profitable), and ``decision/confidence_ai.py`` is consulted
on every candidate the strategy engine produces. What did not exist is a
way to ASK it a question and get an answer.

``evaluate_confidence`` returns a single float -- the multiplier the
decision path multiplies in. That is the right shape for a hot loop and
the wrong shape for a person deciding whether to take a trade: it says
*how much* without saying *why*, and it answers only about the model,
never about the 53 trades already in the database that look like the one
in front of you.

So this module is the answering layer over the same machinery. It runs
entirely locally, consults the model artefact AND the learning database,
and returns a structured verdict with its own evidence and its own
refusals.

THE ONE RULE, AND IT IS NOT NEGOTIABLE
--------------------------------------
Nothing here invents a number. Every field is either measured or
``None`` with a stated reason.

This matters more here than anywhere else in the project, because the
current model state is ``ship: false`` with 46 eligible rows and an
out-of-sample AUC of 0.5714 that does NOT beat its own shuffled-label
null baseline. An interface that dressed that up as a prediction would
manufacture exactly the false confidence the ship gate exists to
prevent. So when the model is not trusted, this says so, repeats the
gate's own three reasons, and falls back to the only evidence that
exists: the historical trades.

THE ADVICE IS NOT A TRADE DECISION
----------------------------------
This is an advisory layer. ``decision/confidence_ai.py`` remains dampen-
only by design and this does not change that. Nothing here places an
order, and the multiplier this returns is the SAME multiplier the live
path already computes -- reported, never applied twice.
"""

from __future__ import annotations

import json
from pathlib import Path

from core.paths import DATA_DIR

MODEL_METADATA_PATH = DATA_DIR / "learning" / "model" / "metadata.json"

# Below this many matching historical trades, a win rate is reported as
# a NUMBER but is never allowed to drive a verdict. A 3-trade sample
# has a plausible win rate of 100% and that is exactly the problem.
MIN_ANALOGUES_FOR_VERDICT = 20

# A count is not enough on its own. A verdict also needs a BASIS tight
# enough to mean something about THIS trade: "28 BTCUSD trades of any
# strategy at any time in either direction" is a fact about BTCUSD, not
# evidence that this strategy on this side works. Reaching for it
# because it is the only rung that matched is how a loose average gets
# read as a verdict, so the loose rungs are reported but never allowed
# to produce one.
VERDICT_BASES = ("symbol+strategy+side", "strategy+side")

# The gate ladder, most specific first. Each rung is (field, value) the
# record must match. The first rung with enough matches wins, and the
# rung that answered is reported as `basis` -- an answer without its
# basis is not auditable.
_MATCH_LADDER = (
    ("symbol+strategy+side", ("symbol", "strategy", "side")),
    ("strategy+side", ("strategy", "side")),
    ("symbol+side", ("symbol", "side")),
    ("strategy", ("strategy",)),
    ("symbol", ("symbol",)),
)


def _load_metadata():
    """The trainer's own record of what it did and why it is gated."""
    try:
        return json.loads(MODEL_METADATA_PATH.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001 - absent metadata is a normal state
        return {}


def _number(value):
    if value is None or value == "":
        return None
    try:
        result = float(value)
    except (TypeError, ValueError):
        return None
    return result


def _norm(value):
    """Casefolded comparison key. 'long' and 'LONG' are one side."""
    return str(value).strip().upper() if value is not None else None


def _as_analysis(analysis):
    """Coerce ANY input to a dict.

    This module is called from inside the decision loop, so a non-dict
    -- a string, a number, a half-built row -- must degrade to "no
    query" rather than raising AttributeError out of a trading path. A
    public entry point that assumes its argument's type is a public
    entry point that can cost a trade.
    """
    return analysis if isinstance(analysis, dict) else {}


# ---------------------------------------------------------------------
# Record cache -- this runs inside the candidate loop
# ---------------------------------------------------------------------
#
# MEASURED, NOT ASSUMED: reading the database per call costs ~28ms
# (53 trade records re-parsed from JSON every time). Called once per
# candidate on every bar that is a real regression on the decision path,
# so the records are cached and refreshed only when the store changes.
#
# The signature is (index mtime, index size, trade-file count), so a new
# trade invalidates it immediately while a quiet system never re-reads.
# Same shape as config/instruments._measured_cache_get; deliberately
# duplicated rather than shared, because pulling a learning-store cache
# into config would invert the dependency direction.
_CACHE = {"signature": None, "records": [], "at": 0.0}
CACHE_SECONDS = 30.0


def _database_signature(records):
    index = DATA_DIR / "learning" / "index.jsonl"
    try:
        stat = index.stat()
        return (stat.st_mtime, stat.st_size, len(records))
    except OSError:
        return None


def _load_records():
    import time

    try:
        from learning.database import LearningDatabase

        records = LearningDatabase().load_all()
    except Exception:  # noqa: BLE001 - an empty database is a valid state
        records = []
    _CACHE["records"] = records
    _CACHE["signature"] = _database_signature(records)
    _CACHE["at"] = time.monotonic()
    return records


def cached_records():
    """The trade records, re-read only when the store has changed."""
    import time

    now = time.monotonic()
    if (_CACHE["signature"] is not None
            and (now - _CACHE["at"]) < CACHE_SECONDS):
        cached = _CACHE["records"]
        if _database_signature(cached) == _CACHE["signature"]:
            return cached
    return _load_records()


def reset_cache():
    """Test hook: force the next call to re-read the store."""
    _CACHE["signature"] = None
    _CACHE["records"] = []
    _CACHE["at"] = 0.0


# ---------------------------------------------------------------------
# The model
# ---------------------------------------------------------------------

def model_verdict(analysis=None):
    analysis = _as_analysis(analysis)
    """P(profitable) from the local artefact, or an honest refusal.

    Reuses ``decision.confidence_ai`` rather than reimplementing it, so
    this can never disagree with the number the live path applies. The
    gate reasons are lifted verbatim from the trainer's own metadata --
    paraphrasing them would let a paraphrase drift away from the gate.
    """
    from decision import confidence_ai

    metadata = _load_metadata()
    out = {
        "trusted": False,
        "probability": None,
        "multiplier": 1.0,
        "ship": bool(metadata.get("ship")),
        "eligible_rows": int(metadata.get("eligible_rows") or 0),
        "oos_auc": _number(metadata.get("oos_auc")),
        "null_model": metadata.get("null_model") or {},
        "drift": metadata.get("drift") or {},
        "ship_reasons": list(metadata.get("ship_reasons") or []),
        "trained_at": metadata.get("trained_at"),
        "reason": None,
    }
    artefact = confidence_ai._shipped_model()
    if artefact is None:
        if not out["ship"]:
            out["reason"] = (
                "model is not shipped; the gate has not been satisfied"
            )
        elif out["eligible_rows"] < confidence_ai.MIN_SHIPPED_ROWS:
            out["reason"] = (
                f"only {out['eligible_rows']} eligible rows, "
                f"need {confidence_ai.MIN_SHIPPED_ROWS}"
            )
        else:
            out["reason"] = "no usable model artefact"
        return out
    out["trusted"] = True
    record = confidence_ai._analysis_record(analysis or {})
    if record:
        try:
            from learning.model_trainer import predict_proba

            probabilities = predict_proba([record], artefact=artefact)
            if probabilities:
                out["probability"] = float(probabilities[0])
        except Exception as error:  # noqa: BLE001
            out["reason"] = f"prediction failed: {type(error).__name__}"
    drift = confidence_ai._drift_multiplier()
    if out["probability"] is not None:
        out["multiplier"] = min(
            1.0,
            confidence_ai._dampen_factor(out["probability"]) * drift,
        )
    else:
        out["multiplier"] = drift
    return out


# ---------------------------------------------------------------------
# The database
# ---------------------------------------------------------------------

def _profitable(record):
    """Did this trade make money, after what it actually cost?"""
    result = _norm(record.get("result"))
    if result in ("WIN", "WON", "TP", "TAKE PROFIT"):
        return True
    if result in ("LOSS", "LOST", "SL", "STOP LOSS"):
        return False
    pnl = _number(record.get("pnl"))
    return None if pnl is None else pnl > 0.0


def analogues(analysis=None, records=None):
    """Historical trades resembling this candidate, most specific first.

    Falls down a ladder rather than picking one join: a strict match can
    return three trades on a young book, and three trades cannot support
    a verdict, but they are still the closest evidence available and
    the caller needs to see them. Which rung answered is returned as
    ``basis`` so nobody mistakes a loose match for a tight one.
    """
    if records is None:
        records = cached_records()
    analysis = _as_analysis(analysis)
    query = {
        "symbol": _norm(analysis.get("symbol")),
        "strategy": _norm(analysis.get("strategy")),
        "side": _norm(analysis.get("side")),
    }
    out = {
        "basis": None,
        "matches": 0,
        "wins": 0,
        "losses": 0,
        "unknown_result": 0,
        "win_rate": None,
        "expectancy_r": None,
        "total_r": None,
        "sufficient": False,
        "reason": None,
        "minimum_for_verdict": MIN_ANALOGUES_FOR_VERDICT,
        "samples": [],
    }
    for basis, fields in _MATCH_LADDER:
        if any(query.get(f) is None for f in fields):
            continue
        matched = [
            record
            for record in records
            if all(
                _norm(record.get(f)) == query[f] for f in fields
            )
        ]
        if not matched:
            continue
        out["basis"] = basis
        out["matches"] = len(matched)
        r_values = []
        for record in matched:
            verdict = _profitable(record)
            if verdict is True:
                out["wins"] += 1
            elif verdict is False:
                out["losses"] += 1
            else:
                out["unknown_result"] += 1
            r_multiple = _number(record.get("r_multiple"))
            if r_multiple is not None:
                r_values.append(r_multiple)
        decided = out["wins"] + out["losses"]
        if decided:
            out["win_rate"] = out["wins"] / decided
        if r_values:
            out["total_r"] = sum(r_values)
            out["expectancy_r"] = out["total_r"] / len(r_values)
        out["sufficient"] = len(matched) >= MIN_ANALOGUES_FOR_VERDICT
        out["samples"] = [
            {
                "trade_id": r.get("trade_id"),
                "symbol": r.get("symbol"),
                "strategy": r.get("strategy"),
                "side": r.get("side"),
                "regime": r.get("regime"),
                "result": r.get("result"),
                "r_multiple": _number(r.get("r_multiple")),
                "closed_at": r.get("closed_at"),
                "source": r.get("source"),
            }
            for r in matched[-10:]
        ]
        if not out["sufficient"]:
            out["reason"] = (
                f"only {len(matched)} matching trades on basis "
                f"'{basis}', need {MIN_ANALOGUES_FOR_VERDICT} to drive "
                "a verdict"
            )
        return out
    out["reason"] = "no matching trades in the learning database"
    return out


# ---------------------------------------------------------------------
# The answer
# ---------------------------------------------------------------------

def advise(analysis=None, records=None):
    """The full local answer for one candidate trade."""
    analysis = _as_analysis(analysis)
    model = model_verdict(analysis)
    history = analogues(analysis, records=records)
    warnings = []

    if not model["trusted"]:
        warnings.append(
            "the ML model is NOT trusted yet, so no probability is "
            "reported; only historical evidence below is offered"
        )
    drift_verdict = _norm((model.get("drift") or {}).get("verdict"))
    if drift_verdict and drift_verdict != "OK":
        warnings.append(
            f"feature drift is {drift_verdict}: the model's inputs have "
            "moved since it was trained"
        )
    if history["matches"] and not history["sufficient"]:
        warnings.append(
            f"only {history['matches']} historical matches "
            f"(basis '{history['basis']}') -- too few to trust"
        )
    if not history["matches"]:
        warnings.append("no comparable trade has ever been recorded")

    # The verdict is the WORST of the two, never the best. A confident
    # model on a thin database, or a rich database with an untrusted
    # model, both land on the cautious answer -- picking the best of two
    # weak signals is how two weak signals become one false one.
    basis_ok = history.get("basis") in VERDICT_BASES
    if (history["sufficient"] and basis_ok
            and history["expectancy_r"] is not None):
        if history["expectancy_r"] <= 0:
            verdict = "avoid"
        elif (model["trusted"] and model["probability"] is not None
              and model["probability"] < 0.5):
            verdict = "caution"
        else:
            verdict = "supported"
    elif history["matches"]:
        verdict = "insufficient_evidence"
    else:
        verdict = "no_evidence"
    if history["matches"] and not basis_ok:
        warnings.append(
            "matched only on a loose basis ('%s'), so these trades are "
            "context, not a verdict for this strategy" % history["basis"]
        )

    return {
        "verdict": verdict,
        "advisory_only": True,
        "model": model,
        "database": history,
        "warnings": warnings,
    }


ADVISORY_JOURNAL_PATH = DATA_DIR / "learning" / "advisories.jsonl"


def record_advice(analysis=None, path=None):
    """Advise on one candidate and append the answer to the journal.

    This is the END-TO-END link: every candidate the engine produces
    gets an answer from the local model plus the local database, and the
    answer is kept so it can be audited later against what actually
    happened. Without the journal the model is consulted and then
    forgotten, and there is no way to check afterwards whether its
    advice was any good.

    NEVER RAISES. This is called from inside the decision loop, and a
    logging failure must not be able to cost a trade. Returns the
    advice dict on success, None on any failure.
    """
    try:
        analysis = _as_analysis(analysis)
        result = advise(analysis)
        row = {
            "time": _now_iso(),
            "symbol": analysis.get("symbol"),
            "strategy": analysis.get("strategy"),
            "side": analysis.get("side"),
            "regime": analysis.get("regime"),
            "verdict": result.get("verdict"),
            "model_trusted": (result.get("model") or {}).get("trusted"),
            "probability": (result.get("model") or {}).get("probability"),
            "multiplier": (result.get("model") or {}).get("multiplier"),
            "basis": (result.get("database") or {}).get("basis"),
            "matches": (result.get("database") or {}).get("matches"),
            "expectancy_r": (result.get("database") or {}).get(
                "expectancy_r"
            ),
        }
        target = Path(path or ADVISORY_JOURNAL_PATH)
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "a", encoding="utf-8") as handle:
            handle.write(json.dumps(row, sort_keys=True, default=str) + "\n")
        return result
    except Exception:  # noqa: BLE001 - advisory never breaks a decision
        return None


def _now_iso():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).isoformat()


def explain(advice_result):
    """Human-readable rendering. Never invents a field it did not get."""
    lines = []
    verdict = (advice_result or {}).get("verdict", "unknown")
    lines.append(f"VERDICT: {verdict.replace('_', ' ').upper()}")
    lines.append("=" * 70)

    model = advice_result.get("model") or {}
    lines.append("")
    lines.append("MODEL (learned locally, no external service)")
    if model.get("trusted"):
        probability = model.get("probability")
        lines.append(
            "  P(profitable)   "
            + (f"{probability:.4f}" if probability is not None else "unknown")
        )
        lines.append(
            f"  confidence multiplier  {model.get('multiplier'):.4f}"
        )
    else:
        lines.append("  P(profitable)   NOT AVAILABLE -- model not trusted")
        lines.append(f"  reason          {model.get('reason')}")
        lines.append(
            f"  state           ship={model.get('ship')} "
            f"rows={model.get('eligible_rows')}"
        )
        auc = model.get("oos_auc")
        if auc is not None:
            null = model.get("null_model") or {}
            lines.append(
                f"  oos_auc         {auc:.4f} (trained "
                f"{model.get('trained_at')})"
            )
            if null.get("threshold") is not None:
                lines.append(
                    f"  null baseline   must beat {null['threshold']:.4f} "
                    f"(mean {null.get('mean')} + "
                    f"{null.get('std')} sigma, "
                    f"{null.get('shuffles')} shuffles)"
                )
        for reason in model.get("ship_reasons") or []:
            lines.append(f"    - {reason}")

    history = advice_result.get("database") or {}
    lines.append("")
    lines.append("DATABASE (what actually happened before)")
    lines.append(
        f"  basis           {history.get('basis') or 'none'}"
    )
    lines.append(
        f"  matches         {history.get('matches')} "
        f"(wins {history.get('wins')}, losses {history.get('losses')}, "
        f"unknown {history.get('unknown_result')})"
    )
    rate = history.get("win_rate")
    lines.append(
        "  win rate        "
        + (f"{rate * 100:.1f}%" if rate is not None else "unknown")
    )
    expectancy = history.get("expectancy_r")
    lines.append(
        "  expectancy      "
        + (f"{expectancy:+.4f} R/trade" if expectancy is not None else "unknown")
    )
    if history.get("reason"):
        lines.append(f"  note            {history['reason']}")

    warnings = advice_result.get("warnings") or []
    if warnings:
        lines.append("")
        lines.append("WARNINGS")
        for warning in warnings:
            lines.append(f"  ! {warning}")
    lines.append("")
    lines.append(
        "Advisory only. This does not place an order and does not change "
        "the confidence the decision path already applied."
    )
    return "\n".join(lines)