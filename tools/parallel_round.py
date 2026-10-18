"""Parallel backtest round — subprocess-isolated, hard memory-capped.

Why subprocesses and not threads
--------------------------------
A leg is CPU- and memory-bound Python: the GIL means threads buy nothing
on the compute, and worse, one runaway leg's heap is invisible to a
thread-based runner — there is no place to enforce a limit. Each leg
therefore runs in its OWN process, which buys three things threads cannot:

  1. A per-leg address-space cap the OS enforces, not a Python
     ``try/except``. A leg that balloons is terminated by Windows, and the
     round keeps going.
  2. Blast-radius isolation. A segfault or MemoryError in one leg takes
     one leg down, not the round.
  3. Truthful accounting. Working set is read per PID, so "how much RAM
     is this round using" is a measurement rather than an estimate.

Why a cap at all
----------------
A round previously died at a 1.77 GB working set on a 12 GB box that had
2.39 GB free — the legs are run serially precisely to avoid that. But
serial is also why a four-leg round takes hours. This launcher runs legs
CONCURRENTLY up to a memory budget, which is the whole point: finish
fast without re-dying.

Two layers of protection, because one is not enough:

  - ADMISSION (soft): a leg only starts when free physical memory plus
    the running legs' measured working set leaves `reserve_mb` of
    headroom. This prevents the OOM in the first place.
  - JOB OBJECT (hard): each child is pinned to a `job` object with a
    per-process memory limit. This catches the case admission cannot —
    a leg that grows AFTER it starts, or a spike nobody predicted.

The hard cap is the reason this is a launcher and not a loop. A soft cap
is a guess about the future; the job object is a boundary the allocator
cannot cross.

Usage
-----
    python -X utf8 -m tools.parallel_round --legs all --max-parallel 3
    python -X utf8 -m tools.parallel_round --leg BTCUSD SWING --cap-mb 1800
    python -X utf8 -m tools.parallel_round --legs swing --dry-run

Read-only with respect to trading state: writes one JSON summary and the
per-leg exports the round tool already wrote.
"""

from __future__ import annotations

import argparse
import ctypes
import json
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

DEFAULT_LEGS = (
    ("BTCUSD", "SWING"),
    ("ETHUSD", "SWING"),
    ("BTCUSD", "SCALP"),
    ("ETHUSD", "SCALP"),
)

PAGE_SIZE = 4096
MB = 1024 * 1024


# ----------------------------------------------------------------------
# memory accounting
# ----------------------------------------------------------------------
def total_physical_mb():
    if os.name == "nt":
        class _MemStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _MemStatus()
        status.dwLength = ctypes.sizeof(_MemStatus)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.ullTotalPhys // MB, status.ullAvailPhys // MB
    info = {}
    try:
        with open("/proc/meminfo", encoding="utf-8") as handle:
            for line in handle:
                key, _, value = line.partition(":")
                info[key] = int(value.split()[0]) // 1024
    except OSError:
        return 0, 0
    return info.get("MemTotal", 0), info.get("MemAvailable", 0)


def process_working_set_mb(pid):
    """Measured working set for one PID, 0 if it has already exited."""
    if os.name == "nt":
        class _Counters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_ulong),
                ("PageFaultCount", ctypes.c_ulong),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _Counters()
        counters.cb = ctypes.sizeof(_Counters)
        handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
        if not handle:
            return 0
        try:
            ok = ctypes.windll.psapi.GetProcessMemoryInfo(
                handle, ctypes.byref(counters), counters.cb
            )
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)
        return counters.WorkingSetSize // MB if ok else 0

    try:
        with open(f"/proc/{pid}/statm", encoding="utf-8") as handle:
            pages = int(handle.read().split()[1])
        return pages * PAGE_SIZE // MB
    except (OSError, IndexError, ValueError):
        return 0


# ----------------------------------------------------------------------
# hard memory cap
# ----------------------------------------------------------------------
class _BasicLimitInfo(ctypes.Structure):
    _fields_ = [
        ("PerProcessUserTimeLimit", ctypes.c_int64),
        ("PerJobUserTimeLimit", ctypes.c_int64),
        ("LimitFlags", ctypes.c_ulong),
        ("MinimumWorkingSetSize", ctypes.c_size_t),
        ("MaximumWorkingSetSize", ctypes.c_size_t),
        ("ActiveProcessLimit", ctypes.c_ulong),
        ("Affinity", ctypes.c_size_t),
        ("PriorityClass", ctypes.c_ulong),
        ("SchedulingClass", ctypes.c_ulong),
    ]


class _IoCounters(ctypes.Structure):
    _fields_ = [
        ("ReadOperationCount", ctypes.c_ulonglong),
        ("WriteOperationCount", ctypes.c_ulonglong),
        ("OtherOperationCount", ctypes.c_ulonglong),
        ("ReadTransferCount", ctypes.c_ulonglong),
        ("WriteTransferCount", ctypes.c_ulonglong),
        ("OtherTransferCount", ctypes.c_ulonglong),
    ]


