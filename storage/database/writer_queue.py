"""One writer thread per database file, with a drainable queue.

WHY (2026-11-12)
----------------
Every thread used to write through its own SQLite connection and block on the
database's write lock. That made a caller's latency a function of whoever else
was writing -- and of the checkpoint, which can hold the lock for as long as it
takes to fold the log back in. Measured: 947 "database is locked" failures in
one run, and a 30 s busy_timeout on the trade path meant a checkpoint could
freeze the analysis tick for 30 s, which is worse for the GUI than failing fast.

Now every write for a given database file is queued to a single daemon thread
that is the only writer in the process. Callers wait on an event, never on the
SQLite lock, and a caller that cannot be served within its own timeout gets a
WriterBusy error instead of a frozen tick. Readers keep their own connections;
WAL lets them read while the writer works.

BACKLOG VISIBILITY (2026-11-13)
-------------------------------
Fire-and-forget writes make a backlog invisible until callers start timing out,
so the writer reports itself: every `STATS_EVERY` seconds it logs depth and job
latency, and a depth over `WARN_DEPTH` is logged the moment it happens.

SHUTDOWN (2026-11-13)
---------------------
A queued write that the process never ran is data loss with no error anywhere.
`drain()` blocks until the queue is empty and nothing is in flight; the app
calls it from aboutToQuit before it closes, and `shutdown()` drains and stops
the thread.

Each job gets a short-lived connection: the queue is what serialises writes, so
the connection itself does not have to live forever (and a connection held open
on a temp file makes the file undeletable on Windows, which tests do).
"""

from __future__ import annotations

import queue
import sqlite3
import threading
import time
from collections import deque
from pathlib import Path

# busy_timeout / journal_size_limit only. journal_mode is deliberately NOT here:
# issuing `PRAGMA journal_mode=WAL` on a database that is already WAL still takes
# a lock, and a writer that does that at the front of every job can sit behind a
# running app (measured: the first trade write timed out at 2 s on it). The mode
# is set below, once, only if it is not already WAL.
BASE_PRAGMAS = (
    "PRAGMA busy_timeout=30000",
    "PRAGMA journal_size_limit=8388608",
)

DEFAULT_TIMEOUT = 10.0
STATS_EVERY = 60.0      # seconds between backlog lines
WARN_DEPTH = 8          # a backlog worth a warning line the moment it appears


class WriterBusy(RuntimeError):
    """The write queue did not reach this job within the caller's timeout."""


