"""The reachability tool must not cry wolf, and must not sleep either.

Two failure modes, both observed while writing it:

1. FALSE POSITIVE -- indexing every dotted prefix of a path. `tests/x.py`
   was indexed as `tests`, which is the PACKAGE, which every test that
   does `import tests` also names. The tool reported 49 of 49 untracked
   files reachable, i.e. it reported the entire tree as broken. A tool
   that is always red is a tool nobody runs.

2. FALSE NEGATIVE -- missing the one file that actually matters. The
   whole reason this exists is `learning/ab_strategy_harness.py`, imported
   by a tracked module, which breaks CI on a fresh checkout. A tool that
   misses that is worse than no tool, because it certifies safety.

3. MISSING EDGE -- walking only import nodes misses a file the tracked
   tree RUNS. CI's gates are `python -X utf8 tools/secret_scan.py` and
   friends: untracked, they die on a path error with no ImportError, so
   a pure import graph certifies a build that is already broken.

So all three failure modes are pinned here, on synthetic trees rather
than on the live one -- a test that asserts against the live tree passes
today and silently stops meaning anything the moment someone tracks a
file.
"""

from pathlib import Path

import pytest

from tools import untracked_reachability as ur


class TestModuleNames:
    def test_exactly_one_name_per_file(self):
        assert ur.module_names("tests/test_thing.py") == {
            "tests.test_thing"
        }

    def test_a_package_init_names_the_package(self):
        assert ur.module_names("strategy/xrp/__init__.py") == {
            "strategy.xrp"
        }

    def test_a_prefix_is_not_the_file(self):
        """The bug. `tests` names the package, not `tests/test_thing.py`."""
        names = ur.module_names("tests/test_thing.py")
        assert "tests" not in names, (
            "indexing the bare package makes every test file look "
            "reachable from anything that does `import tests`"
        )


class TestImportedModules:
    def _write(self, tmp_path, body):
        path = tmp_path / "mod.py"
        path.write_text(body, encoding="utf-8")
        return path

    def test_plain_and_from_imports(self, tmp_path):
        path = self._write(
            tmp_path,
            "import os\n"
            "from learning import advisor\n"
            "from decision.risk import regime_sizing\n",
        )
        assert ur.imported_modules(path) == {
            "os",
            # `from learning import advisor` imports learning.advisor,
            # not just learning. Dropping the imported name missed a
            # whole class of edges -- and it is the shape the original
            # learning/advisor.py CI break took.
            "learning",
            "learning.advisor",
            "decision.risk",
            "decision.risk.regime_sizing",
        }

    def test_relative_imports_are_skipped_not_misresolved(self, tmp_path):
        """`from . import x` names a sibling, not an absolute module, and
        guessing an absolute name from it invents edges that don't
        exist."""
        path = self._write(
            tmp_path, "from . import sibling\nfrom .. import other\n"
        )
        assert ur.imported_modules(path) == set()

    def test_unparseable_file_yields_nothing_rather_than_raising(
        self, tmp_path
    ):
        """The file being scanned may be mid-edit by another agent. A
        crash here would mean no report at all on the day it is most
        needed."""
        path = self._write(tmp_path, "def broken(:\n")
        assert ur.imported_modules(path) == set()


