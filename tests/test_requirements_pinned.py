"""A dependency pin gate that cannot fail is not a gate.

`requirements.txt` used `>=` minimums, so two installs of the same commit
could resolve to different libraries. These tests pin the two failures the
check exists to catch: a line that is not an exact pin, and a pin that
disagrees with the environment.
"""

from tools.requirements_pinned import check, main


def _write(tmp_path, body):
    path = tmp_path / "requirements.txt"
    path.write_text(body, encoding="utf-8")
    return path


def test_exact_pin_matching_the_environment_is_clean(tmp_path):
    from importlib.metadata import version

    pytest_pin = version("pytest")
    problems, checked = check(_write(tmp_path, f"pytest=={pytest_pin}\n"))
    assert problems == []
    assert checked == 1


def test_range_is_a_problem(tmp_path):
    problems, checked = check(_write(tmp_path, "pytest>=8.0.0\n"))
    assert checked == 1
    assert problems[0]["state"] == "unpinned"


def test_bare_name_is_a_problem(tmp_path):
    problems, checked = check(_write(tmp_path, "pytest\n"))
    assert checked == 1
    assert problems[0]["state"] == "unpinned"


def test_matching_value_drift_is_a_problem(tmp_path):
    problems, checked = check(_write(tmp_path, "pytest==0.0.1\n"))
    assert checked == 1
    assert problems[0]["state"] == "drifted"
    assert "pin says 0.0.1" in problems[0]["detail"]


def test_unknown_package_is_a_problem(tmp_path):
    problems, _ = check(_write(tmp_path, "not-a-real-package==1.0.0\n"))
    assert problems[0]["state"] == "missing"


def test_comments_and_blank_lines_are_not_requirements(tmp_path):
    problems, checked = check(
        _write(tmp_path, "# just a comment\n\n   # indented comment\n")
    )
    assert problems == []
    assert checked == 0


def test_main_exit_codes(tmp_path):
    from importlib.metadata import version

    clean = _write(tmp_path, f"pytest=={version('pytest')}\n")
    assert main(["--requirements", str(clean)]) == 0

    dirty = _write(tmp_path, "pytest>=8.0.0\n")
    assert main(["--requirements", str(dirty)]) == 1
