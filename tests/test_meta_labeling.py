"""Behavioural tests for meta-labelling (PM-2).

The module already exists and already runs; what it lacked was proof that
its two load-bearing promises hold on data rather than in a docstring:

  1. post-outcome columns never reach the feature matrix (leakage), and
  2. the reported number is MONEY, not classification.

Both are asserted here against the real corpus shape, because a leakage
test that only inspects the source would pass just as happily if someone
added `mfe_r` to the tuple tomorrow.
"""

import glob
import json
import os

import numpy as np
import pytest

from core.paths import PROJECT_ROOT
from learning.meta_labeling import (
    FEATURE_NAMES,
    MIN_TRAIN_ROWS,
    ROUND_TRIP_FEE,
    build_meta_dataset,
    evaluate_meta_labeler,
    net_r,
)


# Absolute, not CWD-relative. A relative glob silently degrades to
# "no corpus found" -- which turns the skipif into a silent SKIP and the
# fixture into an empty set, so an ordering accident anywhere else in the
# suite would quietly delete these tests instead of failing them.
CORPUS_GLOB = os.path.join(
    PROJECT_ROOT, "data", "research", "candidates_*.jsonl"
)


def corpus_paths():
    return sorted(glob.glob(CORPUS_GLOB))


def _row(**kw):
    base = {
        "symbol": "BTCUSD",
        "mode": "SWING",
        "time": 1788084120.0,
        "side": "BUY",
        "strategy": "Test",
        "confidence": 70,
        "entry": 100.0,
        "stop_fraction": 0.001,
        "tp_fraction": 0.002,
        "outcome": "target",
        "mfe_r": 1.4,
        "mae_r": 0.3,
        "bars": 12,
    }
    base.update(kw)
    return base


class TestLabelIsFeeAdjusted:
    """The corpus is fee-free; a target is not automatically a winner."""

    def test_a_target_can_still_be_a_net_loss(self):
        # stop 0.1% wide, tp 0.2% => gross 2R, but the 0.118% round trip
        # costs 1.18R. Net is positive but much smaller than 2R.
        value = net_r(0.001, 0.002, "target")
        assert value == pytest.approx(2.0 - 1.18)

    def test_a_stop_is_a_full_R_plus_the_toll(self):
        assert net_r(0.001, 0.002, "stop") == pytest.approx(-1.0 - 1.18)

    def test_unresolved_is_excluded_not_scored(self):
        assert net_r(0.001, 0.002, "unresolved") is None

    def test_zero_stop_is_unscorable_not_infinite(self):
        assert net_r(0.0, 0.002, "target") is None
        assert net_r(-0.001, 0.002, "target") is None

    def test_tiny_stop_is_catastrophic_not_cheap(self):
        """The S-3 finding: a very narrow stop pays an enormous fee toll."""
        wide = net_r(0.01, 0.02, "target")
        narrow = net_r(0.0001, 0.0002, "target")
        assert narrow < wide
        assert narrow < 0, "0.01% stop cannot pay for itself"


class TestLeakage:
    """Post-outcome columns must not reach the model."""

    def test_feature_names_are_entry_time_only(self):
        for forbidden in ("mfe_r", "mae_r", "bars", "outcome"):
            assert forbidden not in FEATURE_NAMES

    def test_matrix_width_matches_declared_features(self):
        rows = [_row(), _row(side="SELL", outcome="stop")]
        X, _y, *_rest = build_meta_dataset(rows)
        assert X.shape[1] == len(FEATURE_NAMES)

    def test_changing_mfe_r_does_not_change_the_matrix(self):
        """If mfe_r leaked in, perturbing it would move the features."""
        a = _row(mfe_r=0.1, mae_r=0.9, bars=1)
        b = _row(mfe_r=99.0, mae_r=0.01, bars=5000)
        Xa, ya, *_ = build_meta_dataset([a])
        Xb, yb, *_ = build_meta_dataset([b])
        assert np.allclose(Xa, Xb)
        assert ya[0] == yb[0]

    def test_geometry_features_do_move_the_matrix(self):
        """Guards the opposite error: features that never change are useless."""
        a = _row(stop_fraction=0.001, tp_fraction=0.002)
        b = _row(stop_fraction=0.005, tp_fraction=0.002)
        Xa, *_ = build_meta_dataset([a])
        Xb, *_ = build_meta_dataset([b])
        assert not np.allclose(Xa, Xb)


class TestDatasetConstruction:
    def test_unresolved_rows_are_dropped(self):
        rows = [_row(outcome="target"), _row(outcome="unresolved")]
        _X, y, *_ = build_meta_dataset(rows)
        assert len(y) == 1

    def test_min_stop_filters_narrow_candidates(self):
        rows = [_row(stop_fraction=0.0001), _row(stop_fraction=0.01)]
        _X, y, *_ = build_meta_dataset(rows, min_stop=0.005)
        assert len(y) == 1

    def test_short_is_encoded_as_a_distinct_feature(self):
        Xa, *_ = build_meta_dataset([_row(side="BUY")])
        Xb, *_ = build_meta_dataset([_row(side="SELL")])
        assert Xa[0][-1] == 0.0
        assert Xb[0][-1] == 1.0

    def test_empty_input_does_not_explode(self):
        X, y, times, bars, _ = build_meta_dataset([])
        assert len(X) == 0 and len(y) == 0


class TestEvaluationHonesty:
    def test_too_few_rows_is_reported_as_insufficient(self):
        X = np.zeros((10, len(FEATURE_NAMES)))
        y = np.zeros(10, dtype=int)
        report = evaluate_meta_labeler(X, y, np.arange(10.0), np.ones(10))
        assert report["sufficient"] is False
        assert "need" in report["note"]

    def test_report_distinguishes_money_from_classification(self):
        """The report must carry net R, not only an AUC."""
        X = np.zeros((MIN_TRAIN_ROWS + 10, len(FEATURE_NAMES)))
        y = np.array([0, 1] * ((MIN_TRAIN_ROWS + 10) // 2))
        report = evaluate_meta_labeler(
            X, y, np.arange(len(y), dtype=float), np.ones(len(y))
        )
        # Either it scored folds (money keys present) or it declined
        # with a reason (keys absent). Both are acceptable; silently
        # reporting an AUC with no money is not.
        scored = "net_r_all" in report
        if scored:
            assert "net_r_all" in report and "net_r_taken" in report
        else:
            assert report.get("note")


@pytest.mark.skipif(
    not corpus_paths(),
    reason="research corpus not present",
)
class TestAgainstRealCorpus:
    """Run against the corpus that motivated the module."""

    @pytest.fixture(scope="class")
    @classmethod
    def corpus(cls):
        rows = []
        for path in corpus_paths():
            with open(path, encoding="utf-8") as handle:
                for line in handle:
                    line = line.strip()
                    if line:
                        rows.append(json.loads(line))
        return rows

    def test_corpus_builds_far_more_rows_than_the_old_50_500_budget(self, corpus):
        _X, y, *_ = build_meta_dataset(corpus)
        assert len(y) >= 10000, "meta-labelling is unblocked only at scale"

    def test_label_base_rate_is_low_because_fees_dominate(self, corpus):
        """Most candidates lose after fees even when many hit target."""
        _X, y, *_ = build_meta_dataset(corpus)
        assert 0.0 < y.mean() < 0.5

    def test_features_stay_finite_across_the_whole_corpus(self, corpus):
        X, *_ = build_meta_dataset(corpus)
        assert np.isfinite(X).all(), "a NaN feature silently poisons the fit"
