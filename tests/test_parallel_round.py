"""Tests for tools/parallel_round.py — the parallel round launcher.

The launcher exists because a round died of OOM. Its whole value rests on
one claim: the per-leg memory cap is enforced by the OPERATING SYSTEM, not
by good intentions in the scheduler. If that claim is false the launcher
is worse than the serial loop it replaces, because it runs several legs at
once on the strength of a cap that does not hold.

So the central test here actually allocates past the cap in a child
process and asserts the child is stopped. A test that only checked
`MemoryCap.available is True` would pass on a machine where the job
object silently failed to apply — which is precisely the failure this
suite exists to catch.

Skipped, loudly, when no cap can be installed: reporting "protected"
without a cap would be the exact dishonesty the module warns about.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.parallel_round import (  # noqa: E402
    MemoryCap,
    process_working_set_mb,
    total_physical_mb,
)

# Big enough that a real violation is unmistakable, small enough to keep
# the test quick. The child asks for 512 MB against a 128 MB cap.
_ALLOC_MB = 512
_CAP_MB = 128

_ALLOCATOR = (
    "import sys\n"
    "mb = int(sys.argv[1])\n"
    "try:\n"
    "    buf = bytearray(mb * 1024 * 1024)\n"
    "except MemoryError:\n"
    "    print('MEMORYERROR'); sys.exit(9)\n"
    "buf[::4096] = b'\\x01' * ((mb * 1024 * 1024) // 4096)\n"
    "print('ALLOCATED'); sys.exit(0)\n"
)


class TestMemoryAccounting:
    def test_total_physical_is_plausible(self):
        total, available = total_physical_mb()
        assert total > 0, "could not read physical memory"
        assert 0 <= available <= total

    def test_working_set_of_self_is_nonzero(self):
        own = process_working_set_mb(os.getpid())
        assert own > 0

    def test_working_set_of_dead_pid_is_zero_not_an_error(self):
        finished = subprocess.run(
            [sys.executable, "-c", "pass"], capture_output=True
        )
        assert finished.returncode == 0
        # A dead PID must not raise: the scheduler polls children that
        # exit between the poll and the measurement.
        assert process_working_set_mb(999_999) == 0


class TestMemoryCap:
    def test_cap_is_installed(self):
        cap = MemoryCap(_CAP_MB)
        try:
            assert cap.available, (
                f"no OS memory cap on {os.name} — the launcher would run "
                f"legs concurrently with no ceiling"
            )
        finally:
            cap.close()

    def test_child_is_stopped_when_it_exceeds_the_cap(self):
        cap = MemoryCap(_CAP_MB)
        if not cap.available:
            cap.close()
            pytest.skip("no OS memory cap available to test against")

        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000
        try:
            child = subprocess.Popen(
                [sys.executable, "-c", _ALLOCATOR, str(_ALLOC_MB)],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                preexec_fn=cap.preexec(),
                **kwargs,
            )
            cap.attach(child)
            output = child.communicate(timeout=180)[0].decode("utf-8", "replace")
        finally:
            cap.close()

        assert "ALLOCATED" not in output, (
            f"child allocated {_ALLOC_MB} MB under a {_CAP_MB} MB cap — "
            f"the cap did not bind (output: {output!r})"
        )
        assert child.returncode != 0, (
            "child reported success despite exceeding its cap"
        )

    def test_child_within_cap_still_works(self):
        """A cap that kills everything is not a cap, it is an outage."""
        cap = MemoryCap(_CAP_MB)
        if not cap.available:
            cap.close()
            pytest.skip("no OS memory cap available to test against")
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000
        try:
            child = subprocess.Popen(
                [sys.executable, "-c", _ALLOCATOR, "16"],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                preexec_fn=cap.preexec(),
                **kwargs,
            )
            cap.attach(child)
            output = child.communicate(timeout=120)[0].decode("utf-8", "replace")
        finally:
            cap.close()

        assert "ALLOCATED" in output, f"16 MB should fit under {_CAP_MB} MB: {output!r}"
        assert child.returncode == 0


class TestLegCommand:
    def test_leg_command_is_single_leg_and_quiet(self):
        from tools.parallel_round import Leg

        leg = Leg("BTCUSD", "SWING", Path("x.json"))
        command = leg.command()
        assert "--symbol" in command and "BTCUSD" in command
        assert "--mode" in command and "SWING" in command
        # -u matters: the launcher's progress lines are the only signal
        # an operator gets that a multi-hour round is alive.
        assert "-u" in command

    def test_result_reports_a_missing_output_as_an_error(self):
        from tools.parallel_round import Leg

        leg = Leg("BTCUSD", "SWING", Path("nonexistent_result.json"))
        leg.started = 0.0
        leg.pinned = True

        class _Proc:
            returncode = 1
            pid = 1

        leg.process = _Proc()
        row = leg.result()
        assert "error" in row, "a missing export must never look like success"


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit("run with pytest")