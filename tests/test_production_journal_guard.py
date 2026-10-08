"""The production-journal guard must actually guard.

Why these exist: the guard in tests/conftest.py is the half of the
2026-10-02 ledger corruption fix that survives a NEW writer appearing.
A guard whose only evidence is "the suite stayed green" has not been
tested -- it would pass identically if it never ran at all. So each
failure it claims to catch is provoked here against a temp file, and the
first test below pins the fixture-ordering detail that decides whether
it runs at all.

Background: `always_on_scanner._ledger_path()` recomputed itself from
core.paths.DATA_DIR on every call, so nothing could redirect it and every
scanner test appended its fixtures to the PRODUCTION rotation journal. A
torn line left by one run then made three scanner tests fail on the next
read. The live app is usually RUNNING while the suite does this, which is
why the checks are written to hold under concurrent appends.
"""

import json
from pathlib import Path

import pytest

import tests.conftest as conftest


@pytest.fixture
def journal(tmp_path):
    """A temp journal plus the fingerprint the guard would take of it."""
    relative = "paper_trading/rotation_log.jsonl"
    path = tmp_path / relative
    path.parent.mkdir(parents=True)
    path.write_bytes(b'{"event": "LIVENESS"}\n')
    snapshot = conftest.fingerprint_journals(tmp_path, (relative,))
    return path, snapshot


def test_the_guard_is_armed():
    """The snapshot must be real before the first test body runs.

    This is the failure mode that makes every other check vacuous: take
    the fingerprint from a pytest_sessionstart hook in this non-rootdir
    conftest and pytest fires it BEFORE importing the file, so the dict
    stays empty and `_journal_problems({}, ...)` cheerfully reports
    nothing forever. The session-scoped autouse fixture is what prevents
    that, and this is the test that says so.
    """
    from core.paths import DATA_DIR

    present = [
        relative
        for relative in conftest.PRODUCTION_JOURNALS
        if (DATA_DIR / relative).exists()
    ]
    if not present:
        pytest.skip("no production journals on disk to fingerprint")

    assert conftest._JOURNAL_SNAPSHOT, (
        "the guard is not armed: the session fixture never fingerprinted"
    )
    assert set(present) <= set(conftest._JOURNAL_SNAPSHOT)


def test_a_clean_append_is_not_flagged(journal):
    path, snapshot = journal
    with path.open("ab") as stream:
        stream.write(b'{"event": "TICK"}\n')
    assert conftest._journal_problems(snapshot, path.parents[1]) == []


def test_a_torn_line_appended_is_caught(journal):
    """The exact shape of the 2026-10-02 corruption: a half-written row
    with more rows after it, so the file no longer parses line by line."""
    path, snapshot = journal
    with path.open("ab") as stream:
        stream.write(b"not json at all\n")
        stream.write(b'{"event": "TICK"}\n')
    problems = conftest._journal_problems(snapshot, path.parents[1])
    assert len(problems) == 1
    assert "torn line" in problems[0]


def test_an_in_flight_partial_append_is_not_flagged(journal):
    """The live app appends while the suite runs, so a trailing fragment
    with no newline yet is not evidence of anything. Flagging it would
    make the guard fail at random and get switched off."""
    path, snapshot = journal
    with path.open("ab") as stream:
        stream.write(b'{"event": "LIVE_TICK"')
    assert conftest._journal_problems(snapshot, path.parents[1]) == []


def test_a_rewritten_prefix_is_caught(journal):
    """Append-only journals must never have history rewritten under them:
    that is what a torn line is, one second later."""
    path, snapshot = journal
    # Same byte length as the original row, different content: the file
    # did not grow or shrink, its history was edited in place.
    path.write_bytes(b'{"event": "LIVEXXXX"}\n')
    problems = conftest._journal_problems(snapshot, path.parents[1])
    assert len(problems) == 1
    assert "REWRITTEN" in problems[0]


def test_a_truncated_journal_is_caught(journal):
    path, snapshot = journal
    path.write_bytes(b"")
    problems = conftest._journal_problems(snapshot, path.parents[1])
    assert len(problems) == 1
    assert "SHRANK" in problems[0]


def test_a_deleted_journal_is_caught(journal):
    path, snapshot = journal
    path.unlink()
    problems = conftest._journal_problems(snapshot, path.parents[1])
    assert len(problems) == 1
    assert "DELETED" in problems[0]


def test_torn_line_detection_counts_only_complete_lines():
    appended = b'{"ok": 1}\nbroken\n{"ok": 2}\ntrailing fragment'
    assert conftest._torn_complete_lines(appended) == 1


def test_every_redirect_points_outside_production():
    """The systemic pin behind the rotation-ledger fix.

    Each entry in _REDIRECTS is a live-data path the test session claims
    to have re-pointed. If any one of them still resolves inside the
    production data tree, that writer is silently appending to live data
    for the whole run -- which is what `_ledger_path()` was doing.
    """
    import importlib

    from core.paths import DATA_DIR

    offenders = []
    for module_path, attribute, _relative in conftest._REDIRECTS:
        try:
            module = importlib.import_module(module_path)
        except Exception:  # noqa: BLE001 - mirrors the conftest's own rule
            continue
        value = getattr(module, attribute, None)
        if value is None:
            continue
        resolved = Path(value)
        if resolved == DATA_DIR or DATA_DIR in resolved.parents:
            offenders.append(f"{module_path}.{attribute} -> {resolved}")
    assert not offenders, (
        "these live-data writers were NOT redirected during the test run: "
        + ", ".join(offenders)
    )


def test_the_guard_reports_json_parseable_journals():
    """A sanity check on the journals themselves, not the harness: every
    complete line in a live journal must parse. Run outside pytest this
    is the same check a human would run by hand."""
    from core.paths import DATA_DIR

    broken = []
    for relative in conftest.PRODUCTION_JOURNALS:
        path = DATA_DIR / relative
        if not path.exists():
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            if not line.strip():
                continue
            try:
                json.loads(line)
            except ValueError:
                broken.append(f"{relative}:{number}")
    assert not broken, f"live journals contain unparseable rows: {broken}"
