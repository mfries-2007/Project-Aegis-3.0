"""The dead-code gate has to cover the packages that motivate it.

WHY THIS FILE EXISTS
--------------------
`tools/dead_code_audit.py` was built because
`learning/advisor.record_advice` had no production caller: it advised
and journalled in perfect silence, every test written for it passed,
and the advisory loop was inert.

It then shipped scanning only app/execution/config/decision -- and
`learning/` is exactly where the motivating bug lived. The tool printed
a SCOPE WARNING about that on every run, which was the right instinct
and still not a fix: a gate that names its own blind spot is blind.

This file pins the three properties that matter:

  1. `learning/` is IN the scanned packages, so the original bug is
     detectable at all.
  2. Losing a caller in `learning/` actually turns the gate RED, with
     exit 1 -- verified here by running the real `main()` against a
     temp tree, not by asserting on a constant.
  3. Every allowlist entry carries a reason, because an allowlist with
     blank justifications is how the next 16 dead functions get in.

The gate itself runs in the safety-gate CI job, so a regression here
fails the build rather than waiting to be noticed.
"""

import shutil

import pytest

from tools import dead_code_audit


class TestScopeCoversThePackageThatMotivatedIt:
    def test_learning_is_scanned(self):
        assert "learning" in dead_code_audit.PACKAGES, (
            "learning/advisor.record_advice is the bug this gate exists "
            "to catch, and it lives in learning/"
        )

    def test_no_stale_claim_that_learning_is_excluded(self):
        """The old text asserted learning/ was NOT scanned. Leaving it
        would be a comment that lies about what the code does."""
        source = (
            dead_code_audit.ROOT / "tools" / "dead_code_audit.py"
        ).read_text(encoding="utf-8")
        assert "learning/ is NOT scanned" not in source
        assert "roughly 24 more findings" not in source

    def test_the_widened_scope_covers_every_product_package(self):
        """The 2026-10-06 widening brought the six remaining
        packages into the scan; the one thing still outside it
        (tools/) must stay named, and no scanned package may
        silently drop out again."""
        source = (
            dead_code_audit.ROOT / "tools" / "dead_code_audit.py"
        ).read_text(encoding="utf-8")
        assert "NOT SCANNED: tools/" in source
        for package in (
            "storage", "strategy", "journal", "exchange", "core",
            "backtesting",
        ):  # the packages the first scan skipped -- none may leave
            assert package in dead_code_audit.PACKAGES
        # tools/ stays out on purpose: its scripts ARE the callers,
        # and a gate that counts them would make every hand-run
        # script life support for dead code.
        assert "tools" not in dead_code_audit.PACKAGES


class TestLosingACallerInLearningTurnsTheGateRed:
    """The end-to-end proof, on a temp tree -- not a constant check."""

    @pytest.fixture
    def tree(self, tmp_path, monkeypatch):
        (tmp_path / "learning").mkdir()
        (tmp_path / "learning" / "thing.py").write_text(
            "def advised(rows):\n"
            "    return len(rows)\n",
            encoding="utf-8",
        )
        (tmp_path / "app").mkdir()
        (tmp_path / "app" / "caller.py").write_text(
            "from learning.thing import advised\n"
            "\n"
            "\n"
            "def run(rows):\n"
            "    return advised(rows)\n",
            encoding="utf-8",
        )
        # Point the tool at the temp tree and shrink it to the two
        # packages under test, so the result does not depend on the
        # live repository's contents.
        monkeypatch.setattr(
            dead_code_audit, "ROOT", tmp_path,
        )
        monkeypatch.setattr(
            dead_code_audit, "_py_files",
            lambda include_tests: sorted(tmp_path.rglob("*.py")),
        )
        monkeypatch.setattr(
            dead_code_audit, "PACKAGES", ("app", "learning"),
        )
        monkeypatch.setattr(
            dead_code_audit, "ALLOWED_DEAD",
            # `run` is the fixture's own entry point; it has no caller
            # either, and flagging it would drown the signal this test
            # is about. Allowlisted with a reason for the same reason
            # the real tool requires one.
            {"app.caller.run": "fixture entry point under test"},
        )
        return tmp_path

    def test_clean_when_the_caller_exists(self, tree, capsys):
        assert dead_code_audit.main([]) == 0
        assert "NEWLY dead -- build fails                     : 0" in (
            capsys.readouterr().out
        )

    def test_red_when_the_caller_goes_away(self, tree, capsys):
        """This is the whole file. A function that stops being called
        must fail the gate, in the package that used to be skipped."""
        (tree / "app" / "caller.py").write_text(
            "def run(rows):\n    return len(rows)\n", encoding="utf-8"
        )
        assert dead_code_audit.main([]) == 1, (
            "a learning/ function that lost its only caller must turn "
            "the gate red; this is the record_advice bug"
        )
        assert "learning.thing.advised" in capsys.readouterr().out