class _ExtendedLimitInfo(ctypes.Structure):
    _fields_ = [
        ("BasicLimitInformation", _BasicLimitInfo),
        ("IoInfo", _IoCounters),
        ("ProcessMemoryLimit", ctypes.c_size_t),
        ("JobMemoryLimit", ctypes.c_size_t),
        ("PeakProcessMemoryUsed", ctypes.c_size_t),
        ("PeakJobMemoryUsed", ctypes.c_size_t),
    ]


JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_JOB_MEMORY = 0x00000200
JobObjectExtendedLimitInformation = 9


class MemoryCap:
    """A per-child address-space cap enforced by the OS.

    Windows: a job object with JOB_OBJECT_LIMIT_PROCESS_MEMORY. The child
    cannot commit beyond the limit; allocation fails and the child dies,
    contained.

    POSIX: RLIMIT_AS via `preexec_fn`. Same intent, weaker guarantee (it
    bounds virtual address space, and a child that maps without touching
    can still fail oddly) — hence the warning rather than a silent
    fallback.

    `available()` is reported, not assumed: a caller must never believe a
    cap is in force when the platform refused to set one.
    """

    def __init__(self, cap_mb):
        self.cap_mb = int(cap_mb)
        self.mode = "none"
        self.job = None
        if os.name == "nt":
            self.job = ctypes.windll.kernel32.CreateJobObjectW(None, None)
            if self.job:
                info = _ExtendedLimitInfo()
                info.BasicLimitInformation.LimitFlags = (
                    JOB_OBJECT_LIMIT_PROCESS_MEMORY
                )
                info.ProcessMemoryLimit = self.cap_mb * MB
                ok = ctypes.windll.kernel32.SetInformationJobObject(
                    self.job,
                    JobObjectExtendedLimitInformation,
                    ctypes.byref(info),
                    ctypes.sizeof(info),
                )
                self.mode = "job-object" if ok else "none"
        else:
            import resource

            def _apply():
                limit = self.cap_mb * MB
                resource.setrlimit(resource.RLIMIT_AS, (limit, limit))

            self._apply = _apply
            self.mode = "rlimit-as"

    @property
    def available(self):
        return self.mode != "none"

    def preexec(self):
        if os.name == "nt":
            return None
        return self._apply

    def attach(self, process):
        """Pin a just-started child into the job. Windows only."""
        if os.name != "nt" or not self.job or not process:
            return False
        handle = ctypes.windll.kernel32.OpenProcess(0x001F0FFF, False, process.pid)
        if not handle:
            return False
        try:
            return bool(
                ctypes.windll.kernel32.AssignProcessToJobObject(
                    self.job, handle
                )
            )
        finally:
            ctypes.windll.kernel32.CloseHandle(handle)

    def close(self):
        if os.name == "nt" and self.job:
            ctypes.windll.kernel32.CloseHandle(self.job)
            self.job = None


# ----------------------------------------------------------------------
# the round
# ----------------------------------------------------------------------
class Leg:
    def __init__(self, symbol, mode, out_path):
        self.symbol = symbol
        self.mode = mode
        self.out_path = Path(out_path)
        self.process = None
        self.started = None
        self.pinned = False

    @property
    def label(self):
        return f"{self.symbol} {self.mode}"

    def command(self):
        return [
            sys.executable, "-X", "utf8", "-u",
            "-m", "tools.run_round_legs",
            "--symbol", self.symbol,
            "--mode", self.mode,
            "--out", str(self.out_path),
        ]

    def start(self, cap, log_dir):
        log = Path(log_dir) / f"{self.symbol}_{self.mode}.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        handle = log.open("w", encoding="utf-8")
        # CREATE_NO_PROCESS_WINDOW: a scheduled round must not flash eight
        # console windows at whoever is sitting at the machine.
        kwargs = {}
        if os.name == "nt":
            kwargs["creationflags"] = 0x08000000  # CREATE_NO_WINDOW
        self.process = subprocess.Popen(
            self.command(),
            cwd=str(ROOT),
            stdout=handle,
            stderr=subprocess.STDOUT,
            preexec_fn=cap.preexec(),
            **kwargs,
        )
        # Attach AFTER start: there is a sub-millisecond window before the
        # job pin lands. Documented rather than hidden — CreateProcess
        # suspended + ResumeThread would close it, at the cost of managing
        # thread handles this launcher otherwise never touches.
        self.pinned = cap.attach(self.process)
        self.started = time.time()

    def poll(self):
        return self.process.poll()

    def result(self):
        payload = None
        if self.out_path.exists():
            try:
                payload = json.loads(self.out_path.read_text(encoding="utf-8"))
            except (json.JSONDecodeError, OSError):
                payload = None
        row = None
        if isinstance(payload, list) and payload:
            row = payload[0]
        if row is None:
            row = {
                "symbol": self.symbol,
                "mode": self.mode,
                "error": f"no result written (exit {self.process.returncode})",
            }
        row["seconds"] = round(time.time() - self.started, 1)
        row["exit_code"] = self.process.returncode
        row["memory_capped"] = self.pinned
        return row


