"""Nightly ML trainer tests (docs/ML_PIPELINE.md).

Locks in: the vectorized frame build (equivalence with the per-record
legacy path for the overlap features), money-math and source
exclusions, time-ordered folds, and ship gates.
"""

import numpy as np

from learning import model_trainer as trainer
from learning.features import build_feature_vector


def _record(trade_id=1, **overrides):
    record = {
        "trade_id": str(trade_id),
        "source": "SIGNAL",
        "symbol": "BTCUSD",
        "strategy": "Trend Following",
        "side": "BUY",
        "session": "SCALP",
        "regime": "TRENDING_BULL",
        "entry": 60000.0,
        "stop_loss": 59900.0,
        "take_profit": 60300.0,
        "exit_price": 60200.0,
        "leverage": 1.0,
        "quantity": 0.001,
        "lots": 1,
        "fees": 0.07,
        "confidence": 75.0,
        "rsi": 55.0,
        "adx": 25.0,
        "atr": 120.0,
        "ema20": 60100.0,
        "ema50": 59900.0,
        "spread": 0.01,
        "bid_depth": 3.0,
        "ask_depth": 2.0,
        "holding_minutes": 40.0,
        "opened_at": "2026-09-18T10:00:00",
        "closed_at": f"2026-09-18T10:{trade_id:02d}:00",
        "pnl": 10.0,
        "result": "WIN",
    }
    record.update(overrides)
    return record


def test_frame_build_matches_legacy_path_on_overlap():
    """Vectorized features equal the per-record legacy values."""
    record = _record()
    frame, context_bad = trainer.build_frame([record])

    legacy = build_feature_vector(record)
    row = frame.iloc[0]

    assert context_bad == []
    assert bool(row["eligible"]) is True
    assert bool(row["profitable"]) is True
    assert row["risk_reward_ratio"] == legacy["risk_reward_ratio"] == 3.0
    assert (
        row["risk_distance_pct"]
        == legacy["risk_distance_pct"]
        == (100.0 / 60000.0)
    )


def test_frame_excludes_bad_source_money_and_context():
    good = _record(1)
    manual = _record(2, source="MANUAL")
    bad_money = _record(3, quantity=0.005)  # not 1 lot x 0.001
    no_context = _record(4)
    for key in ("rsi", "adx", "atr", "ema20", "ema50"):
        no_context.pop(key)

    frame, context_bad = trainer.build_frame(
        [good, manual, bad_money, no_context]
    )

    assert bool(frame.loc[0, "eligible"]) is True
    assert bool(frame.loc[1, "eligible"]) is False  # MANUAL review-only
    assert bool(frame.loc[2, "eligible"]) is False  # money math fails
    assert bool(frame.loc[3, "eligible"]) is False  # context missing
    assert "4" in context_bad


def test_folds_are_chronological_and_masks_split_rows():
    """Hourly records, 3 folds. The 2% embargo (~7 min of a 6h span)
    drops the training row that sits 6 minutes before the test chunk
    (a 12:00 row at position 19); train ∪ test ∪ embargo == the prefix."""
    records = [
        _record(trade_id=index, closed_at=f"2026-09-18T1{index // 10}:00:00")
        for index in range(1, 61)
    ]
    frame, _ = trainer.build_frame(records)
    plan, eligible = trainer.expanding_time_folds(frame, folds=3)

    assert len(plan) == 2
    assert plan[0]["embargo_rows"] == 1
    assert plan[0]["usable"] is False  # 19 train rows < MIN_TRAIN_ROWS
    train_times = eligible.loc[plan[0]["train_index"], "closed_at"]
    test_times = eligible.loc[plan[0]["test_index"], "closed_at"]
    assert train_times.max() <= test_times.min()
    accounted = (
        set(plan[0]["train_index"])
        | set(plan[0]["test_index"])
        | set(eligible.index[19:20])
    )
    assert accounted == set(eligible.index[:40])