class TestClassify:
    def _tree(self, tmp_path, files):
        for relative, body in files.items():
            path = tmp_path / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")

    def _run(self, tmp_path, tracked, untracked):
        def as_paths(relative_names):
            return {str(tmp_path / name) for name in relative_names}

        return ur.classify(
            as_paths(tracked), as_paths(untracked), root=tmp_path
        )

    def test_a_tracked_importer_makes_it_reachable(self, tmp_path):
        self._tree(
            tmp_path,
            {
                "learning/harness.py": "from learning import helper\n",
                "learning/helper.py": "x = 1\n",
            },
        )
        rows = self._run(
            tmp_path,
            tracked=["learning/harness.py"],
            untracked=["learning/helper.py"],
        )
        assert rows[0]["category"] == "REACHABLE FROM TRACKED CODE"
        assert "track it now" in rows[0]["action"]

    def test_an_untracked_importer_is_not_reachable(self, tmp_path):
        """Inert is not broken. This distinction is the entire triage:
        one needs tracking, the other only needs an owner."""
        self._tree(
            tmp_path,
            {
                "learning/tracked_bystander.py": "x = 0\n",
                "learning/other.py": "from learning import helper\n",
                "learning/helper.py": "x = 1\n",
            },
        )
        rows = self._run(
            tmp_path,
            tracked=["learning/tracked_bystander.py"],
            untracked=["learning/helper.py", "learning/other.py"],
        )
        by_path = {row["path"].split("/")[-1]: row for row in rows}
        assert (
            by_path["helper.py"]["category"]
            == "IMPORTED ONLY BY UNTRACKED CODE"
        )
        assert by_path["other.py"]["category"] == "NOT IMPORTED ANYWHERE"

    def test_the_package_prefix_does_not_create_edges(self, tmp_path):
        """The false positive, end to end."""
        self._tree(
            tmp_path,
            {
                "tests/__init__.py": "",
                "tests/test_revision_guard.py": "import tests\n",
                "tests/test_feature.py": "def test_x():\n    pass\n",
            },
        )
        rows = self._run(
            tmp_path,
            tracked=["tests/__init__.py", "tests/test_revision_guard.py"],
            untracked=["tests/test_feature.py"],
        )
        assert rows[0]["category"] == "NOT IMPORTED ANYWHERE", (
            "a file that merely shares a package with the importer is not "
            "imported BY it"
        )

    def test_a_package_init_is_matched_by_the_package_import(self, tmp_path):
        """`from strategy.xrp import roster` resolves to the package's
        __init__, which is a real edge."""
        self._tree(
            tmp_path,
            {
                "strategy/xrp/__init__.py": "",
                "strategy/xrp/roster.py": "SYMBOLS = ()\n",
                "decision/decision_engine.py": (
                    "from strategy.xrp import roster\n"
                ),
            },
        )
        rows = self._run(
            tmp_path,
            tracked=["decision/decision_engine.py"],
            untracked=["strategy/xrp/__init__.py", "strategy/xrp/roster.py"],
        )
        by_name = {
            Path(row["path"]).name: row["category"] for row in rows
        }
        # Both edges are real: the name resolves to the package, and
        # `from strategy.xrp import roster` also imports
        # strategy.xrp.roster.
        assert by_name["__init__.py"] == "REACHABLE FROM TRACKED CODE"
        assert by_name["roster.py"] == "REACHABLE FROM TRACKED CODE"


