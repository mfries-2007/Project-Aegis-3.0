"""One writer thread per database file.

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

Each job gets a short-lived connection: the queue is what serialises writes, so
the connection itself does not have to live forever (and a connection held open
on a temp file makes the file undeletable on Windows, which tests do).
"""

from __future__ import annotations

import queue
import sqlite3
import threading
import time
from pathlib import Path

# Applied to every writer connection before the job runs. journal_mode is set
# here too because it is per-database-file state and the writer must not inherit
# whatever a reader happened to open with.
# journal_mode is deliberately NOT in this list: issuing `PRAGMA
# journal_mode=WAL` on a database that is already WAL still takes a lock, and a
# writer that does that at the front of every job can sit behind a running app
# (measured: the first trade write timed out at 2 s on it). The mode is set
# once below only if it is not already WAL.
BASE_PRAGMAS = (
    "PRAGMA busy_timeout=30000",
    "PRAGMA journal_size_limit=8388608",
)

# Long enough to absorb a checkpoint, short enough that a wedged database
# surfaces as an error instead of a hung process. The trade path passes its own
# much shorter timeout.
DEFAULT_TIMEOUT = 10.0


class WriterBusy(RuntimeError):
    """The write queue did not reach this job within the caller's timeout."""


class DbWriter:
    def __init__(self, path: str):
        self.path = path
        self._queue: queue.Queue = queue.Queue()
        self.stats = {"jobs": 0, "busy": 0, "errors": 0, "max_ms": 0.0}
        self._thread = threading.Thread(
            target=self._run,
            name=f"dbwriter:{Path(path).name}",
            daemon=True,
        )
        self._thread.start()

    def submit_async(self, job):
        """Hand the job to the writer and return immediately.

        For background collection: the caller has nothing useful to do with the
        result, and waiting is what turned a queued batch into a 10 s stall.
        """
        self._queue.put((job, {}, threading.Event()))

    def submit(self, job, timeout: float = DEFAULT_TIMEOUT):
        """Run `job(connection)` on the writer thread; raise if it cannot start."""
        box = {}
        done = threading.Event()
        self._queue.put((job, box, done))
        if not done.wait(timeout):
            self.stats["busy"] += 1
            raise WriterBusy(
                f"{Path(self.path).name}: write queue did not start the job "
                f"within {timeout:.2f}s"
            )
        error = box.get("error")
        if error is not None:
            raise error
        return box.get("result")

    def _run(self):
        while True:
            job, box, done = self._queue.get()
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
                if box.get("error") is not None:
                    self.stats["errors"] += 1
                done.set()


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