class TestTheAllowlistIsReviewed:
    def test_every_entry_has_a_real_reason(self):
        """A blank or one-word reason is how the next batch walks in."""
        for qual, reason in dead_code_audit.ALLOWED_DEAD.items():
            assert isinstance(reason, str), qual
            assert len(reason.strip()) >= 20, (
                f"{qual} has no usable reason: {reason!r}"
            )

    def test_the_learning_entries_say_which_kind_they_are(self):
        """The 16 learning findings are two different problems wearing
        the same hat -- 'nobody calls this' versus 'the caller is
        missing but the work is good'. Merging them would make the list
        unreadable and the next review worthless."""
        entries = {
            qual: reason for qual, reason in dead_code_audit.ALLOWED_DEAD.items()
            if qual.startswith("learning.")
        }
        # 13, not 16: the widened scan found 16. Three left the list.
        # `bayesian_tracker._normalizer` was pure duplicated cruft and
        # was DELETED rather than allowlisted (own test class below);
        # `statistical_validation.save_validation` left the honest way
        # -- a caller was wired (phase_analytics_service persists the
        # report now) -- and so did `meta_labeling.meta_ship_status` on
        # 2026-10-13, when learning/model_trainer.py started consulting
        # it. In each case the entry was deleted rather than kept as a
        # vestige: an allowlist entry for a function that no longer
        # exists (or is called again) hides the next death under a name
        # that is already spoken for.
        assert len(entries) == 13, (
            f"expected the reviewed learning/ set, found {len(entries)}"
        )
        orphaned = [
            qual for qual, reason in entries.items()
            if "ORPHANED" in reason
        ]
        unwired = [
            qual for qual, reason in entries.items()
            if "UNWIRED, TESTED" in reason
        ]
        assert len(orphaned) == 4, (
            "the orphaned set is the one an owner may delete; keep it "
            "identifiable so it does not quietly become the other kind"
        )
        # 9: meta_ship_status was the tenth, wired on 2026-10-13.
        assert len(unwired) == 9
        assert not set(orphaned) & set(unwired)
        assert (
            "learning.statistical_validation.save_validation"
            not in dead_code_audit.ALLOWED_DEAD
        )

    def test_no_allowlist_entry_is_stale(self):
        """Checked by running the real gate, because a stale entry is
        an allowlist entry for a function that is now called -- the
        entry then hides the NEXT time it dies."""
        files = dead_code_audit._py_files(False)
        defined = dead_code_audit.defined_functions(files)
        seen = dead_code_audit.referenced_names(files)
        dead = {
            qual for qual in defined
            if qual.split(".")[-1] not in seen
        }
        stale = set(dead_code_audit.ALLOWED_DEAD) - dead
        assert not stale, (
            "allowlist entries for functions that now have callers: "
            + ", ".join(sorted(stale))
        )


class TestTheDeletedHelperStaysDeleted:
    def test_normalizer_is_gone_and_beta_pdf_still_works(self):
        """`_normalizer` was a private helper whose body beta_pdf had
        already inlined. It was the one finding on the widened list that
        was pure cruft rather than missing wiring, so it was removed
        rather than allowlisted -- an allowlist entry for a deleted
        function is the worst of both."""
        source = (
            dead_code_audit.ROOT / "learning" / "bayesian_tracker.py"
        ).read_text(encoding="utf-8")
        assert "def _normalizer" not in source

        from learning.bayesian_tracker import beta_pdf

        # The inlined normalizer still produces a valid density.
        assert beta_pdf(0.5, 2.0, 2.0) == pytest.approx(1.5)
        assert beta_pdf(0.0, 2.0, 2.0) == 0.0
        assert beta_pdf(1.0, 2.0, 2.0) == 0.0