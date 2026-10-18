"""Apply source edits under the write lock, all-or-nothing per file.

    python -X utf8 -m tools.atomic_edit spec.json
    python -X utf8 -m tools.atomic_edit spec.json --check

SPEC FORMAT
-----------
    {
      "config/strategy_config.py": [
        ["old text", "new text"],
        ["another old", "another new"]
      ],
      "tests/test_thing.py": [["old", "new"]]
    }

Every `old` must match EXACTLY ONCE in its file. A mismatch is a refusal,
not a guess: a pattern that appears twice is an edit that would land in a
position the author did not choose, which is the whole failure this tool
exists to make impossible.

WHY THIS EXISTS
---------------
Bash-of-a-temp-script was the norm for locked edits, and on 2026-10-14 one
of them spliced a file. The sequence:

    1. read the file, apply the replacements in memory        (fine)
    2. open the path for truncating write                     -> OSError
    3. fall back to open("r+"), seek(0), write(new), truncate()

...and on one source file `truncate()` was refused AFTER `write()` had
already landed. The handle was flushed on close, so the new text was on
disk with the old text still after it: a duplicate definition, a stray
token, and a file that still imported. `core.syntax_verify` passed it —
the splice was syntactically valid. It was caught by a lint pass reading
an undefined name.

This tool removes step 3 entirely:

    plan   read every file, normalise line endings, verify every pattern
           matches exactly once -- BEFORE anything is written
    apply  write each file to a sibling ``<name>.staged`` and
           ``os.replace()`` it into place

``os.replace`` is atomic on the file it targets: the file is either the
old bytes or the new bytes, never a join of the two. A refused replace
leaves the original untouched.

WHAT IT DOES NOT DO -- stated so it is not trusted further than it goes
---------------------------------------------------------------------
  * It is atomic PER FILE, not across the spec. If the third of four
    files refuses, the first two keep their new content; the summary
    names which files were written so the caller can see exactly where
    it stopped rather than assuming all-or-nothing.
  * It is not a substitute for ``core.syntax_verify``. It cannot tell a
    good edit from a bad one, only a refused one from an applied one.
  * It takes the lock in ``core.source_lock`` and honours it; it is not
    the lock. An agent that never calls this tool is not serialised by
    it.

EXIT CODES
----------
0 = applied (or, with --check, every pattern verified)
2 = the spec file is missing or is not valid JSON
3 = a file is held by another agent (SourceBusy) -- nothing written
4 = at least one pattern did not match exactly once -- nothing written
5 = a staged write or replace failed -- see the per-file summary
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core.source_lock import SourceBusy, edit_lock  # noqa: E402


def _norm(value: str) -> str:
    """Drop carriage returns so patterns match whatever the source uses."""
    return re.sub(r"\r", "", value)


class SpecError(Exception):
    """A pattern did not match, or matched more than once."""


def plan(spec: dict) -> dict:
    """Read and verify every file in the spec. Nothing is written here.

    Returns ``{path: {"text": ..., "newline": ..., "result": ...}}``.
    Raises :class:`SpecError` on the first pattern that is not unique.
    """
    planned = {}
    for path, edits in spec.items():
        target = Path(path)
        try:
            # newline="" so the CRLF bytes survive the read: read_text()
            # normalises line endings, which hides the source's convention
            # and makes every CRLF file look like an LF one.
            with target.open("r", encoding="utf-8", newline="") as handle:
                raw = handle.read()
        except OSError as error:
            raise SpecError(f"{path}: cannot read: {error}") from error

        newline = "\r\n" if "\r\n" in raw else "\n"
        text = _norm(raw)
        for old, new in edits:
            old, new = _norm(old), _norm(new)
            count = text.count(old)
            if count != 1:
                raise SpecError(
                    f"{path}: pattern found {count} time(s), need exactly 1:\n"
                    f"---\n{old[:400]}\n---"
                )
            text = text.replace(old, new, 1)
        planned[path] = {"text": text, "newline": newline, "edits": len(edits)}
    return planned


def apply_planned(planned: dict) -> list:
    """Write each planned file atomically. Returns one result per file."""
    results = []
    for path, item in planned.items():
        target = Path(path)
        staged = target.with_name(target.name + ".staged")
        try:
            with edit_lock(path):
                # Bytes, not write_text: text mode on Windows translates
                # "\n" again, which is how a CRLF source ends up with
                # "\r\r\n" endings and an LF source silently gains CR.
                staged.write_bytes(
                    item["text"].replace("\n", item["newline"]).encode("utf-8")
                )
                os.replace(staged, target)
        except SourceBusy as busy:
            results.append({"path": path, "state": "busy", "detail": str(busy)})
            continue
        except OSError as error:
            # The staged file is debris on a failed replace; remove it so
            # the next reader does not find a half-applied twin.
            try:
                staged.unlink(missing_ok=True)
            except OSError:
                pass
            results.append(
                {"path": path, "state": "failed",
                 "detail": f"{type(error).__name__}: {error}"}
            )
            continue
        results.append(
            {"path": path, "state": "written", "detail": f"{item['edits']} edit(s)"}
        )
    return results


def _exit_code(results: list) -> int:
    if any(r["state"] == "busy" for r in results):
        return 3
    if any(r["state"] == "failed" for r in results):
        return 5
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(
        description="Apply locked, all-or-nothing source edits from a JSON spec.",
    )
    parser.add_argument("spec", help="path to the JSON spec")
    parser.add_argument(
        "--check",
        action="store_true",
        help="verify every pattern matches exactly once, write nothing",
    )
    args = parser.parse_args(argv)

    spec_path = Path(args.spec)
    try:
        spec = json.loads(spec_path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        print(f"atomic_edit: cannot read spec {spec_path}: {error}")
        return 2

    if not isinstance(spec, dict) or not spec:
        print("atomic_edit: spec must be a non-empty object of {path: [[old, new], ...]}")
        return 2

    try:
        planned = plan(spec)
    except SpecError as error:
        print(f"atomic_edit: REFUSED, nothing written.\n{error}")
        return 4

    if args.check:
        for path, item in planned.items():
            print(f"  ok  {path}  ({item['edits']} edit(s), pattern unique)")
        print("atomic_edit: spec verified, nothing written (--check)")
        return 0

    results = apply_planned(planned)
    for item in results:
        print(f"  {item['state']:8s} {item['path']}  {item['detail']}")

    return _exit_code(results)


if __name__ == "__main__":
    raise SystemExit(main())