class TestInvocationEdges:
    """An import is not the only edge.

    CI *runs* `python -X utf8 tools/x.py`. If x.py is untracked the job
    dies on a path error, never an ImportError, so a tool that walks
    only import nodes reports "nothing reachable" over a build that is
    already broken. Synthetic trees again: the live invocation set moves
    every session.
    """

    def _tree(self, tmp_path, files):
        for relative, body in files.items():
            path = tmp_path / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(body, encoding="utf-8")

    def _run(self, tmp_path, tracked, untracked):
        def as_paths(names):
            return {str(tmp_path / name) for name in names}

        return ur.classify(
            as_paths(tracked), as_paths(untracked), root=tmp_path
        )

    def test_a_workflow_invocation_is_a_reachable_edge(self, tmp_path):
        self._tree(
            tmp_path,
            {
                ".github/workflows/gate.yml": (
                    "jobs:\n"
                    "  gate:\n"
                    "    steps:\n"
                    "      - run: python -X utf8 tools/secret_scan.py\n"
                ),
                "tools/secret_scan.py": "def main():\n    pass\n",
            },
        )
        rows = self._run(
            tmp_path,
            tracked=[".github/workflows/gate.yml"],
            untracked=["tools/secret_scan.py"],
        )
        assert rows[0]["category"] == "REACHABLE FROM TRACKED CODE"
        assert rows[0]["tracked_invokers"] == [".github/workflows/gate.yml"]
        assert rows[0]["tracked_importers"] == [], (
            "the entire point: no import statement names this file"
        )

    def test_python_dash_m_resolves_into_the_tree(self, tmp_path):
        self._tree(
            tmp_path,
            {
                "ci.yml": "run: python -m core.syntax_verify\n",
                "core/syntax_verify.py": "pass\n",
            },
        )
        rows = self._run(
            tmp_path,
            tracked=["ci.yml"],
            untracked=["core/syntax_verify.py"],
        )
        assert rows[0]["category"] == "REACHABLE FROM TRACKED CODE"
        assert rows[0]["tracked_invokers"] == ["ci.yml"]

    def test_an_external_dash_m_module_is_not_an_edge(self, tmp_path):
        """`python -m pytest` runs site-packages code; nothing in this
        tree can be untracked by it."""
        self._tree(
            tmp_path,
            {
                "ci.yml": "run: python -m pytest -q\n",
                "tools/other.py": "pass\n",
            },
        )
        rows = self._run(
            tmp_path, tracked=["ci.yml"], untracked=["tools/other.py"]
        )
        assert rows[0]["category"] == "NOT IMPORTED ANYWHERE"
        assert rows[0]["tracked_invokers"] == []

    def test_a_comment_is_not_an_invocation(self, tmp_path):
        self._tree(
            tmp_path,
            {
                ".github/workflows/gate.yml": (
                    "# reproduce locally with:\n"
                    "#   python -X utf8 tools/secret_scan.py\n"
                ),
                "tools/secret_scan.py": "pass\n",
            },
        )
        rows = self._run(
            tmp_path,
            tracked=[".github/workflows/gate.yml"],
            untracked=["tools/secret_scan.py"],
        )
        assert rows[0]["category"] == "NOT IMPORTED ANYWHERE"
        assert rows[0]["tracked_invokers"] == []

    def test_prose_is_not_a_dependency(self, tmp_path):
        """Only files that can execute a command are scanned. If a .md
        mentioning `python tools/x.py` counted, the tool would report on
        documents CI never runs -- the wolf-crying failure."""
        self._tree(
            tmp_path,
            {
                "docs/guide.md": "Run it: python tools/secret_scan.py\n",
                "tools/secret_scan.py": "pass\n",
            },
        )
        rows = self._run(
            tmp_path,
            tracked=["docs/guide.md"],
            untracked=["tools/secret_scan.py"],
        )
        assert rows[0]["category"] == "NOT IMPORTED ANYWHERE"

    def test_invoking_a_tracked_script_is_not_a_finding(self, tmp_path):
        self._tree(
            tmp_path,
            {
                "ci.yml": "run: python tools/tracked_gate.py\n",
                "tools/tracked_gate.py": "pass\n",
                "tools/loose.py": "pass\n",
            },
        )
        rows = self._run(
            tmp_path,
            tracked=["ci.yml", "tools/tracked_gate.py"],
            untracked=["tools/loose.py"],
        )
        assert rows[0]["tracked_invokers"] == []
        assert rows[0]["category"] == "NOT IMPORTED ANYWHERE"


class TestTheLiveTreeIsNotAlreadyBroken:
    """A guard, not a snapshot.

    Asserts the specific historical case is fixed. If someone reverts the
    tracking commit, this goes red and names the file -- which is the
    point: the break is invisible to the test suite and to a file count.
    """

    def test_the_known_ci_break_stays_fixed(self):
        tracked = ur.tracked_files()
        if "learning/ab_strategy_harness.py" not in tracked:
            pytest.skip("not tracked in this checkout; nothing to assert")
        # It is imported by a tracked module, so it MUST be tracked --
        # which is the whole reason this file exists.
        importers = []
        for path in tracked:
            if "learning.ab_strategy_harness" in ur.imported_modules(
                Path(ur.ROOT) / path
            ):
                importers.append(path)
        assert importers, (
            "no tracked file imports it any more -- this guard is now "
            "vacuous and should be deleted or replaced"
        )

    def test_classify_finds_nothing_reachable_right_now(self):
        rows = ur.classify(ur.tracked_files(), ur.untracked_files())
        reachable = [
            row for row in rows
            if row["category"] == "REACHABLE FROM TRACKED CODE"
        ]
        assert not reachable, (
            "untracked .py files are imported by tracked code, so a fresh "
            "checkout breaks: "
            + ", ".join(row["path"] for row in reachable)
        )