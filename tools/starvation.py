"""Starvation detection: is this engine slow, or is it being robbed?

THE PROBLEM THIS SOLVES
-----------------------
On 2026-10-03 a BTC SWING leg reported 2h44m. The engine was not slow
-- it was running at 4.4% of one core while a second backtest engine
held 74% of a core on a 4-core laptop. Nothing in the leg's own log
distinguished "this code is slow" from "something else is eating my
CPU", so the number got optimised against. It was contention, and the
optimisation was aimed at the wrong target.

A backtest is a pure-CPU workload with no I/O wait and no network in
the loop. So the ratio of CPU time to wall time is a direct read on
how much CPU the process actually received:

    ~1.0   you have the machine
    ~0.5   someone else has half of it
    <0.3   you are a passenger -- your timings are not the engine's

HOW IT MEASURES
---------------
`time.process_time()` is CPU time for THIS process only, so it is
immune to other machines and to wall-clock stretching. Sampling both
over an interval gives the share directly. No profiler, no
instrumentation of the engine's hot path, negligible cost -- two
clock reads per sample.

WHAT IT IS GOOD FOR
-------------------
* A leg that is CPU-bound and starving should say so IN ITS OWN LOG,
  so nobody spends a day optimising the wrong thing again.
* It is also the guard that makes the engine lock's value visible: if
  the lock works, the second engine exits instead of running at 0.05
  CPU-share and reporting a fantasy number.

Usage:
    from tools.starvation import StarvationWatch
    watch = StarvationWatch()
    ...
    report = watch.report()      # dict, safe to call any time
"""

import os
import time

# CPU-share below which this process is not meaningfully running.
STARVED = 0.30

# Below this, treat the sample as noise rather than evidence. A 2s
# window on Windows has a coarse clock; anything shorter invents
# precision it does not have.
MIN_SAMPLE_SECONDS = 2.0


class StarvationWatch:
    """Rolling CPU-share sampler. Construct at process start, report
    whenever you want a verdict."""

    def __init__(self, name="backtest"):
        self.name = name
        self._t0 = time.perf_counter()
        self._c0 = time.process_time()
        self.samples = []

    def sample(self):
        """Take one reading. Returns the cumulative CPU share."""
        wall = time.perf_counter() - self._t0
        cpu = time.process_time() - self._c0
        share = (cpu / wall) if wall > 0 else 1.0
        self.samples.append((wall, cpu, share))
        return share

    def report(self):
        share = self.sample()
        verdict = self.verdict()
        return {
            "name": self.name,
            "pid": os.getpid(),
            "wall_s": time.perf_counter() - self._t0,
            "cpu_s": time.process_time() - self._c0,
            "cpu_share": share,
            "verdict": verdict,
            "starved": verdict.startswith("STARVED"),
            "samples": len(self.samples),
        }

    def verdict(self):
        wall = time.perf_counter() - self._t0
        cpu = time.process_time() - self._c0
        if wall < MIN_SAMPLE_SECONDS:
            return "UNKNOWN (sample window too short to judge)"
        share = cpu / wall
        if share < STARVED:
            return (
                f"STARVED -- this process received only {share * 100:.0f}% of a "
                f"core. Timings from this run describe the MACHINE, not the "
                f"engine. Do not optimise against them; find the competing "
                f"load first."
            )
        if share < 0.70:
            return (
                f"CONTENDED -- {share * 100:.0f}% of a core. Another process is "
                f"taking roughly a third of this engine's CPU, so wall-clock is "
                f"inflated by about {1 / share:.1f}x."
            )
        return f"UNCONTENDED -- {share * 100:.0f}% of a core; timings are the engine's."

    def banner(self):
        """One line for a log, or None if there is nothing to say."""
        wall = time.perf_counter() - self._t0
        if wall < MIN_SAMPLE_SECONDS:
            return None
        if self.verdict().startswith("STARVED"):
            return (
                f"[{self.name}] WARNING {self.verdict()} "
                f"After {wall / 60:.1f} min. Per-candle figures from this run "
                f"are NOT the engine's speed."
            )
        return None


# A module-level default so callers can use it without wiring.
_default = StarvationWatch("backtest")


def report():
    return _default.report()


def verdict():
    return _default.verdict()


def banner():
    return _default.banner()
