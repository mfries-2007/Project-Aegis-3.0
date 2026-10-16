"""Are the dependencies pinned, and does the environment match the pins?

    python -X utf8 tools/requirements_pinned.py
    python -X utf8 tools/requirements_pinned.py --json
    python -X utf8 tools/requirements_pinned.py --requirements path/to/file

WHY THIS EXISTS
---------------
`requirements.txt` asked for `>=` minimums. A range is not a specification:
every CI run and every operator installed whatever was newest that day, so
"it passed on my machine" could not be reproduced and a dependency could
change a money figure with no diff to review. The XRP 30d re-run on
2026-10-13 is the same lesson on the data side: when an input moves, the
output moves, and the comparison needs the input named.

The pins record the versions this tree was last verified against, and this
tool is the check that the pins and the environment still agree.

WHAT IT CHECKS
--------------
  1. every requirement line is an exact `==` pin (no >=, ~=, *, or >);
  2. every pin resolves in the running environment;
  3. the installed version EQUALS the pin (not merely satisfies it);
  4. nothing pinned is missing from the environment.

LIMIT: this checks the lines in the file. It cannot see a transitive
dependency that moved underneath a pin, because that version is not
written down anywhere yet. The count of lines checked is printed with the
verdict so a file that shrank to two pins cannot look the same as a
thorough one.

EXIT CODES
----------
0 = every line is an exact pin and the environment matches it.
1 = at least one line is unpinned, unsatisfied, or drifted.
2 = the requirements file could not be read.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

PIN_RE = re.compile(r"^(?P<name>[A-Za-z0-9_.\-]+)(?:\[[^\]]+\])?==(?P<pin>[^\s;]+)")
ANY_SPEC_RE = re.compile(r"^(?P<name>[A-Za-z0-9_.\-]+)(?:\[[^\]]+\])?\s*(?P<op>[<>=!~]|@)")


def parse(text):
    """Yield (line_number, name, pin) for requirement lines."""
    for number, raw in enumerate(text.splitlines(), 1):
        line = raw.split("#", 1)[0].strip()
        if not line:
            continue
        match = PIN_RE.match(line)
        if match:
            yield number, match.group("name"), match.group("pin"), True
            continue
        other = ANY_SPEC_RE.match(line)
        if other:
            yield number, other.group("name"), line, False
            continue
        # A bare name is unpinned too.
        yield number, line, line, False


def check(path: Path):
    """Return (problems, checked_count) for one requirements file.

    The count is returned alongside the problems rather than derived from
    them: `len(problems)` reads 0 both for a clean file and for a file that
    was never parsed, and those two results must not print the same.
    """
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as error:
        raise FileNotFoundError(f"{path}: {error}") from error

    results = []
    checked = 0
    for number, name, pin, pinned in parse(text):
        checked += 1
        if not pinned:
            results.append(
                {
                    "line": number,
                    "name": name,
                    "pin": pin,
                    "state": "unpinned",
                    "detail": "not an exact == pin, so two installs can differ",
                }
            )
            continue
        try:
            installed = version(name)
        except PackageNotFoundError:
            results.append(
                {
                    "line": number,
                    "name": name,
                    "pin": pin,
                    "state": "missing",
                    "detail": "pinned but not installed",
                }
            )
            continue
        if installed != pin:
            results.append(
                {
                    "line": number,
                    "name": name,
                    "pin": pin,
                    "installed": installed,
                    "state": "drifted",
                    "detail": f"pin says {pin}, environment has {installed}",
                }
            )
    return results, checked


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Require exact dependency pins that match the environment.",
    )
    parser.add_argument("--requirements", default=None)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = Path(__file__).resolve().parent.parent
    path = Path(args.requirements) if args.requirements else root / "requirements.txt"

    try:
        problems, checked = check(path)
    except FileNotFoundError as error:
        print(f"requirements_pinned: {error}")
        return 2

    bad = problems

    if args.json:
        print(json.dumps(
            {"path": str(path), "checked": checked,
             "problems": bad, "clean": not bad},
            indent=2, sort_keys=True,
        ))
    else:
        print(f"dependency pins: {path}")
        print(f"  {checked} requirement line(s) checked")
        for item in bad:
            print(f"  line {item['line']}: {item['name']} "
                  f"[{item['state']}] {item['detail']}")
        if not bad:
            print("  every pin is exact and matches the environment")

    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
