"""Decision-time ML confidence layer: gating + dampen-only guarantees."""
import json

import pytest

import decision.confidence_ai as confidence_ai
from decision.confidence_ai import (
    MAX_MODEL_DAMPEN,
    _analysis_record,
    _dampen_factor,
    evaluate_confidence,
)


@pytest.fixture(autouse=True)
def _clean_cache(monkeypatch):
    confidence_ai._reset_cache()
    # Isolate the drift factor: evaluate_confidence stacks a real
    # drift-report read, and this machine's report can legitimately be
    # DRIFTED on any given day (multiplier 0.75). These tests assert the
    # MODEL layer; the drift layer has its own suite.
    monkeypatch.setattr(confidence_ai, "_drift_multiplier", lambda: 1.0)
    yield
    confidence_ai._reset_cache()


def _analysis(**overrides):
    base = {
        "regime": "TRENDING_BULL",
        "trend": "BULLISH",
        "price": 64000.0,
        "indicators": {
            "rsi14": 55.0,
            "atr14": 120.0,
            "ema20": 64100.0,
            "ema50": 63900.0,
        },
    }
    base.update(overrides)
    return base


def _ship_artifact(tmp_path, monkeypatch, rows=50):
    """Fake a shipped artefact + metadata without touching sklearn."""
    from learning import model_trainer

    artefact = {"model": object(), "feature_names": [], "codes": {}}
    metadata = {"ship": True, "eligible_rows": rows}

    monkeypatch.setattr(
        confidence_ai, "MODEL_METADATA_PATH", tmp_path / "metadata.json"
    )
    (tmp_path / "metadata.json").write_text(
        json.dumps(metadata), encoding="utf-8"
    )
    monkeypatch.setattr(model_trainer, "load_model", lambda: artefact)
    return artefact


def test_no_artifact_is_a_noop(monkeypatch):
    from learning import model_trainer

    monkeypatch.setattr(model_trainer, "load_model", lambda: None)
    assert evaluate_confidence(_analysis()) == 1.0


def test_unshipped_model_never_touches_decisions(tmp_path, monkeypatch):
    _ship_artifact(tmp_path, monkeypatch, rows=50)
    # Metadata says ship=False.
    confidence_ai._reset_cache()
    (confidence_ai.MODEL_METADATA_PATH).write_text(
        json.dumps({"ship": False, "eligible_rows": 50}), encoding="utf-8"
    )
    assert evaluate_confidence(_analysis()) == 1.0


def test_tiny_model_never_touches_decisions(tmp_path, monkeypatch):
    _ship_artifact(tmp_path, monkeypatch, rows=10)  # < MIN_SHIPPED_ROWS
    assert evaluate_confidence(_analysis()) == 1.0


def test_bearish_model_dampens_never_boosts(tmp_path, monkeypatch):
    artefact = _ship_artifact(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "learning.model_trainer.predict_proba",
        lambda records, artefact=None: [0.2],
    )
    result = evaluate_confidence(_analysis())
    assert MAX_MODEL_DAMPEN <= result < 1.0


def test_confident_model_is_a_noop(tmp_path, monkeypatch):
    _ship_artifact(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "learning.model_trainer.predict_proba",
        lambda records, artefact=None: [0.9],
    )
    assert evaluate_confidence(_analysis()) == 1.0


def test_dampen_factor_math():
    assert _dampen_factor(0.9) == 1.0
    assert _dampen_factor(0.5) == 1.0
    assert _dampen_factor(0.0) == MAX_MODEL_DAMPEN
    # Linear between: p=0.25 -> halfway between floor and 1.
    assert abs(_dampen_factor(0.25) - (MAX_MODEL_DAMPEN + 1.0) / 2) < 1e-9


def test_drift_multiplier_caps_the_model(tmp_path, monkeypatch):
    _ship_artifact(tmp_path, monkeypatch)
    monkeypatch.setattr(
        "learning.model_trainer.predict_proba",
        lambda records, artefact=None: [0.0],
    )
    monkeypatch.setattr(
        confidence_ai, "_drift_multiplier", lambda: 0.75
    )
    # model 0.75 * drift 0.75 = 0.5625 -> still above the hard floor.
    result = evaluate_confidence(_analysis())
    assert abs(result - 0.5625) < 1e-9


def test_model_error_fails_open(tmp_path, monkeypatch):
    _ship_artifact(tmp_path, monkeypatch)

    def boom(records, artefact=None):
        raise RuntimeError("model exploded")

    monkeypatch.setattr("learning.model_trainer.predict_proba", boom)
    assert evaluate_confidence(_analysis()) == 1.0


def test_record_adapter_uses_training_vocabulary():
    record = _analysis_record(_analysis())
    assert record["regime"] == "TRENDING_BULL"
    assert record["rsi"] == 55.0
    assert record["atr"] == 120.0
    assert record["entry"] == 64000.0
    assert "rsi14" not in record  # engine vocabulary dropped
    assert None not in record.values()