class TestMetaGateConsultation:
    """The meta-labeler's verdict must be CONSULTED at ship time and
    recorded beside the ship decision -- an unconsulted NO-SHIP is
    the gap the allowlist called 'the meta-labeler's own ship
    decision. The primary model gate never consults it.'"""

    def test_the_consultation_block_reads_the_recorded_verdict(self):
        from learning.model_trainer import _meta_gate_block

        block = _meta_gate_block()
        assert block["consulted"] is True
        assert block["decision"]  # the recorded verdict is present
        assert "net_r_after" in block
        assert block["reason"]  # carried verbatim for the reader

    def test_a_consultation_failure_is_recorded_not_raised(self, monkeypatch):
        """Advisory contract: a broken meta module must not break the
        nightly training run -- but the failure must be visible."""
        import sys

        import learning.model_trainer as mt

        class Broken:
            def meta_ship_status(self):
                raise RuntimeError("meta module exploded")

        monkeypatch.setitem(sys.modules, "learning.meta_labeling", Broken())
        block = mt._meta_gate_block()
        assert block["consulted"] is False
        assert "meta module exploded" in block["error"]


def _overlapping_record(trade_id, closed_at, holding_minutes=90):
    """A record whose label interval spans `holding_minutes` before close.

    90-minute holds on 1-minute-spaced closes deliberately overlap their
    neighbours: that is the leakage the global embargo cannot see.

    The holding period is carried in the frame's `log_holding_minutes`
    column, which `build_frame` derives from the record. There is no `bars`
    column on this frame (verified: build_frame drops it), so `_holding_minutes`
    reads the log column and exponentiates it.
    """
    import math

    record = _record(trade_id=trade_id, closed_at=closed_at)
    record["log_holding_minutes"] = math.log(holding_minutes)
    return record


def test_overlap_purge_is_opt_in_and_default_unchanged():
    """Default behaviour must be byte-identical: same train rows, same
    embargo counts, and leakage reported rather than silently fixed."""
    import pandas as pd

    records = [
        _overlapping_record(index, f"2026-09-18T10:{index - 1:02d}:00")
        for index in range(1, 61)
    ]
    frame, _ = trainer.build_frame(records)

    default_plan, eligible = trainer.expanding_time_folds(frame, folds=3)
    purged_plan, _ = trainer.expanding_time_folds(
        frame, folds=3, purge_overlaps=True
    )

    # Default still reports the overlap instead of hiding it.
    assert default_plan[0]["purged_rows"] == 0
    assert default_plan[0]["leakage_safe"] is False, (
        "a global embargo alone must NOT claim these folds are clean"
    )

    # Purging removes the overlapping training rows and makes it clean.
    assert purged_plan[0]["purged_rows"] > 0
    assert purged_plan[0]["leakage_safe"] is True

    purged_train = set(purged_plan[0]["train_index"])
    assert purged_train < set(default_plan[0]["train_index"])

    # And the surviving rows are genuinely non-overlapping. Note the
    # positional arrays are indexed by POSITION, while the plan's indices
    # are frame labels, so they must be resolved rather than mixed.
    from learning.purged_kfold import _overlaps

    minutes, have_holding = trainer._holding_minutes(eligible)
    assert have_holding

    positions = list(eligible.index)
    train_positions = [positions.index(i) for i in purged_plan[0]["train_index"]]
    test_positions = [positions.index(i) for i in purged_plan[0]["test_index"]]

    starts, ends = trainer._label_seconds(
        eligible, np.asarray(train_positions), minutes
    )
    test_starts, test_ends = trainer._label_seconds(
        eligible, np.asarray(test_positions), minutes
    )
    assert not _overlaps(
        starts, ends, test_starts, test_ends
    ).any(), "purged fold still contains overlapping label intervals"


