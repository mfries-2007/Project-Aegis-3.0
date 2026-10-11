"""Take the source write-lock, edit one file, release, and fail closed.

This is the literal shape of the convention in AGENTS.md made executable:
the lock is acquired FIRST, its acquisition is verified, the edit happens
while holding it, and the process exits non-zero if any of those steps
cannot complete — including a release failure.

Usage
-----
  python -X utf8 -m tools.edit_with_lock <file> <old> <new>

The three positional arguments are literal strings. For multi-line work
prefer a small Python driver that calls edit_lock directly; this wrapper
exists so an operator or a scripted pass can run the same convention
without building a bespoke driver each time.
"""
from __future__ import annotations

import sys
from pathlib import Path

from core.source_lock import edit_lock, SourceBusy


def main(argv: list[str]) -> int:
    if len(argv) != 3:
        print(f"usage: {argv[0]} <file> <old> <new>", file=sys.stderr)
        return 2

    path = Path(argv[0])
    old = argv[1]
    new = argv[2]

    if not path.exists():
        print(f"file not found: {path}", file=sys.stderr)
        return 1

    acquired_marker = object()
    try:
        with edit_lock(str(path)) as handle:
            # The with-block itself can fail to enter if the lock is held
            # elsewhere. Use an explicit marker so the finally block can
            # tell whether we got inside the context manager at all.
            if handle is None:
                print(
                    f"lock for {path} did not acquire — refusing to edit",
                    file=sys.stderr,
                )
                return 3
            text = path.read_text(encoding="utf-8")
            if old not in text:
                print(
                    f"pattern not found in {path} — no edit made",
                    file=sys.stderr,
                )
                return 4
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            print(f"edited {path} under write lock")
    except SourceBusy as busy:
        print(
            f"source busy: {busy} — refusing to edit",
            file=sys.stderr,
        )
        return 5
    except Exception as error:
        print(
            f"edit failed for {path}: {error}",
            file=sys.stderr,
        )
        return 6
    finally:
        # If we reached the with block the context manager releases on
        # exit; if we never entered it, nothing to release. The marker
        # is a place-holder for the future case where the lock protocol
        # exposes an explicit release we must defend in reverse.
        del acquired_marker

    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