class DbWriter:
    def __init__(self, path: str):
        self.path = path
        self.name = Path(path).name
        self._queue: queue.Queue = queue.Queue()
        self._condition = threading.Condition()
        self._inflight = 0
        self._closing = False
        self._latencies = deque(maxlen=200)
        self._last_stats = time.monotonic()
        self._warned_at = 0
        self._pending = {}
        self.stats = {"jobs": 0, "busy": 0, "errors": 0, "max_ms": 0.0}
        self._thread = threading.Thread(
            target=self._run,
            name=f"dbwriter:{self.name}",
            daemon=True,
        )
        self._thread.start()

    # ---------------------------------------------------------------- public
    @property
    def depth(self) -> int:
        return self._queue.qsize()

    def submit_async(self, job, key=None, span=None):
        """Hand the job to the writer and return immediately.

        For background collection: the caller has nothing useful to do with the
        result, and waiting is what turned a queued batch into a 10 s stall.

        SUPERSEDING (2026-11-13): measured 215 ms per 999-row persist under a
        live app (~4.6 jobs/s) against a collector that produces more than that,
        so the queue grew to depth 64 and the archive fell behind -- which then
        triggered re-fetches, producing more writes. If a new batch for the same
        (symbol, resolution) covers the time span of one still queued, the older
        one is redundant: INSERT OR REPLACE of a superset writes the same rows.
        Those jobs are cancelled and skipped instead of being run.
        """
        if self._closing:
            raise WriterBusy(f"{self.name}: writer is shutting down")
        box = {}
        if key is not None and span is not None:
            with self._condition:
                for previous_span, previous_box in self._pending.get(key, []):
                    if previous_span[0] >= span[0] and previous_span[1] <= span[1]:
                        previous_box["cancelled"] = True
                        self.stats["superseded"] = self.stats.get("superseded", 0) + 1
                self._pending[key] = [(span, box)]
        self._enqueue(job, box, threading.Event())

    def submit(self, job, timeout: float = DEFAULT_TIMEOUT):
        """Run `job(connection)` on the writer thread; raise if it cannot start."""
        if self._closing:
            raise WriterBusy(f"{self.name}: writer is shutting down")
        box = {}
        done = threading.Event()
        self._enqueue(job, box, done)
        if not done.wait(timeout):
            self.stats["busy"] += 1
            raise WriterBusy(
                f"{self.name}: write queue did not start the job "
                f"within {timeout:.2f}s (depth {self.depth})"
            )
        error = box.get("error")
        if error is not None:
            raise error
        return box.get("result")

    def drain(self, timeout: float = 30.0) -> bool:
        """Block until every queued job has run. False on timeout."""
        deadline = time.monotonic() + timeout
        with self._condition:
            while True:
                if self._queue.empty() and self._inflight == 0:
                    return True
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    return False
                self._condition.wait(min(remaining, 0.1))

    def shutdown(self, timeout: float = 30.0) -> bool:
        """Drain, then stop the writer thread."""
        drained = self.drain(timeout)
        self._closing = True
        self._queue.put((None, {}, threading.Event()))
        self._thread.join(timeout=5.0)
        return drained

    # --------------------------------------------------------------- internal
    def _enqueue(self, job, box, done):
        with self._condition:
            self._inflight += 1
        self._queue.put((job, box, done))
        depth = self._queue.qsize()
        now = time.monotonic()
        if depth >= WARN_DEPTH and now - self._warned_at > 30.0:
            self._warned_at = now
            self._log(f"backlog depth={depth} (warn threshold {WARN_DEPTH})")

    def _log(self, message: str):
        print(f"[WRITER] {self.name}: {message}", flush=True)

    def _report(self):
        now = time.monotonic()
        if now - self._last_stats < STATS_EVERY:
            return
        self._last_stats = now
        latencies = sorted(self._latencies)
        if latencies:
            p50 = latencies[len(latencies) // 2]
            p95 = latencies[min(len(latencies) - 1, int(len(latencies) * 0.95))]
        else:
            p50 = p95 = 0.0
        self._log(
            f"jobs={self.stats['jobs']} depth={self.depth} inflight={self._inflight} "
            f"p50={p50:.0f}ms p95={p95:.0f}ms max={self.stats['max_ms']:.0f}ms "
            f"busy={self.stats['busy']} errors={self.stats['errors']} "
            f"superseded={self.stats.get('superseded', 0)}"
        )

    def _run(self):
        while True:
            job, box, done = self._queue.get()
            if job is None:                       # shutdown sentinel
                with self._condition:
                    self._inflight = max(0, self._inflight - 1)
                    self._condition.notify_all()
                return

            if box.get("cancelled"):
                with self._condition:
                    self._inflight = max(0, self._inflight - 1)
                    self._condition.notify_all()
                done.set()
                continue

            started = time.perf_counter()
            connection = None
            try:
                connection = sqlite3.connect(
                    self.path,
                    timeout=30.0,
                    check_same_thread=False,
                )
                try:
                    mode = connection.execute("PRAGMA journal_mode").fetchone()[0]
                    if str(mode).lower() != "wal":
                        connection.execute("PRAGMA journal_mode=WAL")
                except sqlite3.Error:
                    pass
                for pragma in BASE_PRAGMAS:
                    try:
                        connection.execute(pragma)
                    except sqlite3.Error:
                        pass
                box["result"] = job(connection)
            except BaseException as exc:                  # reported to the caller
                box["error"] = exc
            finally:
                if connection is not None:
                    try:
                        connection.close()
                    except sqlite3.Error:
                        pass
                elapsed = (time.perf_counter() - started) * 1000.0
                self.stats["jobs"] += 1
                self.stats["max_ms"] = max(self.stats["max_ms"], elapsed)
                self._latencies.append(elapsed)
                if box.get("error") is not None:
                    self.stats["errors"] += 1
                with self._condition:
                    self._inflight = max(0, self._inflight - 1)
                    self._condition.notify_all()
                done.set()
                self._report()


_WRITERS = {}
_WRITERS_LOCK = threading.Lock()


def writer_for(path) -> DbWriter:
    """The process's single writer for this database file."""
    key = str(Path(str(path)).resolve()).lower()
    with _WRITERS_LOCK:
        writer = _WRITERS.get(key)
        if writer is None:
            writer = DbWriter(str(Path(str(path)).resolve()))
            _WRITERS[key] = writer
        return writer


def drain_writers(timeout: float = 30.0) -> bool:
    """Flush every writer in this process. Called on shutdown."""
    drained = True
    with _WRITERS_LOCK:
        writers = list(_WRITERS.values())
    for writer in writers:
        if not writer.drain(timeout):
            drained = False
            print(f"[WRITER] {writer.name}: drain timed out at depth {writer.depth}", flush=True)
    return drained


def shutdown_writers(timeout: float = 30.0) -> bool:
    drained = True
    with _WRITERS_LOCK:
        writers = list(_WRITERS.values())
        _WRITERS.clear()
    for writer in writers:
        if not writer.shutdown(timeout):
            drained = False
    return drained
