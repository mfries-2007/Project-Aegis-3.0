"""Window reconstruction from an export's dataset_manifest hash.

Every case here is synthetic: the "archive" is a list of flat scalar
candle dicts and the export's manifest is hashed with the SAME
`_json_hash` the launchers use, so the fast paths and the interior
substring search are exercised exactly as production drives them.
"""

from backtesting.dataset_manifest import _json_hash
from tools.export_window import (
    INTERIOR_SEARCH_CAP,
    _SubstringHasher,
    interior_candidate_starts,
    load_export_window,
)

T0 = 1_000_000_000
STEP = 60


def bar(t):
    return {
        "time": t, "open": 1.0, "high": 2.0, "low": 0.5,
        "close": 1.5, "volume": 10.0,
    }


def make_bars(n, t0=T0):
    return [bar(t0 + i * STEP) for i in range(n)]


class FakeCandleService:
    def __init__(self, bars):
        self.bars = list(bars)

    def load(self, symbol, resolution, start=None, end=None):
        return list(self.bars)


def export_for(window, trades=None, candle_hash=None):
    return {
        "symbol": "TESTUSD",
        "dataset_manifest": {
            "symbol": "TESTUSD",
            "candle_count": len(window),
            "candle_hash": candle_hash or _json_hash(window),
        },
        "trade_summaries": trades or [],
    }


def trade(opened, closed):
    return {"opened_at": opened, "closed_at": closed}


def load(export, archive, created_at=None):
    return load_export_window(
        export,
        candle_service=FakeCandleService(archive),
        created_at=created_at,
    )


def test_whole_archive_is_the_window():
    window = make_bars(50)
    candles, reason = load(export_for(window), window)
    assert reason is None
    assert candles == window


def test_appended_archive_matches_prefix():
    window = make_bars(50)
    archive = window + make_bars(10, t0=T0 + 50 * STEP)
    candles, reason = load(export_for(window), archive)
    assert reason is None
    assert candles == window


def test_prepended_archive_matches_suffix():
    window = make_bars(50)
    archive = make_bars(10, t0=T0 - 10 * STEP) + window
    candles, reason = load(export_for(window), archive)
    assert reason is None
    assert candles == window


def test_interior_window_found_via_trade_anchor():
    window = make_bars(50)
    archive = (
        make_bars(10, t0=T0 - 10 * STEP)
        + window
        + make_bars(10, t0=T0 + 50 * STEP)
    )
    # Trades near both ends of the window keep the anchor interval
    # small; the search must still hash candidates, not just slice.
    trades = [trade(T0 + 2 * STEP, T0 + 3 * STEP),
              trade(T0 + 45 * STEP, T0 + 46 * STEP)]
    export = export_for(window, trades=trades)
    candles, reason = load(export, archive)
    assert reason is None
    assert candles == window


def test_interior_window_without_trades_fails_closed():
    window = make_bars(50)
    archive = (
        make_bars(10, t0=T0 - 10 * STEP)
        + window
        + make_bars(10, t0=T0 + 50 * STEP)
    )
    candles, reason = load(export_for(window, trades=[]), archive)
    assert candles is None
    assert "anchor" in reason or "narrow" in reason


def test_wrong_hash_never_matches():
    window = make_bars(50)
    # Whole-archive shape with a foreign hash: even the exact-length
    # archive must not match.
    export = export_for(window, candle_hash="0" * 64)
    candles, reason = load(export, window)
    assert candles is None
    assert "reproduce" in reason


def test_missing_manifest_identity_fails_closed():
    candles, reason = load({"symbol": "X"}, make_bars(20))
    assert candles is None
    assert "dataset_manifest" in reason


def test_archive_shorter_than_window_fails_closed():
    window = make_bars(50)
    candles, reason = load(export_for(window), make_bars(30))
    assert candles is None
    assert "archive has 30" in reason


def test_created_at_only_trims_the_search_itself_is_not_an_anchor():
    window = make_bars(50)
    archive = make_bars(10, t0=T0 - 10 * STEP) + window
    export = export_for(window, trades=[])
    starts = interior_candidate_starts(
        archive, export, 50, created_at=T0 + 49 * STEP
    )
    # Without trades there is no lower bound; created_at alone must
    # not guess (it could only ever supply the upper bound).
    assert starts == []


def test_created_at_before_window_falls_back_to_trade_interval():
    window = make_bars(50)
    archive = (
        make_bars(10, t0=T0 - 10 * STEP)
        + window
        + make_bars(10, t0=T0 + 50 * STEP)
    )
    trades = [trade(T0 + 2 * STEP, T0 + 3 * STEP),
              trade(T0 + 45 * STEP, T0 + 46 * STEP)]
    export = export_for(window, trades=trades)
    # A created_at that predates the window's end excludes the true
    # start from the preferred range; the remainder must still find
    # it (hash decides, not the anchor's opinion).
    candles, reason = load(export, archive, created_at=T0 + 10 * STEP)
    assert reason is None
    assert candles == window


def test_candidate_list_is_capped():
    window = make_bars(50)
    archive = make_bars(200, t0=T0 - 200 * STEP) + window
    trades = [trade(T0 + 2 * STEP, T0 + 3 * STEP),
              trade(T0 + 45 * STEP, T0 + 46 * STEP)]
    export = export_for(window, trades=trades)
    starts = interior_candidate_starts(archive, export, 50)
    assert len(starts) <= INTERIOR_SEARCH_CAP


def test_substring_hasher_reproduces_canonical_hash():
    bars = make_bars(30)
    hasher = _SubstringHasher(bars)
    assert hasher.match(0, 30) == _json_hash(bars)
    assert hasher.match(5, 20) == _json_hash(bars[5:25])


def test_non_flat_candles_fail_the_trust_gate():
    nested = make_bars(10)
    nested[3] = dict(nested[3], extra={"depth": 1})
    try:
        _SubstringHasher(nested)
    except ValueError as error:
        assert "substring hashing" in str(error)
    else:  # pragma: no cover - the gate must reject nested shapes
        raise AssertionError("trust gate accepted nested candles")


def test_interior_search_with_unhashable_shape_fails_closed():
    window = make_bars(50)
    window[7] = dict(window[7], extra={"depth": 1})
    archive = (
        make_bars(10, t0=T0 - 10 * STEP)
        + window
        + make_bars(10, t0=T0 + 50 * STEP)
    )
    trades = [trade(T0 + 2 * STEP, T0 + 3 * STEP),
              trade(T0 + 45 * STEP, T0 + 46 * STEP)]
    export = export_for(window, trades=trades)
    candles, reason = load(export, archive)
    assert candles is None
    assert "interior search unavailable" in reason
