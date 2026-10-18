"""The edit helper must refuse rather than splice.

A half-applied edit is the failure this tool exists to prevent: on
2026-10-14 a hand-rolled version wrote new text over an old file and had
its truncate refused, leaving the old tail spliced onto the new content
in a file that still imported. These tests pin the properties that make
that impossible -- unique-match planning, refusal before any write, and
line endings preserved.
"""

import json

import pytest

from tools.atomic_edit import SpecError, apply_planned, main, plan


def _write(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(body, encoding="utf-8")
    return str(path)


def test_plan_applies_every_edit_in_memory(tmp_path):
    path = _write(tmp_path, "a.py", "value = 1\nother = 2\n")
    planned = plan({path: [["value = 1", "value = 10"],
                           ["other = 2", "other = 20"]]})
    assert planned[path]["text"] == "value = 10\nother = 20\n"
    assert planned[path]["edits"] == 2


def test_pattern_that_matches_twice_is_refused(tmp_path):
    path = _write(tmp_path, "a.py", "x = 1\nx = 1\n")
    with pytest.raises(SpecError):
        plan({path: [["x = 1", "x = 2"]]})


def test_pattern_that_matches_zero_times_is_refused(tmp_path):
    path = _write(tmp_path, "a.py", "x = 1\n")
    with pytest.raises(SpecError):
        plan({path: [["not here", "anything"]]})


def test_a_refused_spec_writes_nothing_anywhere(tmp_path):
    """The refusal has to be global, not per file.

    Plan reads every file before anything is written, so a bad pattern in
    the SECOND file must leave the FIRST one untouched.
    """
    good = _write(tmp_path, "good.py", "value = 1\n")
    bad = _write(tmp_path, "bad.py", "value = 1\n")
    spec = {
        good: [["value = 1", "value = 2"]],
        bad: [["absent", "irrelevant"]],
    }
    with pytest.raises(SpecError):
        plan(spec)
    assert open(good, encoding="utf-8").read() == "value = 1\n"


def test_crlf_file_keeps_crlf(tmp_path):
    path = tmp_path / "a.py"
    path.write_bytes(b"value = 1\r\nother = 2\r\n")
    planned = plan({str(path): [["value = 1", "value = 10"]]})
    assert planned[str(path)]["newline"] == "\r\n"
    apply_planned(planned)
    assert path.read_bytes() == b"value = 10\r\nother = 2\r\n"


def test_lf_file_keeps_lf(tmp_path):
    path = tmp_path / "a.py"
    path.write_bytes(b"value = 1\nother = 2\n")
    planned = plan({str(path): [["value = 1", "value = 10"]]})
    assert planned[str(path)]["newline"] == "\n"
    apply_planned(planned)
    assert path.read_bytes() == b"value = 10\nother = 2\n"


def test_apply_reports_each_file(tmp_path):
    path = _write(tmp_path, "a.py", "value = 1\n")
    results = apply_planned(plan({path: [["value = 1", "value = 2"]]}))
    assert results == [{"path": path, "state": "written", "detail": "1 edit(s)"}]
    assert open(path, encoding="utf-8").read() == "value = 2\n"


def test_no_staged_file_is_left_behind(tmp_path):
    path = _write(tmp_path, "a.py", "value = 1\n")
    apply_planned(plan({path: [["value = 1", "value = 2"]]}))
    leftovers = [p.name for p in tmp_path.iterdir() if p.name.endswith(".staged")]
    assert leftovers == []


def test_main_refuses_a_bad_spec_file(tmp_path, capsys):
    missing = tmp_path / "nope.json"
    assert main([str(missing)]) == 2

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert main([str(broken)]) == 2


def test_main_check_mode_writes_nothing(tmp_path):
    path = _write(tmp_path, "a.py", "value = 1\n")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({path: [["value = 1", "value = 2"]]}),
                    encoding="utf-8")
    assert main([str(spec), "--check"]) == 0
    assert open(path, encoding="utf-8").read() == "value = 1\n"


def test_main_applies_a_valid_spec(tmp_path):
    path = _write(tmp_path, "a.py", "value = 1\n")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({path: [["value = 1", "value = 2"]]}),
                    encoding="utf-8")
    assert main([str(spec)]) == 0
    assert open(path, encoding="utf-8").read() == "value = 2\n"


def test_main_exits_four_on_a_mismatch_and_writes_nothing(tmp_path):
    path = _write(tmp_path, "a.py", "value = 1\n")
    spec = tmp_path / "spec.json"
    spec.write_text(json.dumps({path: [["absent", "x"]]}), encoding="utf-8")
    assert main([str(spec)]) == 4
    assert open(path, encoding="utf-8").read() == "value = 1\n"
