"""Shared mtime-cached JSON reader for learning-layer artifacts.

One owner for the read pattern that decision/regime_evidence.py,
decision/decay_gate.py, and learning/periodicity.py had each
hand-rolled: stat the artifact, reuse the parsed object while the file
is unchanged, re-read on change, and fail open — a missing or malformed
file yields None (the consumer then runs without its layer), never an
exception.

The cache is keyed on (path, mtime_ns) of the file passed to `load`,
so tests can monkeypatch a module's PATH constant and get fresh reads,
one instance can safely serve two different artifacts, and unchanged
files are never re-read. Extractor: when provided, it projects the
parsed document (e.g. `data.get("groups")`); when it returns None or
raises, the load fails open to None like any other failure.
"""

from __future__ import annotations

import json
import os
from pathlib import Path


class MtimeJsonCache:
    """mtime-keyed cache for one JSON artifact. Not shared global state:
    each consumer owns its instance, so two layers reading different
    files can never evict each other and tests reset per module."""

    __slots__ = ("_key", "_value")

    def __init__(self):
        self._key = None
        self._value = None

    def load(self, path, extract=None):
        """Parsed artifact (or extractor projection) for `path`.

        Returns None when the file is missing, unreadable, malformed,
        or the extractor rejects it. Never raises.
        """
        path = Path(path)
        try:
            key = (str(path), os.stat(path).st_mtime_ns)
        except OSError:
            return None
        if self._key == key and self._value is not None:
            return self._value
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._key = key
            self._value = None
            return None
        if extract is not None:
            try:
                data = extract(data)
            except Exception:  # noqa: BLE001 - fail open on bad projections
                self._key = key
                self._value = None
                return None
            if data is None:
                self._key = key
                self._value = None
                return None
        self._key = key
        self._value = data
        return data

    def reset(self):
        """Forget the cached value (test hook)."""
        self._key = None
        self._value = None
