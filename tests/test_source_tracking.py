"""The detector must detect, and must not cry wolf.

`tools/source_tracking_audit.py` exists because a file on disk that git
does not have runs here, passes here, and is simply absent on a clone --
where the tracked module importing it raises ImportError. On 2026-10-04
that was five real modules, including the XRP strategy package that
`StrategyEngine("XRPUSD")` loads.

These tests run against SYNTHETIC git repos in tmp_path, never this
checkout. That is deliberate. A test asserting "this repo has no
untracked source" would be red until somebody commits, which teaches
everybody to ignore it, and would stop being true the moment they do.
Asserting the DETECTOR's behaviour instead keeps the safety net honest
while the thing it detects is still open.

The false-positive direction matters more than the true-positive one. A
tool that flags 31 files when 5 are real gets switched off, and then it
catches nothing. Both directions are pinned here.
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools import source_tracking_audit as sta  # noqa: E402


def _git(repo, *args):
    result = subprocess.run(
        ["git", *args], cwd=str(repo), capture_output=True,
        text=True, check=True, timeout=60,
    )
    return result.stdout


@pytest.fixture
def repo(tmp_path):
    """A minimal git repo. Files are `git add`ed, never committed, so
    no author identity is needed and `ls-files` still reports them."""
    root = tmp_path / "repo"
    (root / "pkg").mkdir(parents=True)
    _git(root, "init", "-q")
    _git(root, "config", "user.email", "t@example.com")
    _git(root, "config", "user.name", "t")
    return root


def _write(root, rel, text):
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def _stage(root, *rels):
    _git(root, "add", *rels)


# -------------------------------------------------
# True positives: the gap must be found
# -------------------------------------------------

class TestFindsTheGap:
    def test_tracked_file_importing_untracked_module_is_missing(
        self, repo
    ):
        _write(repo, "pkg/core.py", "from pkg.helper import go\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/helper.py", "def go():\n    return 1\n")

        result = sta.classify(repo)
        assert result["clean"] is False
        assert [r["path"] for r in result["missing_from_clone"]] == [
            "pkg/helper.py"
        ]
        row = result["missing_from_clone"][0]
        assert row["module"] == "pkg.helper"
        assert "pkg/core.py" in row["imported_by_files"]

    def test_submodule_imported_by_bare_name_is_missing(self, repo):
        """`from pkg import helper` where helper is a module, not a
        constant. The statement names it without a dot."""
        _write(repo, "pkg/core.py", "from pkg import helper\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/helper.py", "x = 1\n")

        result = sta.classify(repo)
        assert [r["path"] for r in result["missing_from_clone"]] == [
            "pkg/helper.py"
        ]

    def test_package_init_being_missing_is_reported(self, repo):
        """`pkg/__init__.py` is the module `pkg`. Losing it breaks
        every `import pkg...` in the tree, so it must not be treated as
        incidental."""
        _write(repo, "pkg/core.py", "import pkg\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/__init__.py", "")

        result = sta.classify(repo)
        assert "pkg/__init__.py" in [
            r["path"] for r in result["missing_from_clone"]
        ]

    def test_plain_import_statement_is_missing(self, repo):
        _write(repo, "pkg/core.py", "import pkg.other\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/other.py", "x = 1\n")

        result = sta.classify(repo)
        assert [r["path"] for r in result["missing_from_clone"]] == [
            "pkg/other.py"
        ]


# -------------------------------------------------
# The false-positive direction -- the one that matters
# -------------------------------------------------

class TestDoesNotCryWolf:
    def test_constant_import_does_not_mark_its_siblings_missing(
        self, repo
    ):
        """The first version's bug, pinned so it cannot come back.

        `from pkg.rates import TAKER_FEE` names a CONSTANT. Expanding
        that statement to every parent prefix made `pkg.rates` claim to
        require all of `pkg/`, so every untracked sibling in the package
        was reported as breaking a clone -- 31 findings when 5 were
        real. A tool that over-reports gets switched off.
        """
        _write(repo, "pkg/core.py", "from pkg.rates import TAKER_FEE\n")
        _write(repo, "pkg/rates.py", "TAKER_FEE = 1\n")
        _stage(repo, "pkg/core.py", "pkg/rates.py")
        _write(repo, "pkg/other.py", "x = 1\n")

        result = sta.classify(repo)
        assert result["missing_from_clone"] == []
        assert result["clean"] is True
        # It is still REPORTED, just at the honest severity.
        assert [r["path"] for r in result["untracked"]] == [
            "pkg/other.py"
        ]

    def test_a_required_PARENT_does_not_license_its_untracked_children(
        self, repo
    ):
        """The real regression, stated as an invariant.

        The first version flagged an untracked module when ANY prefix of
        it appeared in the required set. Because every
        `from config.instruments import X` puts the bare name `config`
        into that set, every untracked file under config/ was reported
        as breaking a clone. That is how 5 real findings became 31 --
        and a tool that over-reports by 6x gets switched off.

        Here `pkg` IS required (by `import pkg`), and
        `pkg/core_extra.py` is untracked. Requiring the parent package
        does not require every child inside it.
        """
        _write(repo, "pkg/core.py", "x = 1\n")
        _write(repo, "pkg/__init__.py", "")
        _stage(repo, "pkg/core.py", "pkg/__init__.py")
        _write(repo, "main.py", "from pkg.core import x\nimport pkg\n")
        _stage(repo, "main.py")
        _write(repo, "pkg/core_extra.py", "y = 1\n")

        required = sta.imported_modules(repo, sta.tracked_files(repo))
        assert "pkg" in required, "precondition: the parent IS required"
        assert "pkg.core_extra" not in required

        result = sta.classify(repo)
        assert result["missing_from_clone"] == [], (
            "an untracked sibling was flagged because its parent package "
            "is imported -- that is the 31-instead-of-5 bug"
        )
        assert [r["path"] for r in result["untracked"]] == [
            "pkg/core_extra.py"
        ]

    def test_unimported_untracked_file_is_only_untracked(self, repo):
        """A standalone tool or test. Committing it is a judgement call,
        not a repair, so it must not drive the exit code."""
        _write(repo, "pkg/core.py", "x = 1\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/new_thing.py", "x = 1\n")

        result = sta.classify(repo)
        assert result["clean"] is True
        assert result["untracked"][0]["severity"] == sta.UNTRACKED

    def test_gitignored_file_is_not_reported_at_all(self, repo):
        """Ignored means ignored on purpose. Reporting it would train
        somebody to delete .gitignore entries that are load-bearing."""
        _write(repo, "pkg/core.py", "x = 1\n")
        _write(repo, ".gitignore", "pkg/generated/\n")
        _stage(repo, "pkg/core.py", ".gitignore")
        _write(repo, "pkg/generated/big.py", "x = 1\n")

        result = sta.classify(repo)
        assert result["untracked"] == []
        assert result["missing_from_clone"] == []
        assert result["clean"] is True

    def test_non_python_untracked_files_are_out_of_scope(self, repo):
        """This tool answers one question: can a clone import the code.
        A stray .md is not that."""
        _write(repo, "pkg/core.py", "x = 1\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/notes.md", "hello\n")

        result = sta.classify(repo)
        assert result["untracked"] == []


# -------------------------------------------------
# It must actually go green when the gap is closed
# -------------------------------------------------

class TestGoesGreenWhenStaged:
    def test_staging_the_file_clears_the_finding(self, repo):
        _write(repo, "pkg/core.py", "from pkg.helper import go\n")
        _write(repo, "pkg/helper.py", "def go():\n    return 1\n")
        _stage(repo, "pkg/core.py")

        assert sta.classify(repo)["clean"] is False

        _stage(repo, "pkg/helper.py")
        after = sta.classify(repo)
        assert after["clean"] is True
        assert after["missing_from_clone"] == []

    def test_ignoring_the_file_also_clears_it(self, repo):
        """Two legitimate resolutions, and neither requires editing
        source. A module nobody imports on a given platform can be
        ignored rather than committed."""
        _write(repo, "pkg/core.py", "from pkg.helper import go\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/helper.py", "def go():\n    return 1\n")
        _write(repo, ".gitignore", "pkg/helper.py\n")
        _stage(repo, ".gitignore")

        assert sta.classify(repo)["clean"] is True


# -------------------------------------------------
# Exit codes and the entry point
# -------------------------------------------------

class TestExitCodes:
    def test_open_gap_exits_one(self, repo, capsys):
        _write(repo, "pkg/core.py", "from pkg.helper import go\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/helper.py", "x = 1\n")

        assert sta.main(["--dir", str(repo)]) == 1
        out = capsys.readouterr().out
        assert "MISSING FROM CLONE" in out
        assert "pkg/helper.py" in out

    def test_closed_gap_exits_zero(self, repo, capsys):
        _write(repo, "pkg/core.py", "x = 1\n")
        _stage(repo, "pkg/core.py")

        assert sta.main(["--dir", str(repo)]) == 0

    def test_bad_directory_exits_two(self, tmp_path):
        assert sta.main(["--dir", str(tmp_path / "nope")]) == 2

    def test_non_repo_exits_two(self, tmp_path):
        """A directory that is not a git repo must be a loud 2, not a
        silent 0 -- a 0 here would read as "no gap" and be a lie."""
        plain = tmp_path / "plain"
        plain.mkdir()
        assert sta.main(["--dir", str(plain)]) == 2

    def test_json_output_is_machine_readable(self, repo, capsys):
        import json

        _write(repo, "pkg/core.py", "from pkg.helper import go\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/helper.py", "x = 1\n")

        assert sta.main(["--dir", str(repo), "--json"]) == 1
        payload = json.loads(capsys.readouterr().out)
        assert payload["clean"] is False
        assert payload["missing_from_clone"][0]["path"] == "pkg/helper.py"

    def test_render_never_recommends_a_blanket_add(self, repo):
        """`git add -A` here would sweep other agents' half-finished
        work into history. The advice must stay specific."""
        _write(repo, "pkg/core.py", "from pkg.helper import go\n")
        _stage(repo, "pkg/core.py")
        _write(repo, "pkg/helper.py", "x = 1\n")

        text = sta.render(sta.classify(repo))
        assert "git add -A" in text
        assert "Do NOT" in text
