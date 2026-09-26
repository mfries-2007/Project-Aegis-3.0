"""Triple-barrier labeling (López de Prado) tests."""

from learning.triple_barrier import (
    LABEL_SL,
    LABEL_TIMEOUT,
    LABEL_TP,
    label_distribution,
    meta_label_weight,
    triple_barrier_label,
)


def candle(index, high, low, close):
    return {
        "time": index * 60,
        "open": close,
        "high": high,
        "low": low,
        "close": close,
    }


def test_take_profit_first_labels_plus_one():
    candles = [
        candle(0, 100, 99, 100),
        candle(1, 101, 100, 100.5),
        candle(2, 103, 100.5, 102.5),  # touches TP 103
    ]
    label, exit_index, exit_price, barrier = triple_barrier_label(
        candles, 0, 100.0, take_profit=103.0, stop_loss=98.0
    )
    assert label == LABEL_TP
    assert exit_index == 2
    assert exit_price == 103.0
    assert barrier == "take_profit"


def test_stop_loss_first_labels_minus_one():
    candles = [
        candle(0, 100, 99, 100),
        candle(1, 100.5, 97, 97.5),  # touches SL 98
    ]
    label, exit_index, exit_price, barrier = triple_barrier_label(
        candles, 0, 100.0, take_profit=103.0, stop_loss=98.0
    )
    assert label == LABEL_SL
    assert exit_index == 1
    assert exit_price == 98.0


def test_both_barriers_one_candle_counts_stop_first():
    # Same candle spans the TP above and the SL below: conservative
    # rule (mirrors the backtest engine) -> LOSS.
    candles = [
        candle(0, 100, 99, 100),
        candle(1, 104, 97, 100),
    ]
    label, _exit_index, exit_price, barrier = triple_barrier_label(
        candles, 0, 100.0, take_profit=103.0, stop_loss=98.0
    )
    assert label == LABEL_SL
    assert exit_price == 98.0
    assert barrier == "stop_loss"


def test_vertical_barrier_labels_expiry_sign():
    # 5-candle horizon; no barrier touched in time -> sign of close.
    candles = [
        candle(0, 100, 99, 100),
        candle(1, 100.4, 99.5, 100.2),
        candle(2, 100.6, 99.6, 100.4),
    ]
    label, exit_index, exit_price, barrier = triple_barrier_label(
        candles, 0, 100.0, take_profit=105.0, stop_loss=90.0, horizon=2
    )
    assert label == LABEL_TP  # expiry close above entry
    assert exit_index == 2
    assert barrier == "vertical_up"

    label, _i, _p, barrier = triple_barrier_label(
        candles, 0, 100.0, take_profit=100.3, stop_loss=90.0, horizon=2
    )
    # Barriers too tight: TP 100.3 IS touched at candle 1's high 100.4.
    assert label == LABEL_TP
    assert barrier == "take_profit"


def test_vertical_barrier_flat_is_timeout():
    candles = [
        candle(0, 100, 99, 100),
        candle(1, 100, 100, 100),
        candle(2, 100, 100, 100),
    ]
    label, _i, _p, barrier = triple_barrier_label(
        candles, 0, 100.0, take_profit=105.0, stop_loss=90.0, horizon=2
    )
    assert label == LABEL_TIMEOUT
    assert barrier == "vertical_flat"


def test_short_side_mirrors():
    # Short entry 100: TP 95 (below — the candle's low must reach it),
    # SL 102 (above — a high above it stops out).
    candles = [
        candle(0, 100, 99, 100),
        candle(1, 100.5, 94.5, 95.5),  # low 94.5 <= TP 95 -> target hit
    ]
    label, _i, exit_price, barrier = triple_barrier_label(
        candles, 0, 100.0, take_profit=95.0, stop_loss=102.0, side="SELL"
    )
    assert label == LABEL_TP
    assert exit_price == 95.0
    assert barrier == "take_profit"

    stop_candles = [
        candle(0, 100, 99, 100),
        candle(1, 103.0, 99.0, 102.5),  # high 103 >= SL 102 -> stopped
    ]
    label, _i, exit_price, barrier = triple_barrier_label(
        stop_candles, 0, 100.0, take_profit=95.0, stop_loss=102.0,
        side="SELL",
    )
    assert label == LABEL_SL
    assert exit_price == 102.0


def test_meta_label_weights():
    assert meta_label_weight(LABEL_TP) == 1.0
    assert meta_label_weight(LABEL_SL) == 1.0
    assert meta_label_weight(LABEL_TIMEOUT) == 0.5
    assert meta_label_weight(None) == 0.0


def test_label_distribution_counts():
    counts = label_distribution([1, -1, 1, 0, 1])
    assert counts == {1: 3, -1: 1, 0: 1}


def test_invalid_inputs_are_honest():
    assert triple_barrier_label([], 0, 100.0, 103.0, 98.0)[3] == "invalid"
    candles = [candle(0, 100, 99, 100)]
    assert triple_barrier_label(candles, 0, 100.0, None, None)[3] == "invalid"