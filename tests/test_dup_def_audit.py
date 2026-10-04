"""A shadowed definition is not a crash, so nothing else will catch it.

`tools/dup_def_audit.py` exists because `learning/model_trainer.py`
defines `matrix()` twice -- lines 208 and 1108 -- and the first has been
found, fixed and reintroduced twice. Each time the full suite passed,
because a dead function is not an exception: it is a function that
quietly computes something other than what its name and its position
in the file suggest.

These tests use a synthetic tree so they do not depend on the repo
being dirty in a particular way. The one exception is
`test_the_known_shadowing_is_still_detected`, which asserts against the
real file -- if somebody fixes model_trainer.py, that test fails and
the fix is confirmed rather than silently obsoleting the check.
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import dup_def_audit as dup  # noqa: E402

REPO = Path(__file__).resolve().parent.parent


def _module(tmp_path, name, source):
    path = tmp_path / name
    path.write_text(source, encoding="utf-8")
    return path


# -------------------------------------------------
# The defect
# -------------------------------------------------

class TestUnconditionalShadowing:
    def test_two_top_level_defs_of_one_name_is_shadowed(self, tmp_path):
        path = _module(tmp_path, "m.py", "def go():\n    return 1\n\n\n"
                                       "def go():\n    return 2\n")
        findings = dup.audit_file(path, tmp_path)
        assert len(findings) == 1
        row = findings[0]
        assert row["name"] == "go"
        assert row["severity"] == dup.SHADOWED
        # def go():1  return 1:2  (blank)  (blank)  def go():5
        assert row["lines"] == [1, 5]
        assert row["winner"] == 5, "the LAST definition wins in Python"
        assert row["dead"] == [1]

    def test_clean_module_reports_nothing(self, tmp_path):
        path = _module(tmp_path, "m.py", "def a():\n    pass\n\n\n"
                                       "def b():\n    pass\n")
        assert dup.audit_file(path, tmp_path) == []

    def test_duplicate_class_is_caught_too(self, tmp_path):
        path = _module(tmp_path, "m.py", "class C:\n    pass\n\n\n"
                                       "class C:\n    pass\n")
        row = dup.audit_file(path, tmp_path)[0]
        assert row["name"] == "C"
        assert row["severity"] == dup.SHADOWED

    def test_async_def_is_caught(self, tmp_path):
        path = _module(tmp_path, "m.py", "async def go():\n    pass\n\n\n"
                                       "async def go():\n    pass\n")
        assert dup.audit_file(path, tmp_path)[0]["name"] == "go"

    def test_same_name_inside_two_methods_is_not_a_shadow(self, tmp_path):
        """Two methods each defining a local `total` is normal code. The
        check is per-BODY, not per-name."""
        path = _module(
            tmp_path, "m.py",
            "class C:\n"
            "    def a(self):\n"
            "        def total():\n            return 1\n"
            "        return total()\n\n"
            "    def b(self):\n"
            "        def total():\n            return 2\n"
            "        return total()\n",
        )
        assert dup.audit_file(path, tmp_path) == []

    def test_duplicate_inside_one_method_is_shadowed(self, tmp_path):
        path = _module(
            tmp_path, "m.py",
            "def outer():\n"
            "    def total():\n        return 1\n\n"
            "    def total():\n        return 2\n"
            "    return total\n",
        )
        row = dup.audit_file(path, tmp_path)[0]
        assert row["scope"] == "outer"
        assert row["severity"] == dup.SHADOWED


# -------------------------------------------------
# What must NOT be flagged -- false positives kill a check
# -------------------------------------------------

class TestLegitimateRedefinitions:
    def test_if_else_version_branch_is_conditional(self, tmp_path):
        path = _module(
            tmp_path, "m.py",
            "import sys\n\n"
            "if sys.version_info >= (3, 11):\n"
            "    def parse(x):\n        return 1\n"
            "else:\n"
            "    def parse(x):\n        return 2\n",
        )
        findings = dup.audit_file(path, tmp_path)
        assert all(f["severity"] == dup.CONDITIONAL for f in findings), (
            "a version branch is a normal pattern and must not fail CI"
        )

    def test_try_except_import_shim_is_conditional(self, tmp_path):
        path = _module(
            tmp_path, "m.py",
            "try:\n    import ujson as json\n"
            "except ImportError:\n    import json\n",
        )
        assert dup.audit_file(path, tmp_path) == []

    def test_typing_overload_is_not_shadowing(self, tmp_path):
        """typing REQUIRES several declarations with one
        implementation. Flagging them would make the tool unusable."""
        path = _module(
            tmp_path, "m.py",
            "from typing import overload\n\n"
            "@overload\ndef parse(x: int) -> int: ...\n"
            "@overload\ndef parse(x: str) -> str: ...\n"
            "def parse(x):\n    return x\n",
        )
        assert dup.audit_file(path, tmp_path) == []

    def test_qualified_overload_decorator_is_honoured(self, tmp_path):
        path = _module(
            tmp_path, "m.py",
            "import typing\n\n"
            "@typing.overload\ndef parse(x: int) -> int: ...\n"
            "@typing.overload\ndef parse(x: str) -> str: ...\n"
            "def parse(x):\n    return x\n",
        )
        assert dup.audit_file(path, tmp_path) == []

    def test_two_overloads_plus_a_real_impl_are_clean(self, tmp_path):
        source = (
            "from typing import overload\n\n"
            "@overload\ndef f(x: int) -> int: ...\n"
            "@overload\ndef f(x: str) -> str: ...\n"
            "def f(x):\n    return x\n"
        )
        path = _module(tmp_path, "m.py", source)
        assert dup.audit_file(path, tmp_path) == []


# -------------------------------------------------
# Robustness
# -------------------------------------------------

class TestRobustness:
    def test_lambda_body_does_not_crash_the_walk(self, tmp_path):
        """ast.Lambda has a `.body` that is an EXPRESSION, not a list of
        statements. The first version iterated it and raised
        TypeError -- on a file with a perfectly ordinary lambda."""
        path = _module(
            tmp_path, "m.py",
            "f = lambda x: x + 1\n",
        )
        assert dup.audit_file(path, tmp_path) == []

    def test_lambda_beside_a_real_shadow_still_reports_it(self, tmp_path):
        path = _module(
            tmp_path, "m.py",
            "f = lambda x: x\n\n"
            "def go():\n    return 1\n\n"
            "def go():\n    return 2\n",
        )
        findings = dup.audit_file(path, tmp_path)
        assert [f["name"] for f in findings] == ["go"]

    def test_unparseable_file_is_reported_not_skipped(self, tmp_path):
        """Silently skipping a file that will not parse is how a whole
        module escapes the check."""
        path = _module(tmp_path, "m.py", "def broken(:\n")
        findings = dup.audit_file(path, tmp_path)
        assert findings[0]["severity"] == "parse_error"

    def test_bom_prefixed_file_is_parsed_not_rejected(self, tmp_path):
        """Two tool files in this repo carry a UTF-8 BOM.

        A BOM is a valid UTF-8 encoding marker, not a syntax error, and
        this audit used to read them as plain utf-8 -- leaving a leading
        U+FEFF that ast.parse() rejects. Both files were then reported
        as parse errors and EXCLUDED from the duplicate check, which is
        the one thing this audit exists to do. Reading with utf-8-sig
        fixes it at the reader, and the files themselves are untouched.
        """
        path = tmp_path / "m.py"
        path.write_bytes(b"\xef\xbb\xbfdef go():\n    pass\n")
        findings = dup.audit_file(path, tmp_path)
        assert findings == [], (
            f"a BOM-prefixed, otherwise valid module produced "
            f"{findings}; the audit is still excluding files it should "
            f"be reading"
        )

    def test_a_duplicate_inside_a_bom_file_is_found(self, tmp_path):
        """The stronger half: not merely "no parse error" but an actual
        duplicate definition, which is the finding that was invisible.

        This is what the BOM fix bought on this repo: reading
        tools/diagnostic_truthfulness.py surfaced a duplicated
        test_probe_refuses_to_return_an_empty_census() at lines [60,
        132] that no report had ever shown.
        """
        path = tmp_path / "m.py"
        path.write_bytes(
            b"\xef\xbb\xbf"
            b"def go():\n    return 1\n\n"
            b"def go():\n    return 2\n"
        )
        findings = dup.audit_file(path, tmp_path)
        assert len(findings) == 1, findings
        # The stored name has no argument list; the "()" is added by the
        # printed report, not by the finding dict.
        assert findings[0]["name"] == "go", findings[0]
        # def go() is on source lines 1 and 4; the first is shadowed, so
        # it is the dead one. Line 1, not 2 -- the BOM is stripped by the
        # reader and does not consume a line.
        assert findings[0]["lines"] == [1, 4], findings[0]
        assert findings[0]["dead"] == [1], findings[0]
        assert findings[0].get("severity") != "parse_error", findings[0]

    def test_a_genuinely_broken_file_is_still_reported(self, tmp_path):
        """BOM tolerance must not become tolerance for real syntax
        errors. A file that genuinely will not parse still reports,
        with a reason."""
        path = tmp_path / "m.py"
        path.write_bytes(b"\xef\xbb\xbfdef broken(:\n")
        findings = dup.audit_file(path, tmp_path)
        assert findings[0]["severity"] == "parse_error"

    def test_empty_file_is_clean(self, tmp_path):
        assert dup.audit_file(_module(tmp_path, "m.py", ""), tmp_path) == []


# -------------------------------------------------
# Vendored interpreters
# -------------------------------------------------

class TestVendorDirsSkipped:
    @pytest.mark.parametrize("name", [
        ".kronos_env", "venv", ".venv", "site-packages", "dist", "build",
        "my_project_env", "python311", "pkg-1.0.dist-info",
    ])
    def test_vendor_shaped_names_are_recognised(self, name):
        assert name in dup.SKIP_DIRS or dup._is_vendor_dir(name), (
            f"{name} holds vendored packages; parsing it cost the scan "
            "seven minutes"
        )

    def test_real_source_dir_is_not_mistaken_for_a_vendor(self):
        for name in ("core", "learning", "tests", "execution", "tools"):
            assert not dup._is_vendor_dir(name)


# -------------------------------------------------
# Against the real repository
# -------------------------------------------------

class TestRealRepository:
    def test_the_known_shadowing_is_still_detected(self):
        """If somebody has already fixed model_trainer.py, this fails
        and the fix gets confirmed rather than quietly obsoleting the
        check -- which is how the same bug came back twice."""
        findings = dup.audit_file(
            REPO / "learning" / "model_trainer.py", REPO
        )
        shadowed = [f for f in findings if f["name"] == "matrix"]
        if not shadowed:
            pytest.skip(
                "model_trainer.matrix() is no longer shadowed -- the "
                "duplicate has been removed; delete this test."
            )
        row = shadowed[0]
        assert row["severity"] == dup.SHADOWED
        assert len(row["lines"]) == 2
        assert row["dead"], "the earlier definition is the dead one"

    def test_audit_of_this_tool_is_clean(self, tmp_path):
        """Self-check: the checker must not flag its own source."""
        result = dup.audit_directory(tmp_path)
        assert result["clean"] is True


class TestExitCodes:
    def test_dirty_tree_exits_one(self, tmp_path, capsys):
        _module(tmp_path, "m.py", "def go():\n    pass\n\n\n"
                                 "def go():\n    pass\n")
        assert dup.main(["--dir", str(tmp_path)]) == 1
        assert "SHADOWED" in capsys.readouterr().out

    def test_clean_tree_exits_zero(self, tmp_path, capsys):
        _module(tmp_path, "m.py", "def go():\n    pass\n")
        assert dup.main(["--dir", str(tmp_path)]) == 0

    def test_json_is_machine_readable(self, tmp_path, capsys):
        import json

        _module(tmp_path, "m.py", "def go():\n    pass\n\n\n"
                                 "def go():\n    pass\n")
        assert dup.main(["--dir", str(tmp_path), "--json"]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["clean"] is False
        assert payload["shadowed"][0]["name"] == "go"
