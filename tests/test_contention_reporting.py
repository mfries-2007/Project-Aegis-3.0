"""The engine must be able to say "I was starved", not just "I was slow".

The 2026-10-03 BTC SWING leg took 39,887s where the same code takes
~1,949s, and the log recorded a wall clock and nothing else. There was
no way to tell from the round itself whether the engine was slow or the
machine was busy -- two problems with completely different fixes.

`BacktestEngine.run` therefore reports, per chunk and in total:
wall_seconds, cpu_seconds, starved_chunks, starved_seconds.
"""

import inspect
import subprocess
import sys

import pytest

from backtesting import backtest_engine
from backtesting.backtest_engine import BacktestEngine, STARVED_CPU_RATIO
from tools import run_round_legs

RUN_SRC = inspect.getsource(BacktestEngine.run)
LEG_SRC = inspect.getsource(run_round_legs.run_leg)
ROUND_SRC = inspect.getsource(run_round_legs._run_all)


def test_threshold_sits_between_the_two_measured_anchors():
    """A quiet chunk measured 81%, a starved one 15%, on this 4-core box.

    Outside that band the feature either cries wolf on every round or
    misses real contention, and both are worse than not having it.
    """
    assert 0.15 < STARVED_CPU_RATIO < 0.79, (
        f"threshold {STARVED_CPU_RATIO} must stay between the measured "
        "quiet (0.79) and starved (0.15) cpu fractions"
    )


@pytest.mark.parametrize(
    "field",
    ["wall_seconds", "cpu_seconds", "starved_chunks", "starved_seconds"],
)
def test_engine_publishes_the_field_on_the_result(field):
    assert f'"{field}"' in RUN_SRC, f"{field} missing from the engine result"


def test_engine_yields_to_the_scheduler():
    assert "time.sleep(0)" in RUN_SRC, (
        "the loop must yield; a CPU-bound thread that never yields is a "
        "maximally rude neighbour on a box it is already sharing"
    )
    assert backtest_engine.YIELD_EVERY > 0


def test_starvation_is_cpu_over_wall():
    assert "cpu_delta / wall_delta" in RUN_SRC
    assert "cpu_ratio < STARVED_CPU_RATIO" in RUN_SRC


def test_starved_chunk_says_so_in_the_log():
    assert "[contention]" in RUN_SRC, (
        "a starved chunk must say so, not only accumulate a counter "
        "nobody reads"
    )
    assert "STARVED" in RUN_SRC


def test_round_runner_records_speed_per_leg():
    for field in ("cpu_seconds", "ms_per_candle", "cpu_percent",
                  "starved_chunks", "starved_seconds"):
        assert field in LEG_SRC, f"{field} missing from the per-leg row"
        assert f'"{field}"' in LEG_SRC, f"{field} not stored on the row"


def test_round_runner_prints_the_speed_line_an_operator_reads():
    assert "ms/candle" in ROUND_SRC
    assert "STARVED" in ROUND_SRC
    assert "ROUND SPEED SUMMARY" in ROUND_SRC


def test_starvation_is_detected_under_real_oversubscription():
    """End-to-end, in a subprocess: a starved process sees low cpu.

    A mock cannot reproduce anything the OS scheduler does, so this
    spawns 12 spinners and measures the ratio in a 13th process. Skips
    rather than fails on a box with enough cores to stay unstarved.
    """
    code = (
        "import time\n"
        "w=time.perf_counter()\n"
        "c=time.process_time()\n"
        "for _ in range(6_000_000): pass\n"
        "print((time.process_time()-c)/(time.perf_counter()-w))\n"
    )
    workers = [
        subprocess.Popen(
            [sys.executable, "-X", "utf8", "-c", code],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(12)
    ]
    try:
        out = subprocess.run(
            [sys.executable, "-X", "utf8", "-c", code],
            capture_output=True, text=True, timeout=240,
        )
        ratio = float(out.stdout.strip().splitlines()[-1])
    finally:
        for worker in workers:
            worker.kill()
            worker.wait(timeout=15)

    if ratio > 0.5:
        pytest.skip(f"box stayed unstarved ({ratio:.0%} cpu)")
    assert ratio < STARVED_CPU_RATIO, (
        f"cpu fraction {ratio:.0%} is starved, so the detector must "
        f"agree (threshold {STARVED_CPU_RATIO:.0%})"
    )