def test_leakage_unknown_without_holding_periods():
    """No holding period means the answer is UNKNOWN, not 'safe'.

    `holding_minutes=None` is the load-bearing part. The shared `_record`
    helper grew a `holding_minutes` field after this test was written,
    so calling it plainly gave every record a 40-minute hold -- overlap
    became measurable, `have_holding` flipped to True, and the fold
    plan correctly reported a leak. That is the system working; the test
    had stopped describing the case it names. Blanket-removing the field
    from the helper instead would have quietly changed every other test
    in this file that relies on it being present.
    """
    records = [
        _record(
            trade_id=index,
            closed_at=f"2026-09-18T10:{index - 1:02d}:00",
            holding_minutes=None,
        )
        for index in range(1, 61)
    ]
    frame, _ = trainer.build_frame(records)
    eligible = frame[frame["eligible"]]
    # Precondition: overlap is genuinely unmeasurable here, so the
    # None below is UNKNOWN rather than a passing result.
    assert eligible["log_holding_minutes"].isna().all()
    _minutes, have_holding = trainer._holding_minutes(eligible)
    assert have_holding is False

    plan, _ = trainer.expanding_time_folds(frame, folds=3)

    assert all(fold["leakage_safe"] is None for fold in plan)
    assert all(fold["purged_rows"] == 0 for fold in plan)
    # The pre-existing embargo contract is untouched.
    assert plan[0]["embargo_rows"] == 1
    assert plan[0]["usable"] is False


def test_embargo_drops_rows_adjacent_to_fold_boundary():
    """Minute-spaced records: the embargo gap must remove the training
    rows immediately before each test chunk, and a fold starved below
    MIN_TRAIN_ROWS by the embargo is an honest unusable."""
    import pandas as pd

    records = [
        _record(trade_id=index, closed_at=f"2026-09-18T10:{index - 1:02d}:00")
        for index in range(1, 61)
    ]
    frame, _ = trainer.build_frame(records)
    plan, eligible = trainer.expanding_time_folds(frame, folds=3)

    # Span 59 min -> embargo ~70.8s -> 1 row dropped before each test.
    assert plan[0]["embargo_rows"] == 1
    assert plan[0]["usable"] is False  # 19 train rows < MIN_TRAIN_ROWS
    assert plan[1]["embargo_rows"] == 1
    assert plan[1]["usable"] is True

    train_times = eligible.loc[plan[1]["train_index"], "closed_at"]
    test_times = eligible.loc[plan[1]["test_index"], "closed_at"]
    assert train_times.max() < test_times.min()  # strict gap, no adjacency
    assert (
        test_times.min() - train_times.max() >= pd.Timedelta(seconds=60)
    )
    embargoed = set(eligible.index[39:40])
    union = set(plan[1]["train_index"]) | set(plan[1]["test_index"])
    assert union.isdisjoint(embargoed)


