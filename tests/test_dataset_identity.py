"""An export's INPUT must be pinnable, not just its code.

`code_fingerprint` says which code produced a stored number. These tests
cover the other half: which candle set it was computed from. The
2026-10-13 XRP 30d re-run moved every money figure (+12.6% expectancy)
with the data file while the code stood still, so a comparison that pins
only the source hash attributes that move to the wrong cause.
"""

from backtesting.dataset_manifest import (
    build_dataset_manifest,
    compare_datasets,
    dataset_identity,
)


def _export(candles, source_path=None, symbol="XRPUSD"):
    return {
        "dataset_manifest": build_dataset_manifest(
            candles, symbol, resolution="1m", source_path=source_path
        )
    }


def test_identity_reads_the_manifest_back():
    identity = dataset_identity(_export([{"t": 1, "c": 1.0}]))
    assert identity["candle_hash"]
    assert identity["candle_count"] == 1
    assert identity["manifest_hash"]


def test_missing_manifest_is_none_not_an_empty_identity():
    assert dataset_identity({"summary": {}}) is None
    assert dataset_identity({"dataset_manifest": None}) is None
    assert dataset_identity({"dataset_manifest": {}}) is None
    assert dataset_identity(None) is None


def test_same_candles_are_comparable():
    a = dataset_identity(_export([{"t": 1, "c": 1.0}]))
    b = dataset_identity(_export([{"t": 1, "c": 1.0}]))
    assert compare_datasets(a, b) == "same-data"


def test_one_changed_candle_is_a_different_experiment():
    a = dataset_identity(_export([{"t": 1, "c": 1.0}]))
    b = dataset_identity(_export([{"t": 1, "c": 1.01}]))
    assert compare_datasets(a, b) == "different-data"


def test_a_longer_archive_is_a_different_experiment():
    a = dataset_identity(_export([{"t": 1, "c": 1.0}]))
    b = dataset_identity(
        _export([{"t": 1, "c": 1.0}, {"t": 2, "c": 1.0}])
    )
    assert compare_datasets(a, b) == "different-data"


def test_a_reordered_archive_is_a_different_experiment():
    a = dataset_identity(_export([{"t": 1, "c": 1.0}, {"t": 2, "c": 2.0}]))
    b = dataset_identity(_export([{"t": 2, "c": 2.0}, {"t": 1, "c": 1.0}]))
    assert compare_datasets(a, b) == "different-data"


def test_missing_input_never_reads_as_comparable():
    a = dataset_identity(_export([{"t": 1, "c": 1.0}]))
    assert compare_datasets(a, None) == "unattributed-data"
    assert compare_datasets(None, a) == "unattributed-data"
    assert compare_datasets(None, None) == "unattributed-data"


def test_same_candles_from_a_rewritten_file_stay_comparable():
    """Equal candle hashes beat equal file bytes: the parsed candles are
    what the numbers were computed from."""
    a = dataset_identity(_export([{"t": 1, "c": 1.0}]))
    other = dict(a, source_hash="a-different-file-sha", source_path=None)
    assert compare_datasets(a, other) == "same-data"
