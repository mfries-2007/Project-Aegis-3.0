"""Shared atomic-write helper for state files.

Writes to a temporary file first, then renames it atomically so that
readers never catch a zeroed or half-written state.  All callers of
truncate-then-write patterns for active_wallet, funding_goal, heartbeat
and touch_profile should use this instead.
"""

import os
from pathlib import Path


def atomic_write(path: Path, data: str, encoding: str = "utf-8"):
    """Write the text *data* to *path* atomically using temp-file + rename.

    Text only: the payload goes through a single ``f.write()``, so it must
    already be a ``str`` -- callers serialise first (``json.dumps``).  The
    old ``str | dict | list`` annotation was a lie: a dict reached
    ``write()`` and raised there instead of here.

    There is deliberately no ``mode`` argument.  Only truncate-then-write
    is atomic: with ``"a"`` the temporary file still starts empty, so an
    append would write the NEW text alone into the temp file and then
    rename it over the original -- silently deleting everything that was
    already there.  A parameter whose other legal value breaks the one
    promise this function makes is not a parameter, it is a trap.

    The file is first written to a temporary location in the same
    filesystem (so ``os.rename`` is atomic), then renamed over the
    target.  If the process crashes mid-write the original file is
    untouched; a reader will never see a zeroed or partial file.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".tmp" + path.suffix)
    try:
        with open(tmp_path, "w", encoding=encoding) as f:
            f.write(data)
        os.replace(tmp_path, path)
    except BaseException:
        # Clean up temp file if something went wrong
        try:
            tmp_path.unlink(missing_ok=True)
        except Exception:
            pass
        raise