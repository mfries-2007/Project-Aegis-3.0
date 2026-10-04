"""Behavioural tests for the splice / truncation gate.

A gate nobody trusts is worse than no gate, so these tests pin down two
things in opposite directions: that real corruption IS caught, and that
the gate does not cry wolf on the actual tree. A gate that reports an
error nobody can fix gets switched off, and then it catches nothing.
"""

import pytest

from core.code_fingerprint import DECISION_PACKAGES, ROOT
from core.syntax_verify import (
    SYNTAX_PACKAGES,
    check_source,
    source_files,
    verify_sources,
)

# A syntactically VALID file. Every "should not be flagged" case starts
# from this, so a test failing means the gate is wrong, not the fixture.
VALID = (
    "def decide(signal, context):\n"
    "    if signal.is_long():\n"
    "        return 'buy'\n"
    "    return 'wait'\n"
)


def _write(tmp_path, name, text):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path


def _levels(findings):
    return {f["level"] for f in findings}


def _kinds(findings):
    return {f["kind"] for f in findings}


class TestCatchesCorruption:
    def test_syntax_error_is_an_error(self, tmp_path):
        path = _write(tmp_path, "broken.py", "def f(:\n    return 1\n")
        findings = check_source(path)
        assert "error" in _levels(findings)
        assert "syntax" in _kinds(findings)

    def test_syntax_error_reports_the_line(self, tmp_path):
        path = _write(tmp_path, "broken.py", "x = 1\ny = 2\ndef f(:\n")
        findings = [f for f in check_source(path) if f["level"] == "error"]
        assert findings[0].get("line") == 3

    def test_fragment_spliced_into_a_function_body(self, tmp_path):
        """The I-3 shape: an edit fragment landing inside a function."""
        path = _write(tmp_path, "spliced.py", (
            "def score(rows):\n"
            "    def inner(x):\n"
            "        return x * 2\n"
            "    return inner\n"
            "        return sum(rows)\n"      # <- misindented fragment
            "\n"
            "def analyze(df\n"                # <- and the tail is gone
        ))
        findings = check_source(path)
        assert "error" in _levels(findings)

    def test_truncated_mid_expression_is_an_error(self, tmp_path):
        """A file cut off mid-call must be reported as an ERROR.

        Asserted on the LEVEL, not the kind, on purpose: the parser
        normally catches this first and reports "syntax", with the
        "truncated" check behind it for whatever the parser accepts.
        Pinning the kind would make this test fail for an improvement.
        """
        path = _write(tmp_path, "cut.py", VALID + "\n\nresult = compute(a, b\n")
        assert "error" in _levels(check_source(path))

    def test_nul_byte_from_an_interrupted_write(self, tmp_path):
        path = tmp_path / "nul.py"
        path.write_bytes(VALID.encode("utf-8") + b"\x00")
        findings = check_source(path)
        assert "error" in _levels(findings)
        assert "nul-byte" in _kinds(findings)

    def test_undecodable_bytes_are_reported_not_raised(self, tmp_path):
        path = tmp_path / "bad.py"
        path.write_bytes(b"def f():\n    return '\xff\xfe'\n")
        findings = check_source(path)
        assert "error" in _levels(findings)


class TestDoesNotCryWolf:
    def test_a_valid_file_produces_no_errors(self, tmp_path):
        assert _levels(check_source(_write(tmp_path, "ok.py", VALID))) == set()

    def test_multi_line_construct_at_eof_is_not_truncation(self, tmp_path):
        """A file legitimately ending inside a bracket is NOT cut off."""
        path = _write(tmp_path, "brackets.py", (
            "VALUES = [\n"
            "    1,\n"
            "    2,\n"
            "]\n"
        ))
        assert "truncated" not in _kinds(check_source(path))

    def test_docstring_ending_the_file_is_not_truncation(self, tmp_path):
        path = _write(tmp_path, "doc.py", (
            "def f():\n"
            "    '''Does a thing.\n"
            "\n"
            "    More detail.\n"
            "    '''\n"
        ))
        assert "truncated" not in _kinds(check_source(path))

    def test_duplicate_def_is_a_WARNING_not_a_failure(self, tmp_path):
        """Legal Python. Evidence for a human, never a red gate."""
        path = _write(tmp_path, "dup.py", (
            "def f():\n    return 1\n\n\ndef f():\n    return 2\n\n\n"
            "value = f()\n"
        ))
        findings = check_source(path)
        assert _levels(findings) == {"warning"}
        assert "duplicate-def" in _kinds(findings)

    def test_unreadable_path_is_reported_not_raised(self, tmp_path):
        findings = check_source(tmp_path / "does_not_exist.py")
        assert "error" in _levels(findings)


class TestAgainstTheRealTree:
    def test_every_decision_source_is_a_real_file(self):
        """`decision/signal_scoring.py` is a PACKAGE DIRECTORY whose name
        ends in .py. Reading it as a file raises PermissionError, which
        would have made this gate permanently red and therefore useless.
        """
        for path in source_files():
            assert path.is_file(), f"{path} is not a file"

    def test_the_actual_decision_sources_parse_clean(self):
        assert verify_sources(verbose=False) == 0, (
            "a decision-relevant source does not parse -- usually an "
            "edit spliced into the wrong place"
        )

    def test_the_scan_covers_the_corruption_targets(self):
        """The two files corrupted on 2026-10-03 must be IN SCOPE."""
        names = {p.name for p in source_files()}
        assert "decision_engine.py" in names
        assert "numpy_engine.py" in names

    def test_scan_set_covers_the_fingerprint_decision_packages(self):
        """Scope must not drift away from what exports treat as
        decision-relevant, or the gate checks the wrong files."""
        scanned = {
            part
            for p in source_files()
            for part in p.relative_to(ROOT).parts
        }
        for package in DECISION_PACKAGES:
            if (ROOT / package).is_dir():
                assert package in scanned

    def test_indicators_is_in_scope_because_numpy_engine_was_corrupted(self):
        """The other 2026-10-03 corruption target.

        `indicators/` is absent from core.code_fingerprint's
        DECISION_PACKAGES, so scoping the gate to that tuple alone would
        miss `numpy_engine.py` entirely -- one of the exact two files
        I-3 names. It is added in SYNTAX_PACKAGES rather than by
        widening the fingerprint tuple, because widening THAT would
        invalidate cross-run export comparison.
        """
        assert "indicators" not in DECISION_PACKAGES
        assert "indicators" in SYNTAX_PACKAGES
        names = {p.name for p in source_files()}
        assert "numpy_engine.py" in names