def test_selection_mask_caps_features_and_keeps_signal():
    """The cap keeps the top |corr| features; a strongly informative
    column always survives, pure noise fills the remaining slots."""
    import numpy as np

    rng = np.random.default_rng(0)
    rows = 120
    signal = rng.normal(size=(rows, 1))
    features = np.hstack([signal * 2.0, rng.normal(size=(rows, 19))])
    target = (
        signal[:, 0] + rng.normal(scale=0.1, size=rows) > 0
    ).astype("float64")
    keep = np.ones(features.shape[1], dtype=bool)

    mask = trainer._selection_mask(features, target, keep)
    cap = max(trainer.MIN_SELECTED_FEATURES, rows // trainer.FEATURE_DIVISOR)
    assert mask.sum() == cap
    assert mask[0]  # the informative column is never capped away


def test_null_model_gate_blocks_when_not_beaten():
    """A real AUC inside the label-shuffled distribution must not ship,
    and reports without null info keep the legacy gate behaviour."""
    report = {
        "oos_auc": 0.7,
        "ev_at_cutoff": 0.5,
        "samples_at_cutoff": 40,
        "folds_evaluated": 2,
        "null_model": {
            "evaluated": True,
            "passed": False,
            "mean": 0.5,
            "std": 0.02,
            "threshold": 0.54,
        },
    }
    ship, reasons = trainer.gate_verdict(report)
    assert ship is False
    assert any("null" in reason for reason in reasons)

    ship, _ = trainer.gate_verdict(
        {"oos_auc": 0.7, "ev_at_cutoff": 0.5,
         "samples_at_cutoff": 40, "folds_evaluated": 2}
    )
    assert ship is True  # no null info: gate skipped (back-compat)


def test_null_model_baseline_beats_chance_on_noise_labels():
    """Shuffled-label reruns of the identical walk-forward must sit at
    chance; the baseline is evaluated and its threshold >= its mean."""
    records = [
        _record(
            trade_id=index,
            closed_at=f"2026-09-18T10:{index - 1:02d}:00",
            pnl=5.0 if (index * 7 % 13) % 2 else -5.0,
        )
        for index in range(1, 61)
    ]
    frame, _ = trainer.build_frame(records)
    baseline = trainer.null_model_baseline(frame, folds=3, shuffles=6)
    assert baseline["evaluated"] is True
    assert baseline["threshold"] >= baseline["mean"]
    assert baseline["shuffles"] == 6


def test_gate_verdict_needs_all_three_conditions():
    ship, _ = trainer.gate_verdict(
        {"oos_auc": 0.7, "ev_at_cutoff": 0.5,
         "samples_at_cutoff": 40, "folds_evaluated": 2}
    )
    assert ship is True

    for report in (
        {"oos_auc": 0.5, "ev_at_cutoff": 0.5,
         "samples_at_cutoff": 40, "folds_evaluated": 2},
        {"oos_auc": 0.7, "ev_at_cutoff": -0.1,
         "samples_at_cutoff": 40, "folds_evaluated": 2},
        {"oos_auc": 0.7, "ev_at_cutoff": 0.5,
         "samples_at_cutoff": 5, "folds_evaluated": 2},
        {"oos_auc": None, "ev_at_cutoff": 0.0,
         "samples_at_cutoff": 0, "folds_evaluated": 0},
    ):
        ship, reasons = trainer.gate_verdict(report)
        assert ship is False
        assert reasons


def test_nightly_skips_and_keeps_previous_on_few_rows(tmp_path, monkeypatch):
    monkeypatch.setattr(trainer, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(trainer, "METADATA_PATH", tmp_path / "metadata.json")

    metadata = trainer.train_nightly(records=[_record(1)])
    assert metadata["eligible_rows"] == 1
    assert metadata["kept_previous"] is True
    assert metadata["ship"] is False
    assert "only 1 eligible rows" in metadata["skipped"]


def test_predict_proba_never_raises_without_model(tmp_path, monkeypatch):
    monkeypatch.setattr(trainer, "MODEL_PATH", tmp_path / "missing.pkl")
    assert trainer.predict_proba([_record(1)]) == []


def test_nightly_reports_null_permutation_and_drift(tmp_path, monkeypatch):
    """The nightly run carries the new guards end to end: null-model
    verdict, permutation importance, and a drift summary — and the
    drift report is written beside the artefacts, not into real data/."""
    from learning import drift_monitor

    monkeypatch.setattr(trainer, "MODEL_DIR", tmp_path)
    monkeypatch.setattr(trainer, "METADATA_PATH", tmp_path / "metadata.json")
    monkeypatch.setattr(
        drift_monitor, "DRIFT_REPORT_PATH", tmp_path / "drift.json"
    )

    records = [
        _record(
            trade_id=index,
            closed_at=f"2026-09-18T10:{index - 1:02d}:00",
            pnl=5.0 if (index * 7 % 13) % 2 else -5.0,
        )
        for index in range(1, 61)
    ]
    metadata = trainer.train_nightly(records=records)

    assert "null_model" in metadata
    assert isinstance(metadata.get("permutation_importance"), list)
    assert metadata.get("drift", {}).get("evaluated") is True
    assert metadata["drift"]["confidence_multiplier"] in (0.75, 0.9, 1.0)
    drift_report = drift_monitor.load_latest(tmp_path / "drift.json")
    assert drift_report is not None
    assert drift_report["evaluated"] is True

    # The saved artefact (when shipped) applies the combined mask.
    if metadata.get("ship"):
        assert metadata["selected_feature_count"] <= max(
            trainer.MIN_SELECTED_FEATURES,
            metadata["eligible_rows"] // trainer.FEATURE_DIVISOR,
        )