def run(legs, max_parallel, cap_mb, reserve_mb, log_dir, dry_run=False,
        poll_seconds=2.0):
    cap = MemoryCap(cap_mb)
    total_mb, _ = total_physical_mb()

    print("=" * 72)
    print(f"PARALLEL ROUND - {len(legs)} legs, max {max_parallel} at once")
    print(f"  per-leg memory cap : {cap_mb} MB ({cap.mode})")
    print(f"  admission reserve : {reserve_mb} MB free")
    print(f"  physical memory   : {total_mb} MB")
    print("=" * 72)
    if not cap.available:
        print(
            "  WARNING: no OS memory cap could be installed. Admission control "
            "still applies, but a single runaway leg is NOT contained. Do not "
            "raise --max-parallel on this platform."
        )
    if dry_run:
        for leg in legs:
            print(f"  would run: {leg.label} -> {' '.join(leg.command()[2:])}")
        return 0

    out_dir = ROOT / "data" / "backtests" / "parallel"
    pending = list(legs)
    running = []
    results = []
    started_at = time.time()

    while pending or running:
        # Admit as much as memory safely allows.
        while pending and len(running) < max_parallel:
            _, free_mb = total_physical_mb()
            committed = sum(
                process_working_set_mb(leg.process.pid) for leg in running
            )
            if free_mb < reserve_mb or (committed and committed + cap_mb > total_mb):
                if running:
                    print(
                        f"  holding: free {free_mb} MB < reserve {reserve_mb} MB "
                        f"(committed {committed} MB)"
                    )
                break
            leg = pending.pop(0)
            leg.start(cap, log_dir)
            running.append(leg)
            print(f"  started {leg.label} (pid {leg.process.pid})", flush=True)

        if not running:
            break

        time.sleep(poll_seconds)

        for leg in list(running):
            code = leg.poll()
            if code is None:
                continue
            running.remove(leg)
            row = leg.result()
            results.append(row)
            if "error" in row:
                print(
                    f"  FAILED  {leg.label}: {row['error']} "
                    f"(exit {code}, {row['seconds']}s)",
                    flush=True,
                )
            else:
                print(
                    f"  done    {leg.label}: {row.get('trades')} trades  "
                    f"WR {row.get('win_rate')}  PF {row.get('profit_factor')}  "
                    f"net {row.get('net_pnl')}  ({row['seconds']}s)",
                    flush=True,
                )

    cap.close()
    elapsed = time.time() - started_at
    out_dir.mkdir(parents=True, exist_ok=True)
    summary = out_dir / "parallel_round.json"
    summary.write_text(
        json.dumps(
            {
                "legs": len(legs),
                "max_parallel": max_parallel,
                "cap_mb": cap_mb,
                "cap_mode": cap.mode,
                "elapsed_seconds": round(elapsed, 1),
                "results": results,
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    ok = [r for r in results if "error" not in r]
    print()
    print(f"round finished in {elapsed / 60:.1f} min: "
          f"{len(ok)}/{len(legs)} legs produced a result")
    print(f"wrote {summary}")
    return 0 if len(ok) == len(legs) else 1


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--legs", default="all",
                    choices=("all", "swing", "scalp"))
    ap.add_argument("--leg", nargs=2, action="append", default=[],
                    metavar=("SYMBOL", "MODE"), help="explicit leg (repeatable)")
    ap.add_argument("--max-parallel", type=int, default=3)
    ap.add_argument("--cap-mb", type=int, default=1800,
                    help="per-leg address-space cap")
    ap.add_argument("--reserve-mb", type=int, default=1200,
                    help="free memory kept unallocated for the OS and the app")
    ap.add_argument("--log-dir", default=str(ROOT / "data" / "backtests" / "logs"))
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)

    if args.leg:
        legs = [Leg(s, m, ROOT / "data" / "backtests" / "parallel" /
                    f"{s}_{m}.json") for s, m in args.leg]
    else:
        if args.legs == "swing":
            selected = [x for x in DEFAULT_LEGS if x[1] == "SWING"]
        elif args.legs == "scalp":
            selected = [x for x in DEFAULT_LEGS if x[1] == "SCALP"]
        else:
            selected = list(DEFAULT_LEGS)
        legs = [
            Leg(s, m, ROOT / "data" / "backtests" / "parallel" / f"{s}_{m}.json")
            for s, m in selected
        ]

    return run(
        legs,
        max_parallel=max(1, args.max_parallel),
        cap_mb=args.cap_mb,
        reserve_mb=args.reserve_mb,
        log_dir=args.log_dir,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    raise SystemExit(main())
