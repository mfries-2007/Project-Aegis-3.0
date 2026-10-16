"""Static secret scan: does any source file carry a live credential?

    python -X utf8 tools/secret_scan.py
    python -X utf8 tools/secret_scan.py --json
    python -X utf8 tools/secret_scan.py --root some/dir

WHY THIS EXISTS
---------------
`.github/workflows/tests.yml` shipped a scan that printed `::warning` for
any `.py` line containing both "key" and "secret" and then exited 0 no
matter what it found. A check that cannot fail is not a gate: it reported
a clean tree and a leaked key identically. Measured on 2026-10-14 it
matched 80 lines, 79 of them inside a vendored `.kronos_env` and none of
them a credential.

WHAT IT CATCHES
---------------
Two shapes, both high-signal and both cheap to check:

  * a provider-shaped credential anywhere on a line -- sk-, gh[pousr]_,
    AKIA, AIza, xox*, and a PEM private-key header;
  * a 24+ character literal with no whitespace assigned to a secret-shaped
    name (api_key, client_secret, token, passphrase, password, ...).

Placeholders are NOT findings: your_key_here, xxx, <token>, REDACTED,
changeme, example, dummy, and anything read from the environment or built
by a format string rather than written as a literal. Neither are names
that merely CONTAIN one of those words but describe metadata --
`token_type`, `key_name`, `password_length` -- because those hold labels,
not credentials.

A fixture that genuinely needs a credential-shaped string says so on the
line: `# pragma: allowlist secret`. The marker is read from the line
itself, so a test cannot silence the whole file, and an intentional
credential cannot look like an accidental one.

WHAT IT DOES NOT CATCH -- stated so a green result is read correctly
-------------------------------------------------------------------
  * a secret in non-source data (a candle dump, a log, a json export);
  * a credential assembled at runtime from pieces;
  * a key that was committed and then removed. This scans the WORKING
    TREE, so a deleted key is invisible here and still in the history.
    Rotation is the only fix for that one. What this tool does is stop the
    next one being added.

WHAT IT SKIPS, AND WHY THAT IS PRINTED
--------------------------------------
Vendored runtimes and generated trees are not our source: `.git`, `.venv`,
`.kronos_env`, `Python/` (this tree carries a copied CPython install),
`_internal/`, `build/`, `dist/`, `node_modules`, caches, and the generated
`data/`, `logs/`, `backtest_archive/` trees. The skipped top-level names
are printed with the result rather than dropped silently, so a scan that
examined almost nothing cannot look the same as a scan that examined
everything.

EXIT CODES
----------
0 = no credential-shaped literal found.
1 = at least one finding, each printed as file:line with its reason.
2 = the tree could not be walked.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

SKIP_DIRS = {
    ".git",
    ".venv",
    ".kronos_env",
    ".freebuff",
    "__pycache__",
    "node_modules",
    "site-packages",
    ".mypy_cache",
    ".pytest_cache",
    ".ruff_cache",
    # Vendored runtime / packaging copies, and generated trees.
    "Python",
    "_internal",
    "build",
    "dist",
    "data",
    "data_instances",
    "logs",
    "backtest_output",
    "backtest_archive",
}

SCANNED_SUFFIXES = (".py", ".toml", ".cfg", ".ini", ".yml", ".yaml")

# A name that promises a credential...
NAME_RE = re.compile(
    r"(?i)\b([a-z0-9_]*(?:secret|token|passphrase|password|api_?key"
    r"|private_key|access_key)[a-z0-9_]*)\s*[:=]\s*(.+?)\s*$"
)

# ...but a name that only describes one. These hold labels and counts, and
# `token_type = "Content-Type"` is not a leaked credential.
METADATA_SUFFIXES = (
    "_type",
    "_name",
    "_length",
    "_len",
    "_count",
    "_index",
    "_path",
    "_format",
    "_kind",
    "_label",
    "_header",
    "_url",
    "_uri",
)

LITERAL_RE = re.compile(r"""^[rubfRUBF]*['"](?P<value>[^'"]+)['"]\s*,?\s*(?:#.*)?$""")

PROVIDER_RE = re.compile(
    r"(?i)("
    r"sk-[A-Za-z0-9_\-]{16,}"
    r"|gh[pousr]_[A-Za-z0-9]{20,}"
    r"|AKIA[0-9A-Z]{16}"
    r"|AIza[0-9A-Za-z_\-]{30,}"
    r"|xox[baprs]-[A-Za-z0-9\-]{10,}"
    r"|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r")"
)

