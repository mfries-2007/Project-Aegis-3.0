"""Case-B round-folder reclaim (operator spec, 2026-10-01).

An ABORTED round (provisional name, no completion marker) hands its
serial to the next round: the number stays the same, the folder is
rewritten by the new round, and the stale partial exports survive
under data/backtests/output/_abandoned/. Completed and closed rounds
are never touched.

Folder names are serial-first (2026-10-02 operator spec):
'n dd-mm-yy HHMM to HHMM' — the number leads so name-sort is
number-sort.
"""

from datetime import datetime
import json

import pytest

from backtesting import dated_export


@pytest.fixture
def round_roots(tmp_path, monkeypatch):
    out = tmp_path / "output"
    out.mkdir()
    monkeypatch.setattr(dated_export, "OUTPUT_ROOT", out)
    monkeypatch.setattr(dated_export, "ROUND_STATE", out / ".round_state.json")
    monkeypatch.setattr(dated_export, "RUNNER_LOCK", tmp_path / "round.lock")
    return out


def _make_folder(out, name, complete=False):
    folder = out / name
    folder.mkdir()
    if complete:
        (folder / "_complete.json").write_text("{}", encoding="utf-8")
    (folder / "BTCUSD_SWING_latest.json").write_text("{}", encoding="utf-8")
    # Persist the serial counter the way production does — the reclaim
    # decision reads last_serial from the state file. The serial LEADS
    # the serial-first name: 'n dd-mm-yy HHMM to HHMM'.
    serial = int(name.partition(" ")[0])
    (out / ".round_state.json").write_text(
        json.dumps({"last_serial": serial}), encoding="utf-8"
    )
    return folder


def test_aborted_round_serial_is_reused(round_roots):
    out = round_roots
    stale = _make_folder(out, "7 30-09-26 2115 to 2115")

    active = dated_export.begin_round()

    assert active["serial"] == 7  # reused, NOT advanced to 8
    assert not stale.exists()
    moved = out / "_abandoned" / "7 30-09-26 2115 to 2115"
    assert (moved / "BTCUSD_SWING_latest.json").exists()


def test_completed_round_serial_advances(round_roots):
    out = round_roots
    done = _make_folder(
        out, "7 01-10-26 1654 to 1654", complete=True
    )

    active = dated_export.begin_round()

    assert active["serial"] == 8
    assert done.exists() and not (out / "_abandoned").exists()


def test_closed_stamp_folder_never_reclaimed(round_roots):
    """A real end stamp (end_round renamed it) proves closure even
    without the marker — grandfathers pre-marker folders."""
    out = round_roots
    done = _make_folder(out, "3 26-09-26 2256 to 0156")

    active = dated_export.begin_round()

    assert active["serial"] == 4
    assert done.exists() and not (out / "_abandoned").exists()


def test_no_previous_folder_plain_increment(round_roots):
    active = dated_export.begin_round()
    assert active["serial"] == 1


def test_end_round_writes_completion_marker(round_roots):
    out = round_roots
    dated_export.begin_round()
    folder = dated_export.round_dir()
    renamed = dated_export.end_round()

    assert renamed is not None
    assert (renamed / "_complete.json").exists()
    # A same-minute round is protected from reclaim despite matching stamps.
    again = dated_export.begin_round()
    assert again["serial"] == 2
    assert folder.exists()


def test_reclaim_ignores_unrelated_suffix(round_roots):
    out = round_roots
    decoy = _make_folder(out, "77 30-09-26 2115 to 2115")
    # Fresh counter: serial 1, so serial-1 = 0 must match nothing.
    (out / ".round_state.json").unlink()

    active = dated_export.begin_round()

    assert active["serial"] == 1
    assert decoy.exists()  # serial-1 match only


def test_aborted_below_a_completed_round_is_still_taken(round_roots):
    """7 aborted, 8 completed: the NEXT round takes 7 — the gap left
    by an aborted round is closed even when later rounds ran."""
    out = round_roots
    stale = _make_folder(out, "7 30-09-26 2115 to 2115")
    _make_folder(out, "6 29-09-26 2039 to 2254", complete=True)
    # last_serial=8 → next would be 9; reclaim must pull it back to 7.
    (out / ".round_state.json").write_text(
        json.dumps({"last_serial": 8}), encoding="utf-8"
    )

    active = dated_export.begin_round()

    assert active["serial"] == 7
    assert not stale.exists()
    assert (out / "_abandoned" / "7 30-09-26 2115 to 2115").exists()


def test_stale_folder_above_counter_is_left_alone(round_roots):
    """A rolled-back counter must not produce serial reuse from a
    folder the counter never knew about."""
    out = round_roots
    ghost = _make_folder(out, "9 30-09-26 2115 to 2115")
    (out / ".round_state.json").write_text(
        json.dumps({"last_serial": 3}), encoding="utf-8"
    )

    active = dated_export.begin_round()

    assert active["serial"] == 4
    assert ghost.exists()
    assert not (out / "_abandoned").exists()
