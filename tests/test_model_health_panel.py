"""Model health panel (phase 14): sections present, never raises."""
from app.services.phase_analytics_service import (
    _model_health_report,
    build_phase_report,
)


def test_report_builds_with_all_sections():
    report = _model_health_report()
    text = report["text"]
    assert "MODEL SHIP GATE" in text
    assert "ML DECISION LAYER" in text
    assert "FEATURE DRIFT" in text
    assert "REGIME EVIDENCE LAYER" in text
    assert "DATA ACCRUAL" in text
    assert report["drift_verdict"] is None or isinstance(
        report["drift_verdict"], str
    )


def test_registered_as_phase_14():
    report = build_phase_report(14)
    assert report["text"]
    assert "MODEL SHIP GATE" in report["text"]


def test_ship_state_consistent_with_metadata():
    report = _model_health_report()
    # On this machine the trainer's gates keep the model unshipped; if
    # metadata exists the layer must be inert unless ship=true.
    if report["eligible_rows"] is not None:
        assert report["ml_layer_active"] == bool(report["ship"])