PLACEHOLDER_RE = re.compile(
    r"(?i)^("
    r"your[a-z0-9_\-]*|my[a-z0-9_\-]*|the[a-z0-9_\-]*|example[a-z0-9_\-]*"
    r"|sample[a-z0-9_\-]*|dummy[a-z0-9_\-]*|fake[a-z0-9_\-]*|test[a-z0-9_\-]*"
    r"|placeholder[a-z0-9_\-]*|redacted|changeme|change_me|todo|none|null"
    r"|x{3,}|\.{3,}|<[^>]*>|\$\{[^}]*\}|\{\{[^}]*\}\}|%[a-z]"
    r")$"
)

# A value that is computed rather than pasted: no literal to leak.
DERIVED_MARKERS = (
    "os.environ",
    "os.getenv",
    "getenv(",
    "environ[",
    "%s",
    "{}",
    'f"',
)

MIN_LITERAL_LENGTH = 24

# A line that says, in the line, that it means to carry this string.
ALLOW_MARKER = "pragma: allowlist secret"


def _iter_files(root: Path, skipped=None):
    """Yield scannable files, recording pruned top-level names in `skipped`.

    `skipped` is passed in and mutated rather than returned alongside each
    file: a tree whose ONLY content is inside pruned directories yields no
    files at all, so a caller that only saw the names on a yield would
    report that nothing was skipped and nothing was scanned.
    """
    if skipped is None:
        skipped = set()
    for current, dirnames, filenames in os.walk(root):
        here = Path(current)
        kept = []
        for name in dirnames:
            if name in SKIP_DIRS:
                if here == root:
                    skipped.add(name)
                continue
            kept.append(name)
        dirnames[:] = kept
        for filename in filenames:
            if filename.endswith(SCANNED_SUFFIXES) or filename.startswith(".env"):
                yield here / filename


def scan_line(line: str):
    """Findings on one line, as reason strings; empty when clean."""
    findings = []

    if ALLOW_MARKER in line:
        return findings

    provider = PROVIDER_RE.search(line)
    if provider:
        findings.append(
            f"provider-shaped credential: {provider.group(1)[:12]}..."
        )
        return findings

    match = NAME_RE.search(line)
    if not match:
        return findings
    name, raw_value = match.group(1), match.group(2)
    if name.lower().endswith(METADATA_SUFFIXES):
        return findings

    value_match = LITERAL_RE.match(raw_value)
    if not value_match:
        return findings
    value = value_match.group("value")

    if any(marker in raw_value for marker in DERIVED_MARKERS):
        return findings
    if PLACEHOLDER_RE.match(value):
        return findings
    if value.startswith(("./", "/", "http", "postgres", "sqlite", "redis")):
        return findings
    if len(value) < MIN_LITERAL_LENGTH or " " in value:
        return findings
    findings.append(
        f"{len(value)}-char literal assigned to secret-shaped name {name!r}"
    )
    return findings


def scan(root: Path):
    findings = []
    scanned = 0
    skipped = set()
    for path in _iter_files(root, skipped):
        try:
            text = path.read_text(encoding="utf-8", errors="ignore")
        except OSError as error:
            findings.append(
                {
                    "path": str(path),
                    "line": 0,
                    "reason": f"unreadable: {type(error).__name__}",
                }
            )
            continue
        scanned += 1
        for number, line in enumerate(text.splitlines(), 1):
            for reason in scan_line(line):
                findings.append(
                    {
                        "path": str(path.relative_to(root)),
                        "line": number,
                        "reason": reason,
                    }
                )
    return findings, scanned, sorted(skipped)


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Fail on credential-shaped literals in source.",
    )
    parser.add_argument("--root", default=None,
                        help="tree to scan (default: the project root)")
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)

    root = (
        Path(args.root).resolve()
        if args.root
        else Path(__file__).resolve().parent.parent
    )
    if not root.is_dir():
        print(f"secret_scan: not a directory: {root}")
        return 2

    findings, scanned, skipped = scan(root)

    if args.json:
        print(json.dumps(
            {
                "root": str(root),
                "files_scanned": scanned,
                "skipped_top_level": skipped,
                "findings": findings,
                "clean": not findings,
            },
            indent=2,
            sort_keys=True,
        ))
    else:
        print(f"secret scan: {scanned} file(s) under {root}")
        if skipped:
            print(f"  skipped top-level: {', '.join(skipped)}")
        if findings:
            for item in findings:
                print(f"  {item['path']}:{item['line']}: {item['reason']}")
        else:
            print("  no credential-shaped literal found")

    return 1 if findings else 0


if __name__ == "__main__":
    raise SystemExit(main())
